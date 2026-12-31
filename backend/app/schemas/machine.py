from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator


class MachineCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    category: str = Field(min_length=2, max_length=150)
    manufacturing_process: str | None = Field(default=None, max_length=150)
    description: str | None = None
    capacity_per_day: int | None = Field(default=None, gt=0)

    @field_validator("name", "category")
    @classmethod
    def clean_required_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be blank.")
        return value


class MachineUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    category: str | None = Field(default=None, min_length=2, max_length=150)
    manufacturing_process: str | None = Field(default=None, max_length=150)
    description: str | None = None
    capacity_per_day: int | None = Field(default=None, gt=0)
    is_active: bool | None = None

    @field_validator("name", "category")
    @classmethod
    def clean_required_text(cls, value):
        if value is None:
            raise ValueError("This field cannot be null.")
        value = value.strip()
        if not value:
            raise ValueError("This field cannot be blank.")
        return value


class MachineResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    factory_id: str
    name: str
    category: str
    manufacturing_process: str | None
    description: str | None
    capacity_per_day: int | None
    is_active: bool
    created_at: datetime


class MachineListResponse(BaseModel):
    success: bool = True
    count: int
    machines: list[MachineResponse]
