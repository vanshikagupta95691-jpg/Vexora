from datetime import datetime, timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pymongo.errors import DuplicateKeyError

from app.core.limiter import limiter
from app.core.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from app.database.mongodb import get_mongo_db
from app.schemas.auth import AuthResponse, LoginRequest, RegisterRequest, UserResponse

router = APIRouter(prefix="/auth", tags=["Authentication"])


def user_response(user: dict) -> UserResponse:
    return UserResponse(
        id=str(user.get("_id", user.get("id"))),
        name=user["name"],
        email=user["email"],
        role=user["role"],
        is_active=user["is_active"],
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
def register(request: Request, data: RegisterRequest, db=Depends(get_mongo_db)):
    if db.users.find_one({"email": data.email}):
        raise HTTPException(status_code=409, detail="Email is already registered.")

    now = datetime.now(timezone.utc)
    user = {
        "_id": str(uuid4()),
        "name": data.name,
        "email": data.email,
        "hashed_password": hash_password(data.password),
        "role": "BUSINESS",
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    }

    try:
        db.users.insert_one(user)
    except DuplicateKeyError:
        raise HTTPException(status_code=409, detail="Email is already registered.")

    return AuthResponse(
        access_token=create_access_token(user["_id"]),
        user=user_response(user),
    )


@router.post("/login", response_model=AuthResponse)
@limiter.limit("5/minute")
def login(request: Request, data: LoginRequest, db=Depends(get_mongo_db)):
    user = db.users.find_one({"email": data.email})

    if (
        user is None
        or not user.get("is_active", False)
        or not verify_password(data.password, user["hashed_password"])
    ):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    return AuthResponse(
        access_token=create_access_token(user["_id"]),
        user=user_response(user),
    )


@router.get("/me", response_model=UserResponse)
def get_me(user: dict = Depends(get_current_user)):
    return user_response(user)
