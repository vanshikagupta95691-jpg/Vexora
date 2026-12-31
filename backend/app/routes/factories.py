
from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.limiter import limiter
from app.core.security import get_current_user
from app.database.mongodb import get_mongo_db
from app.schemas.factory import (
    FactoryCreate,
    FactoryUpdate,
    FactoryResponse,
    FactoryListResponse,
)

router = APIRouter(prefix="/factories", tags=["Factories"])


def serialize_factory(item: dict):
    return FactoryResponse(
        id=item["_id"],
        name=item["name"],
        description=item.get("description"),
        address=item.get("address"),
        city=item.get("city"),
        state=item.get("state"),
        country=item.get("country"),
        contact_email=item.get("contact_email"),
        phone=item.get("phone"),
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


@router.post("", response_model=FactoryResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
def create_factory(
    request: Request,
    data: FactoryCreate,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    item = {
        "_id": str(uuid4()),
        "owner_id": user["_id"],
        **data.model_dump(),
        "created_at": now,
        "updated_at": now,
    }
    db.factories.insert_one(item)
    return serialize_factory(item)


@router.get("", response_model=FactoryListResponse)
def list_factories(
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    items = list(
        db.factories.find({"owner_id": user["_id"]}).sort("created_at", -1)
    )
    return FactoryListResponse(
        count=len(items),
        factories=[serialize_factory(item) for item in items],
    )


@router.get("/{factory_id}", response_model=FactoryResponse)
def get_factory(
    factory_id: UUID,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    return serialize_factory(get_owned_factory(factory_id, user, db))


@router.patch("/{factory_id}", response_model=FactoryResponse)
def update_factory(
    factory_id: UUID,
    data: FactoryUpdate,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    item = get_owned_factory(factory_id, user, db)
    updates = data.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(
            status_code=422,
            detail="At least one field must be provided.",
        )

    updates["updated_at"] = datetime.now(timezone.utc)
    db.factories.update_one({"_id": item["_id"]}, {"$set": updates})
    item.update(updates)

    return serialize_factory(item)


@router.delete("/{factory_id}")
def delete_factory(
    factory_id: UUID,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    item = get_owned_factory(factory_id, user, db)

    if db.orders.count_documents({"factory_id": item["_id"]}) > 0:
        raise HTTPException(
            status_code=409,
            detail="Factory cannot be deleted while it has existing orders.",
        )

    db.machines.delete_many({"factory_id": item["_id"]})
    db.factories.delete_one({"_id": item["_id"]})
    return {"success": True, "message": "Factory deleted successfully."}
