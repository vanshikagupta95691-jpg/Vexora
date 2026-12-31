from uuid import uuid4

import mongomock
import pytest
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.database.mongodb import get_mongo_db
from app.main import app


@pytest.fixture
def order_api():
    mongo_client = mongomock.MongoClient()
    db = mongo_client["vexora_order_test"]

    db.orders.create_index("request_id", unique=True)

    business = {
        "_id": str(uuid4()),
        "name": "Business User",
        "email": "business@example.com",
        "role": "BUSINESS",
        "is_active": True,
    }

    factory_owner = {
        "_id": str(uuid4()),
        "name": "Factory Owner",
        "email": "factory@example.com",
        "role": "BUSINESS",
        "is_active": True,
    }

    other_user = {
        "_id": str(uuid4()),
        "name": "Other User",
        "email": "other@example.com",
        "role": "BUSINESS",
        "is_active": True,
    }

    active_user = {"value": business}

    app.dependency_overrides[get_mongo_db] = lambda: db
    app.dependency_overrides[get_current_user] = (
        lambda: active_user["value"]
    )

    try:
        with TestClient(app) as client:
            yield (
                client,
                business,
                factory_owner,
                other_user,
                active_user,
                db,
            )
    finally:
        app.dependency_overrides.pop(get_mongo_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        mongo_client.close()


def add_request(db, user_id, request_status="ANALYSED"):
    request_id = str(uuid4())

    db.manufacturing_requests.insert_one({
        "_id": request_id,
        "user_id": user_id,
        "description": "Manufacture aluminium components",
        "status": request_status,
    })

    return request_id


def add_factory(db, owner_id):
    factory_id = str(uuid4())

    db.factories.insert_one({
        "_id": factory_id,
        "owner_id": owner_id,
        "name": "Precision Manufacturing",
    })

    return factory_id


def create_order(client, request_id, factory_id, quantity=25):
    return client.post(
        "/api/orders",
        json={
            "request_id": request_id,
            "factory_id": factory_id,
            "quantity": quantity,
            "delivery_days": 15,
            "notes": "Test manufacturing order",
        },
    )


def test_order_creation_list_and_details(order_api):
    client, business, factory_owner, _, _, db = order_api

    request_id = add_request(db, business["_id"])
    factory_id = add_factory(db, factory_owner["_id"])

    response = create_order(client, request_id, factory_id)

    assert response.status_code == 201
    assert response.json()["status"] == "PENDING_REVIEW"
    assert response.json()["quantity"] == 25

    order_id = response.json()["id"]

    saved = db.orders.find_one({"_id": order_id})
    assert saved is not None
    assert saved["user_id"] == business["_id"]

    listing = client.get("/api/orders")
    assert listing.status_code == 200
    assert listing.json()["count"] == 1

    details = client.get(f"/api/orders/{order_id}")
    assert details.status_code == 200
    assert details.json()["id"] == order_id


def test_order_creation_rejects_invalid_request_or_factory(order_api):
    client, business, factory_owner, other_user, _, db = order_api

    foreign_request = add_request(db, other_user["_id"])
    factory_id = add_factory(db, factory_owner["_id"])

    response = create_order(client, foreign_request, factory_id)
    assert response.status_code == 404

    unfinished_request = add_request(
        db,
        business["_id"],
        request_status="PROCESSING",
    )

    response = create_order(client, unfinished_request, factory_id)
    assert response.status_code == 409

    valid_request = add_request(db, business["_id"])

    response = create_order(client, valid_request, str(uuid4()))
    assert response.status_code == 404


def test_duplicate_order_is_rejected(order_api):
    client, business, factory_owner, _, _, db = order_api

    request_id = add_request(db, business["_id"])
    factory_id = add_factory(db, factory_owner["_id"])

    first = create_order(client, request_id, factory_id)
    second = create_order(client, request_id, factory_id)

    assert first.status_code == 201
    assert second.status_code == 409
    assert db.orders.count_documents({"request_id": request_id}) == 1


def test_order_list_and_details_are_private(order_api):
    client, business, factory_owner, other_user, active_user, db = order_api

    request_id = add_request(db, business["_id"])
    factory_id = add_factory(db, factory_owner["_id"])

    created = create_order(client, request_id, factory_id)
    order_id = created.json()["id"]

    active_user["value"] = other_user

    assert client.get("/api/orders").json()["count"] == 0
    assert client.get(f"/api/orders/{order_id}").status_code == 404


def test_only_factory_owner_can_advance_order_status(order_api):
    client, business, factory_owner, other_user, active_user, db = order_api

    request_id = add_request(db, business["_id"])
    factory_id = add_factory(db, factory_owner["_id"])

    created = create_order(client, request_id, factory_id)
    order_id = created.json()["id"]
    url = f"/api/orders/{order_id}/status"

    active_user["value"] = other_user

    response = client.patch(url, json={"status": "ACCEPTED"})
    assert response.status_code == 403

    active_user["value"] = factory_owner

    for new_status in ["ACCEPTED", "IN_PRODUCTION", "COMPLETED"]:
        response = client.patch(url, json={"status": new_status})
        assert response.status_code == 200
        assert response.json()["status"] == new_status

    response = client.patch(url, json={"status": "CANCELLED"})
    assert response.status_code == 409


def test_business_user_can_cancel_pending_order(order_api):
    client, business, factory_owner, _, _, db = order_api

    request_id = add_request(db, business["_id"])
    factory_id = add_factory(db, factory_owner["_id"])

    created = create_order(client, request_id, factory_id)
    order_id = created.json()["id"]

    response = client.patch(
        f"/api/orders/{order_id}/status",
        json={"status": "CANCELLED"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "CANCELLED"


def test_order_validation_rejects_invalid_data(order_api):
    client, business, factory_owner, _, _, db = order_api

    request_id = add_request(db, business["_id"])
    factory_id = add_factory(db, factory_owner["_id"])

    response = create_order(client, request_id, factory_id, quantity=0)
    assert response.status_code == 422

    response = client.post(
        "/api/orders",
        json={
            "request_id": "invalid-id",
            "factory_id": factory_id,
            "quantity": 10,
        },
    )
    assert response.status_code == 422
