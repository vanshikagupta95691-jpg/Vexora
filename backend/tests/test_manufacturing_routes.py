from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import mongomock
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.database.mongodb import get_mongo_db
from app.core.security import get_current_user
from app.ai import ManufacturingAnalysisResponse
from app.ai.schemas import ManufacturingRequirements
from app.ai.process_recommender import ProcessRecommendationResult
from app.ai.unified_manufacturing_intelligence import UnifiedManufacturingIntelligence
from app.ai.drawing_schema import DrawingDocument, DrawingSpecifications
from app.ai.drawing_pipeline import DrawingManufacturingAnalysisResponse
import app.routes.manufacturing as manufacturing_routes
import app.routes.drawings as drawing_routes


@pytest.fixture
def api():
    mongo_client = mongomock.MongoClient()
    db = mongo_client["vexora_test"]

    first = {
        "_id": str(uuid4()),
        "name": "First User",
        "email": "first@example.com",
        "hashed_password": "test-hash",
        "role": "BUSINESS",
        "is_active": True,
    }
    second = {
        "_id": str(uuid4()),
        "name": "Second User",
        "email": "second@example.com",
        "hashed_password": "test-hash",
        "role": "BUSINESS",
        "is_active": True,
    }

    db.users.insert_many([first, second])
    active_user = {"value": first}

    def override_db():
        return db

    def override_user():
        return active_user["value"]

    app.dependency_overrides[get_mongo_db] = override_db
    app.dependency_overrides[get_current_user] = override_user

    with TestClient(app) as client:
        yield client, first, second, active_user, db

    app.dependency_overrides.pop(get_mongo_db, None)
    app.dependency_overrides.pop(get_current_user, None)
    mongo_client.close()


def successful_analysis(description):
    requirements = ManufacturingRequirements(
        material="Aluminium",
        manufacturing_process="CNC machining"
    )
    intelligence = UnifiedManufacturingIntelligence(
        requirements=requirements,
        process_recommendation=ProcessRecommendationResult(
            confirmed_process="CNC machining"
        )
    )
    return ManufacturingAnalysisResponse(
        original_description=description,
        intelligence=intelligence
    )


def test_create_manufacturing_request(api, monkeypatch):
    client, user, _, _, db = api

    async def fake_analysis(description):
        return successful_analysis(description)

    monkeypatch.setattr(
        manufacturing_routes,
        "analyse_business_request",
        fake_analysis
    )

    response = client.post(
        "/api/manufacturing-requests",
        json={"description": "Manufacture aluminium components"}
    )

    assert response.status_code == 201
    assert response.json()["status"] == "ANALYSED"
    assert response.json()["requirements"]["material"] == "Aluminium"

    saved = db.manufacturing_requests.find_one({"user_id": user["_id"]})
    assert saved is not None
    assert saved["intelligence_result"] is not None


def test_request_list_and_owner_isolation(api, monkeypatch):
    client, first, second, active_user, _ = api

    async def fake_analysis(description):
        return successful_analysis(description)

    monkeypatch.setattr(
        manufacturing_routes,
        "analyse_business_request",
        fake_analysis
    )

    created = client.post(
        "/api/manufacturing-requests",
        json={"description": "Make aluminium brackets"}
    )
    request_id = created.json()["id"]

    assert client.get("/api/manufacturing-requests").json()["count"] == 1
    assert client.get(
        f"/api/manufacturing-requests/{request_id}"
    ).status_code == 200

    active_user["value"] = second

    assert client.get("/api/manufacturing-requests").json()["count"] == 0
    assert client.get(
        f"/api/manufacturing-requests/{request_id}"
    ).status_code == 404


def test_ai_runtime_error_marks_request_failed(api, monkeypatch):
    client, _, _, _, db = api

    async def failed_analysis(description):
        raise RuntimeError("AI provider unavailable")

    monkeypatch.setattr(
        manufacturing_routes,
        "analyse_business_request",
        failed_analysis
    )

    response = client.post(
        "/api/manufacturing-requests",
        json={"description": "Manufacture steel components"}
    )

    assert response.status_code == 503
    saved = db.manufacturing_requests.find_one({})
    assert saved is not None
    assert saved["status"] == "FAILED"


