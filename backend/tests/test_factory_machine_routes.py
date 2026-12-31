
import mongomock
import pytest
from fastapi.testclient import TestClient

from app.core.security import get_current_user
from app.database.mongodb import get_mongo_db
from app.main import app


@pytest.fixture
def factory_api():
    db = mongomock.MongoClient().vexora_test

    active_user = [
        {
            "_id": "first-user",
            "name": "First User",
            "email": "first@example.com",
            "role": "BUSINESS",
            "is_active": True,
        }
    ]

    second = {
        "_id": "second-user",
        "name": "Second User",
        "email": "second@example.com",
        "role": "BUSINESS",
        "is_active": True,
    }

    app.dependency_overrides[get_mongo_db] = lambda: db
    app.dependency_overrides[get_current_user] = lambda: active_user[0]

    with TestClient(app) as client:
        yield client, active_user, second, db

    app.dependency_overrides.clear()


def test_factory_crud_and_owner_isolation(factory_api):
    client, active_user, second, _ = factory_api

    response = client.post(
        "/api/factories",
        json={
            "name": "Test Factory",
            "city": "Delhi",
            "country": "India",
        },
    )

    assert response.status_code == 201
    factory_id = response.json()["id"]

    response = client.get("/api/factories")
    assert response.status_code == 200
    assert response.json()["count"] == 1

    response = client.get(f"/api/factories/{factory_id}")
    assert response.status_code == 200

    response = client.patch(
        f"/api/factories/{factory_id}",
        json={"name": "Updated Factory"},
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Updated Factory"

    active_user[0] = second

    response = client.get(f"/api/factories/{factory_id}")
    assert response.status_code == 404

    active_user[0] = {
        "_id": "first-user",
        "name": "First User",
        "email": "first@example.com",
        "role": "BUSINESS",
        "is_active": True,
    }

    response = client.delete(f"/api/factories/{factory_id}")
    assert response.status_code == 200

    response = client.get(f"/api/factories/{factory_id}")
    assert response.status_code == 404


def test_machine_crud_and_owner_isolation(factory_api):
    client, active_user, second, _ = factory_api

    factory = client.post(
        "/api/factories",
        json={"name": "Machine Test Factory"},
    )
    assert factory.status_code == 201
    factory_id = factory.json()["id"]

    response = client.post(
        f"/api/factories/{factory_id}/machines",
        json={
            "name": "CNC Machine",
            "category": "CNC",
            "manufacturing_process": "Milling",
            "capacity_per_day": 100,
        },
    )

    assert response.status_code == 201
    machine_id = response.json()["id"]

    response = client.get(
        f"/api/factories/{factory_id}/machines"
    )
    assert response.status_code == 200
    assert response.json()["count"] == 1

    response = client.patch(
        f"/api/factories/{factory_id}/machines/{machine_id}",
        json={"capacity_per_day": 150},
    )
    assert response.status_code == 200
    assert response.json()["capacity_per_day"] == 150

    active_user[0] = second

    response = client.get(
        f"/api/factories/{factory_id}/machines"
    )
    assert response.status_code == 404

    active_user[0] = {
        "_id": "first-user",
        "name": "First User",
        "email": "first@example.com",
        "role": "BUSINESS",
        "is_active": True,
    }

    response = client.delete(
        f"/api/factories/{factory_id}/machines/{machine_id}"
    )
    assert response.status_code == 200

    response = client.get(
        f"/api/factories/{factory_id}/machines"
    )
    assert response.status_code == 200
    assert response.json()["count"] == 0


def test_machine_creation_rejects_invalid_capacity(factory_api):
    client, _, _, _ = factory_api

    factory = client.post(
        "/api/factories",
        json={"name": "Capacity Test Factory"},
    )
    factory_id = factory.json()["id"]

    response = client.post(
        f"/api/factories/{factory_id}/machines",
        json={
            "name": "CNC Machine",
            "category": "CNC",
            "capacity_per_day": 0,
        },
    )

    assert response.status_code == 422


def test_machine_creation_rejects_another_users_factory(factory_api):
    client, active_user, second, _ = factory_api

    active_user[0] = second

    factory = client.post(
        "/api/factories",
        json={"name": "Second User Factory"},
    )
    assert factory.status_code == 201
    factory_id = factory.json()["id"]

    active_user[0] = {
        "_id": "first-user",
        "name": "First User",
        "email": "first@example.com",
        "role": "BUSINESS",
        "is_active": True,
    }

    response = client.post(
        f"/api/factories/{factory_id}/machines",
        json={
            "name": "CNC Machine",
            "category": "CNC",
        },
    )

    assert response.status_code == 404


def test_deleting_factory_also_deletes_its_machines(factory_api):
    client, _, _, db = factory_api

    factory = client.post(
        "/api/factories",
        json={"name": "Cascade Test Factory"},
    )
    factory_id = factory.json()["id"]

    machine = client.post(
        f"/api/factories/{factory_id}/machines",
        json={
            "name": "CNC Machine",
            "category": "CNC",
        },
    )

    assert machine.status_code == 201
    assert db.machines.count_documents(
        {"factory_id": factory_id}
    ) == 1

    response = client.delete(f"/api/factories/{factory_id}")
    assert response.status_code == 200

    assert db.machines.count_documents(
        {"factory_id": factory_id}
    ) == 0


def test_factory_deletion_is_blocked_when_orders_exist(factory_api):
    client, _, _, db = factory_api

    factory = client.post(
        "/api/factories",
        json={"name": "Factory With Orders"},
    )
    assert factory.status_code == 201
    factory_id = factory.json()["id"]

    db.orders.insert_one({
        "_id": f"test-order-{factory_id}",
        "factory_id": factory_id,
    })

    response = client.delete(f"/api/factories/{factory_id}")

    assert response.status_code == 409
    assert client.get(f"/api/factories/{factory_id}").status_code == 200
    assert db.orders.count_documents({"factory_id": factory_id}) == 1


def test_factory_update_rejects_invalid_name(factory_api):
    client, _, _, _ = factory_api

    factory = client.post(
        "/api/factories",
        json={"name": "Valid Factory"},
    )
    factory_id = factory.json()["id"]

    for invalid_value in [None, "", " "]:
        response = client.patch(
            f"/api/factories/{factory_id}",
            json={"name": invalid_value},
        )
        assert response.status_code == 422

    response = client.get(f"/api/factories/{factory_id}")
    assert response.json()["name"] == "Valid Factory"


def test_machine_update_rejects_invalid_required_fields(factory_api):
    client, _, _, _ = factory_api

    factory = client.post(
        "/api/factories",
        json={"name": "Machine Validation Factory"},
    )
    factory_id = factory.json()["id"]

    machine = client.post(
        f"/api/factories/{factory_id}/machines",
        json={"name": "CNC Machine", "category": "CNC"},
    )
    machine_id = machine.json()["id"]

    machine_url = (
        f"/api/factories/{factory_id}/machines/{machine_id}"
    )

    for field in ["name", "category"]:
        for invalid_value in [None, "", "   "]:
            response = client.patch(
                machine_url,
                json={field: invalid_value},
            )
            assert response.status_code == 422

    response = client.get(
        f"/api/factories/{factory_id}/machines"
    )
    assert response.json()["machines"][0]["name"] == "CNC Machine"


def test_factory_update_rejects_empty_body(factory_api):
    client, _, _, _ = factory_api

    factory = client.post(
        "/api/factories",
        json={"name": "Empty Update Factory"},
    )
    factory_id = factory.json()["id"]

    response = client.patch(
        f"/api/factories/{factory_id}",
        json={},
    )

    assert response.status_code == 422


def test_machine_update_rejects_empty_body(factory_api):
    client, _, _, _ = factory_api

    factory = client.post(
        "/api/factories",
        json={"name": "Empty Update Factory"},
    )
    factory_id = factory.json()["id"]

    machine = client.post(
        f"/api/factories/{factory_id}/machines",
        json={"name": "CNC Machine", "category": "CNC"},
    )
    machine_id = machine.json()["id"]

    response = client.patch(
        f"/api/factories/{factory_id}/machines/{machine_id}",
        json={},
    )

    assert response.status_code == 422
