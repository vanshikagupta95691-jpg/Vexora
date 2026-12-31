from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator


class FactoryCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    description: str | None = None
    address: str | None = None
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    contact_email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=30)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Factory name cannot be blank.")
        return value


class FactoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = None
    address: str | None = None
    city: str | None = Field(default=None, max_length=100)
    state: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, max_length=100)
    contact_email: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=30)

    @field_validator("name")
    @classmethod
    def clean_name(cls, value):
        if value is None:
            raise ValueError("Factory name cannot be null.")
        value = value.strip()
        if not value:
            raise ValueError("Factory name cannot be blank.")
        return value


class FactoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None
    address: str | None
    city: str | None
    state: str | None
    country: str | None
    contact_email: str | None
    phone: str | None
    created_at: datetime


class FactoryListResponse(BaseModel):
    success: bool = True
    count: int
    factories: list[FactoryResponse]