def test_ai_value_error_marks_request_failed(api, monkeypatch):
    client, _, _, _, db = api

    async def failed_analysis(description):
        raise ValueError("Invalid manufacturing input")

    monkeypatch.setattr(
        manufacturing_routes,
        "analyse_business_request",
        failed_analysis
    )

    response = client.post(
        "/api/manufacturing-requests",
        json={"description": "Unprocessable request"}
    )

    assert response.status_code == 422
    saved = db.manufacturing_requests.find_one({})
    assert saved["status"] == "FAILED"


def test_unexpected_ai_error_marks_request_failed(api, monkeypatch):
    client, _, _, _, db = api

    async def failed_analysis(description):
        raise TypeError("Unexpected AI output")

    monkeypatch.setattr(
        manufacturing_routes,
        "analyse_business_request",
        failed_analysis
    )

    response = client.post(
        "/api/manufacturing-requests",
        json={"description": "Manufacture a component"}
    )

    assert response.status_code == 500
    assert response.json()["detail"] == (
        "Manufacturing analysis could not be completed."
    )
    saved = db.manufacturing_requests.find_one({})
    assert saved["status"] == "FAILED"


def create_test_request(db, user):
    request_id = str(uuid4())
    now = datetime.now(timezone.utc)

    db.manufacturing_requests.insert_one({
        "_id": request_id,
        "user_id": user["_id"],
        "description": "Manufacture an aluminium mounting bracket",
        "status": "ANALYSED",
        "requirements": None,
        "intelligence_result": None,
        "created_at": now,
        "updated_at": now,
    })

    return request_id


def fake_drawing_result(description):
    analysis = successful_analysis(description)
    return DrawingManufacturingAnalysisResponse(
        original_description=description,
        drawing_specifications=DrawingSpecifications(
            component_description="Mounting bracket",
            material="Aluminium",
            dimensions=["100 x 50 mm"]
        ),
        intelligence=analysis.intelligence
    )


def test_drawing_upload_success(api, monkeypatch, tmp_path):
    client, user, _, _, db = api
    request_id = create_test_request(db, user)

    monkeypatch.setattr(drawing_routes, "DRAWINGS_STORAGE_DIR", tmp_path)
    monkeypatch.setattr(
        drawing_routes,
        "process_drawing",
        lambda path: DrawingDocument(
            filename=path.name, file_type="pdf", page_count=1
        )
    )

    async def fake_analysis(description, drawing_path):
        assert Path(drawing_path).exists()
        return fake_drawing_result(description)

    monkeypatch.setattr(
        drawing_routes,
        "analyse_business_request_with_drawing",
        fake_analysis
    )

    response = client.post(
        f"/api/manufacturing-requests/{request_id}/drawings",
        files={"file": ("drawing.pdf", b"fake-pdf-content", "application/pdf")}
    )

    assert response.status_code == 201
    assert response.json()["success"] is True
    assert response.json()["drawing"]["file_type"] == "pdf"

    saved = db.drawings.find_one({"request_id": request_id})
    item = db.manufacturing_requests.find_one({"_id": request_id})
    assert saved["file_size"] == len(b"fake-pdf-content")
    assert item["status"] == "ANALYSED"
    assert item["requirements"]["material"] == "Aluminium"


def test_drawing_upload_rejects_another_users_request(
    api, monkeypatch, tmp_path
):
    client, first, second, active_user, db = api
    request_id = create_test_request(db, first)

    monkeypatch.setattr(drawing_routes, "DRAWINGS_STORAGE_DIR", tmp_path)
    active_user["value"] = second

    response = client.post(
        f"/api/manufacturing-requests/{request_id}/drawings",
        files={"file": ("drawing.pdf", b"fake-pdf-content", "application/pdf")}
    )

    assert response.status_code == 404
    assert list(tmp_path.iterdir()) == []


def test_drawing_upload_rejects_unsupported_extension(
    api, monkeypatch, tmp_path
):
    client, user, _, _, db = api
    request_id = create_test_request(db, user)

    monkeypatch.setattr(drawing_routes, "DRAWINGS_STORAGE_DIR", tmp_path)

    response = client.post(
        f"/api/manufacturing-requests/{request_id}/drawings",
        files={
            "file": (
                "drawing.exe", b"not a drawing", "application/octet-stream"
            )
        }
    )

    assert response.status_code == 415
    assert list(tmp_path.iterdir()) == []


