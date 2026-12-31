from datetime import datetime

from pydantic import BaseModel, Field


class ManufacturingRequestCreate(BaseModel):
    description: str = Field(min_length=1, max_length=10000)


class ManufacturingRequestResponse(BaseModel):
    id: str
    description: str
    status: str
    requirements: dict | None = None
    intelligence_result: dict | None = None
    created_at: datetime


class ManufacturingRequestListResponse(BaseModel):
    success: bool = True
    count: int
    requests: list[ManufacturingRequestResponse]
