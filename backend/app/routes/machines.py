
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.limiter import limiter
from app.core.security import get_current_user
from app.database.mongodb import get_mongo_db
from app.schemas.machine import (
    MachineCreate,
    MachineUpdate,
    MachineResponse,
    MachineListResponse,
)

router = APIRouter(prefix="/factories", tags=["Machines"])


def serialize_machine(item: dict):
    return MachineResponse(
        id=item["_id"],
        factory_id=item["factory_id"],
        name=item["name"],
        category=item["category"],
        manufacturing_process=item.get("manufacturing_process"),
        description=item.get("description"),
        capacity_per_day=item.get("capacity_per_day"),
        is_active=item["is_active"],
        created_at=item["created_at"],
    )


def get_owned_factory(factory_id: UUID, user: dict, db):
    item = db.factories.find_one({
        "_id": str(factory_id),
        "owner_id": user["_id"],
    })
    if item is None:
        raise HTTPException(status_code=404, detail="Factory not found.")
    return item


def get_factory_machine(factory_id: UUID, machine_id: UUID, user: dict, db):
    factory = get_owned_factory(factory_id, user, db)
    item = db.machines.find_one({
        "_id": str(machine_id),
        "factory_id": factory["_id"],
    })
    if item is None:
        raise HTTPException(status_code=404, detail="Machine not found.")
    return item


@router.post(
    "/{factory_id}/machines",
    response_model=MachineResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("15/minute")
def create_machine(
    request: Request,
    factory_id: UUID,
    data: MachineCreate,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    factory = get_owned_factory(factory_id, user, db)
    now = datetime.now(timezone.utc)

    item = {
        "_id": str(uuid4()),
        "factory_id": factory["_id"],
        **data.model_dump(),
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    }
    db.machines.insert_one(item)
    return serialize_machine(item)


@router.get("/{factory_id}/machines", response_model=MachineListResponse)
def list_machines(
    factory_id: UUID,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    factory = get_owned_factory(factory_id, user, db)
    items = list(
        db.machines.find({"factory_id": factory["_id"]}).sort("created_at", -1)
    )
    return MachineListResponse(
        count=len(items),
        machines=[serialize_machine(item) for item in items],
    )


@router.patch(
    "/{factory_id}/machines/{machine_id}",
    response_model=MachineResponse,
)
def update_machine(
    factory_id: UUID,
    machine_id: UUID,
    data: MachineUpdate,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    item = get_factory_machine(factory_id, machine_id, user, db)
    updates = data.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=422,
            detail="At least one field must be provided.",
        )

    updates["updated_at"] = datetime.now(timezone.utc)
    db.machines.update_one(
        {"_id": item["_id"]},
        {"$set": updates},
    )
    item.update(updates)

    return serialize_machine(item)


@router.delete("/{factory_id}/machines/{machine_id}")
def delete_machine(
    factory_id: UUID,
    machine_id: UUID,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    item = get_factory_machine(factory_id, machine_id, user, db)
    db.machines.delete_one({"_id": item["_id"]})
    return {"success": True, "message": "Machine deleted successfully."}