def test_drawing_ai_failure_cleans_up_upload(api, monkeypatch, tmp_path):
    client, user, _, _, db = api
    request_id = create_test_request(db, user)

    monkeypatch.setattr(drawing_routes, "DRAWINGS_STORAGE_DIR", tmp_path)
    monkeypatch.setattr(
        drawing_routes,
        "process_drawing",
        lambda path: DrawingDocument(
            filename=path.name, file_type="pdf", page_count=1
        )
    )

    async def failed_analysis(description, drawing_path):
        raise RuntimeError("Provider unavailable")

    monkeypatch.setattr(
        drawing_routes,
        "analyse_business_request_with_drawing",
        failed_analysis
    )

    response = client.post(
        f"/api/manufacturing-requests/{request_id}/drawings",
        files={"file": ("drawing.pdf", b"fake-pdf-content", "application/pdf")}
    )

    assert response.status_code == 503
    assert list(tmp_path.iterdir()) == []

    item = db.manufacturing_requests.find_one({"_id": request_id})
    assert item["status"] == "FAILED"
    assert db.drawings.count_documents({"request_id": request_id}) == 0



def test_drawing_final_database_failure_cleans_up(
    api, monkeypatch, tmp_path
):
    client, user, _, _, db = api
    request_id = create_test_request(db, user)

    monkeypatch.setattr(drawing_routes, "DRAWINGS_STORAGE_DIR", tmp_path)
    monkeypatch.setattr(
        drawing_routes,
        "process_drawing",
        lambda path: DrawingDocument(
            filename=path.name, file_type="pdf", page_count=1
        ),
    )

    async def fake_analysis(description, drawing_path):
        return fake_drawing_result(description)

    monkeypatch.setattr(
        drawing_routes,
        "analyse_business_request_with_drawing",
        fake_analysis,
    )

    original_update_one = db.manufacturing_requests.update_one
    update_calls = {"count": 0}

    def fail_final_update(*args, **kwargs):
        update_calls["count"] += 1

        if update_calls["count"] == 2:
            raise RuntimeError("Simulated database failure")

        return original_update_one(*args, **kwargs)

    monkeypatch.setattr(
        db.manufacturing_requests,
        "update_one",
        fail_final_update,
    )

    response = client.post(
        f"/api/manufacturing-requests/{request_id}/drawings",
        files={
            "file": (
                "drawing.pdf",
                b"fake-pdf-content",
                "application/pdf",
            )
        },
    )

    assert response.status_code == 503
    assert update_calls["count"] == 3
    assert db.drawings.count_documents({"request_id": request_id}) == 0
    assert list(tmp_path.iterdir()) == []

    saved_request = db.manufacturing_requests.find_one({"_id": request_id})
    assert saved_request["status"] == "FAILED"


def add_factory_and_machine(db, owner, factory_name, machine_name, category,
                            is_active=True):
    factory_id = str(uuid4())
    machine_id = str(uuid4())
    now = datetime.now(timezone.utc)

    db.factories.insert_one({
        "_id": factory_id,
        "owner_id": owner["_id"],
        "name": factory_name,
        "city": "Delhi",
        "state": "Delhi",
        "country": "India",
        "address": "Private address",
        "contact_email": "private@example.com",
        "phone": "9999999999",
        "created_at": now,
        "updated_at": now,
    })

    db.machines.insert_one({
        "_id": machine_id,
        "factory_id": factory_id,
        "name": machine_name,
        "category": category,
        "manufacturing_process": "CNC machining",
        "description": None,
        "capacity_per_day": None,
        "is_active": is_active,
        "created_at": now,
        "updated_at": now,
    })

    return factory_id, machine_id


def set_request_intelligence(db, request_id, categories, requirements=None):
    db.manufacturing_requests.update_one(
        {"_id": request_id},
        {"$set": {
            "requirements": requirements,
            "intelligence_result": {
                "intelligence": {
                    "process_analyses": [{
                        "machine_categories": categories
                    }]
                }
            }
        }}
    )


def test_factory_candidates_match_category_and_hide_private_details(api):
    client, first, second, _, db = api
    request_id = create_test_request(db, first)

    set_request_intelligence(db, request_id, [{
        "category": "CNC",
        "purpose": "Precision machining",
        "required_process": "CNC machining"
    }])

    add_factory_and_machine(
        db, second, "Public Precision Factory", "CNC Machine", "cnc"
    )

    response = client.get(
        f"/api/manufacturing-requests/{request_id}/factory-candidates"
    )

    assert response.status_code == 200
    result = response.json()
    assert result["count"] == 1
    candidate = result["candidates"][0]
    assert candidate["factory_name"] == "Public Precision Factory"
    assert candidate["status"] == "needs_review"
    assert candidate["machines"][0]["category"] == "cnc"
    assert "contact_email" not in candidate
    assert "phone" not in candidate
    assert "address" not in candidate


