from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pymongo.errors import DuplicateKeyError

from app.core.security import get_current_user
from app.database.mongodb import get_mongo_db
from app.schemas.order import (
    OrderCreate,
    OrderListResponse,
    OrderResponse,
    OrderStatusUpdate,
)

router = APIRouter(prefix="/orders", tags=["Manufacturing Orders"])


def serialize_order(item):
    return OrderResponse(
        id=item["_id"],
        request_id=item["request_id"],
        factory_id=item["factory_id"],
        quantity=item["quantity"],
        delivery_days=item.get("delivery_days"),
        notes=item.get("notes"),
        status=item["status"],
        created_at=item["created_at"],
        updated_at=item["updated_at"],
    )


def get_owned_order(order_id, user, db):
    item = db.orders.find_one({
        "_id": str(order_id),
        "user_id": user["_id"],
    })
    if item is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    return item


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_order(
    data: OrderCreate,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    request_item = db.manufacturing_requests.find_one({
        "_id": data.request_id,
        "user_id": user["_id"],
    })

    if request_item is None:
        raise HTTPException(
            status_code=404,
            detail="Manufacturing request not found.",
        )

    if request_item.get("status") != "ANALYSED":
        raise HTTPException(
            status_code=409,
            detail="Only analysed manufacturing requests can become orders.",
        )

    factory = db.factories.find_one({"_id": data.factory_id})
    if factory is None:
        raise HTTPException(status_code=404, detail="Factory not found.")

    if db.orders.find_one({"request_id": data.request_id}) is not None:
        raise HTTPException(
            status_code=409,
            detail="An order already exists for this manufacturing request.",
        )

    now = datetime.now(timezone.utc)
    item = {
        "_id": str(uuid4()),
        "user_id": user["_id"],
        "request_id": data.request_id,
        "factory_id": data.factory_id,
        "quantity": data.quantity,
        "delivery_days": data.delivery_days,
        "notes": data.notes.strip() if data.notes else None,
        "status": "PENDING_REVIEW",
        "created_at": now,
        "updated_at": now,
    }

    try:
        db.orders.insert_one(item)
    except DuplicateKeyError:
        raise HTTPException(
            status_code=409,
            detail="An order already exists for this manufacturing request.",
        )

    return serialize_order(item)


@router.get("", response_model=OrderListResponse)
def list_orders(
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    items = list(
        db.orders.find({"user_id": user["_id"]}).sort("created_at", -1)
    )
    return OrderListResponse(
        count=len(items),
        orders=[serialize_order(item) for item in items],
    )


@router.get("/{order_id}", response_model=OrderResponse)
def get_order(
    order_id: UUID,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    return serialize_order(get_owned_order(order_id, user, db))


@router.patch("/{order_id}/status", response_model=OrderResponse)
def update_order_status(
    order_id: UUID,
    data: OrderStatusUpdate,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    item = db.orders.find_one({"_id": str(order_id)})
    if item is None:
        raise HTTPException(status_code=404, detail="Order not found.")

    new_status = data.status

    allowed_transitions = {
        "PENDING_REVIEW": {"ACCEPTED", "CANCELLED"},
        "ACCEPTED": {"IN_PRODUCTION", "CANCELLED"},
        "IN_PRODUCTION": {"COMPLETED"},
        "COMPLETED": set(),
        "CANCELLED": set(),
    }

    if new_status not in allowed_transitions[item["status"]]:
        raise HTTPException(
            status_code=409,
            detail="This order status transition is not allowed.",
        )

    is_admin = user.get("role") == "ADMIN"
    is_customer = item["user_id"] == user["_id"]
    factory = db.factories.find_one({"_id": item["factory_id"]})
    is_factory_owner = factory is not None and factory.get("owner_id") == user["_id"]

    if new_status == "CANCELLED":
        if not is_admin and not (
            is_customer and item["status"] == "PENDING_REVIEW"
        ):
            raise HTTPException(
                status_code=403,
                detail="You cannot cancel this order.",
            )
    elif not is_admin and not is_factory_owner:
        raise HTTPException(
            status_code=403,
            detail="Only the selected factory owner can update this order.",
        )

    now = datetime.now(timezone.utc)
    result = db.orders.update_one(
        {
            "_id": item["_id"],
            "status": item["status"],
        },
        {"$set": {"status": new_status, "updated_at": now}},
    )

    if result.modified_count != 1:
        raise HTTPException(
            status_code=409,
            detail="Order status was changed by another request. Please refresh and try again.",
        )

    item["status"] = new_status
    item["updated_at"] = now

    return serialize_order(item)
