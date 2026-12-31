from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


OrderStatus = Literal[
    "PENDING_REVIEW",
    "ACCEPTED",
    "IN_PRODUCTION",
    "COMPLETED",
    "CANCELLED",
]


class OrderCreate(BaseModel):
    request_id: str
    factory_id: str
    quantity: int = Field(gt=0)
    delivery_days: int | None = Field(default=None, gt=0)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("request_id", "factory_id")
    @classmethod
    def validate_ids(cls, value):
        from uuid import UUID

        return str(UUID(value))


class OrderStatusUpdate(BaseModel):
    status: OrderStatus


class OrderResponse(BaseModel):
    id: str
    request_id: str
    factory_id: str
    quantity: int
    delivery_days: int | None
    notes: str | None
    status: OrderStatus
    created_at: datetime
    updated_at: datetime


class OrderListResponse(BaseModel):
    success: bool = True
    count: int
    orders: list[OrderResponse]