def test_factory_candidates_exclude_inactive_and_unmatched_machines(api):
    client, first, _, _, db = api
    request_id = create_test_request(db, first)

    set_request_intelligence(db, request_id, [{"category": "CNC"}])

    add_factory_and_machine(
        db, first, "Test Factory", "Inactive CNC", "CNC", False
    )
    add_factory_and_machine(
        db, first, "Test Factory", "Active Laser", "Laser", True
    )

    response = client.get(
        f"/api/manufacturing-requests/{request_id}/factory-candidates"
    )

    assert response.status_code == 200
    assert response.json()["count"] == 0
    assert response.json()["candidates"] == []


def test_factory_candidates_reject_another_users_request(api):
    client, _, second, _, db = api
    request_id = create_test_request(db, second)

    response = client.get(
        f"/api/manufacturing-requests/{request_id}/factory-candidates"
    )

    assert response.status_code == 404


def test_factory_candidate_explanation_uses_known_quantity(api):
    client, user, _, _, db = api
    request_id = create_test_request(db, user)

    set_request_intelligence(
        db,
        request_id,
        [{"category": "CNC"}],
        {"quantity": 500, "deadline_days": 15}
    )

    add_factory_and_machine(
        db, user, "Precision Factory", "CNC Machine", "CNC"
    )

    response = client.get(
        f"/api/manufacturing-requests/{request_id}/factory-candidates"
    )

    assert response.status_code == 200
    candidate = response.json()["candidates"][0]
    explanation = candidate["explanation"]

    assert explanation["status"] == "needs_review"
    assert "Machine capability verification" in explanation["missing_information"]
    assert "Available production capacity" in explanation["missing_information"]
    assert "Estimated delivery time" in explanation["missing_information"]


def test_factory_candidate_explanation_skipped_without_quantity(api):
    client, user, _, _, db = api
    request_id = create_test_request(db, user)

    set_request_intelligence(
        db,
        request_id,
        [{"category": "CNC"}],
        {"quantity": None}
    )

    add_factory_and_machine(
        db, user, "Preliminary Factory", "CNC Machine", "CNC"
    )

    response = client.get(
        f"/api/manufacturing-requests/{request_id}/factory-candidates"
    )

    assert response.status_code == 200
    candidate = response.json()["candidates"][0]
    assert candidate["status"] == "needs_review"
    assert candidate["explanation"] is None


def test_drawing_upload_rejects_empty_file(api, monkeypatch, tmp_path):
    client, user, _, _, db = api
    request_id = create_test_request(db, user)

    monkeypatch.setattr(drawing_routes, "DRAWINGS_STORAGE_DIR", tmp_path)

    response = client.post(
        f"/api/manufacturing-requests/{request_id}/drawings",
        files={"file": ("drawing.pdf", b"", "application/pdf")}
    )

    assert response.status_code == 422
    assert list(tmp_path.iterdir()) == []
    assert db.drawings.count_documents({"request_id": request_id}) == 0


def test_drawing_upload_rejects_oversized_file(api, monkeypatch, tmp_path):
    client, user, _, _, db = api
    request_id = create_test_request(db, user)

    monkeypatch.setattr(drawing_routes, "DRAWINGS_STORAGE_DIR", tmp_path)
    monkeypatch.setattr(drawing_routes, "MAX_FILE_SIZE", 10)

    response = client.post(
        f"/api/manufacturing-requests/{request_id}/drawings",
        files={
            "file": (
                "drawing.pdf",
                b"x" * 11,
                "application/pdf"
            )
        }
    )

    assert response.status_code == 413
    assert list(tmp_path.iterdir()) == []
    assert db.drawings.count_documents({"request_id": request_id}) == 0


def test_drawing_upload_rejects_invalid_file_content(
    api, monkeypatch, tmp_path
):
    client, user, _, _, db = api
    request_id = create_test_request(db, user)

    monkeypatch.setattr(drawing_routes, "DRAWINGS_STORAGE_DIR", tmp_path)

    def reject_invalid_drawing(path):
        raise ValueError("Invalid drawing content.")

    monkeypatch.setattr(
        drawing_routes,
        "process_drawing",
        reject_invalid_drawing
    )

    response = client.post(
        f"/api/manufacturing-requests/{request_id}/drawings",
        files={
            "file": (
                "drawing.pdf",
                b"invalid-pdf-content",
                "application/pdf"
            )
        }
    )

    assert response.status_code == 422
    assert list(tmp_path.iterdir()) == []
    assert db.drawings.count_documents({"request_id": request_id}) == 0


def test_factory_candidates_skip_malformed_machine_records(api):
    client, user, _, _, db = api
    request_id = create_test_request(db, user)

    set_request_intelligence(db, request_id, [{"category": "CNC"}])

    db.machines.insert_many([
        {
            "_id": "malformed-category",
            "is_active": True,
            "category": None,
            "name": "Invalid Category Machine",
        },
        {
            "_id": "missing-factory",
            "is_active": True,
            "category": "CNC",
            "name": "Missing Factory Machine",
        },
    ])

    response = client.get(
        f"/api/manufacturing-requests/{request_id}/factory-candidates"
    )

    assert response.status_code == 200
    assert response.json()["count"] == 0
    assert response.json()["candidates"] == []


def test_manufacturing_request_insert_failure_returns_503(api, monkeypatch):
    client, _, _, _, db = api

    def fail_insert(*args, **kwargs):
        raise RuntimeError("Simulated database insert failure")

    monkeypatch.setattr(
        db.manufacturing_requests,
        "insert_one",
        fail_insert,
    )

    response = client.post(
        "/api/manufacturing-requests",
        json={"description": "Manufacture aluminium components"},
    )

    assert response.status_code == 503
    assert db.manufacturing_requests.count_documents({}) == 0


def test_manufacturing_final_update_failure_returns_503(api, monkeypatch):
    client, _, _, _, db = api

    async def fake_analysis(description):
        return successful_analysis(description)

    monkeypatch.setattr(
        manufacturing_routes,
        "analyse_business_request",
        fake_analysis,
    )

    def fail_update(*args, **kwargs):
        raise RuntimeError("Simulated database update failure")

    monkeypatch.setattr(
        db.manufacturing_requests,
        "update_one",
        fail_update,
    )

    response = client.post(
        "/api/manufacturing-requests",
        json={"description": "Manufacture aluminium components"},
    )

    assert response.status_code == 503
    saved = db.manufacturing_requests.find_one({})
    assert saved is not None
    assert saved["status"] == "PROCESSING"


def test_manufacturing_final_update_without_match_returns_409(
    api, monkeypatch
):
    client, _, _, _, db = api

    async def fake_analysis(description):
        return successful_analysis(description)

    monkeypatch.setattr(
        manufacturing_routes,
        "analyse_business_request",
        fake_analysis,
    )

    class NoMatchResult:
        matched_count = 0

    monkeypatch.setattr(
        db.manufacturing_requests,
        "update_one",
        lambda *args, **kwargs: NoMatchResult(),
    )

    response = client.post(
        "/api/manufacturing-requests",
        json={"description": "Manufacture aluminium components"},
    )

    assert response.status_code == 409
    saved = db.manufacturing_requests.find_one({})
    assert saved is not None
    assert saved["status"] == "PROCESSING"


def test_drawing_upload_rejects_request_already_processing(
    api, monkeypatch, tmp_path
):
    client, user, _, _, db = api
    request_id = create_test_request(db, user)

    db.manufacturing_requests.update_one(
        {"_id": request_id},
        {"$set": {"status": "PROCESSING"}},
    )

    monkeypatch.setattr(
        drawing_routes, "DRAWINGS_STORAGE_DIR", tmp_path
    )
    monkeypatch.setattr(
        drawing_routes,
        "process_drawing",
        lambda path: DrawingDocument(
            filename=path.name,
            file_type="pdf",
            page_count=1,
        ),
    )

    response = client.post(
        f"/api/manufacturing-requests/{request_id}/drawings",
        files={
            "file": (
                "drawing.pdf",
                b"fake-pdf-content",
                "application/pdf",
            )
        },
    )

    assert response.status_code == 409
    assert list(tmp_path.iterdir()) == []
    assert db.drawings.count_documents(
        {"request_id": request_id}
    ) == 0

    saved = db.manufacturing_requests.find_one(
        {"_id": request_id}
    )
    assert saved["status"] == "PROCESSING"
