from functools import lru_cache

import certifi
from pymongo import ASCENDING, DESCENDING, MongoClient
from pymongo.database import Database

from app.core.config import get_settings


@lru_cache
def get_mongo_client() -> MongoClient:
    settings = get_settings()

    if not settings.MONGODB_URI:
        raise RuntimeError("MongoDB connection URI is not configured.")

    return MongoClient(
        settings.MONGODB_URI,
        tlsCAFile=certifi.where(),
        serverSelectionTimeoutMS=15000,
        connectTimeoutMS=10000,
    )


def get_database() -> Database:
    settings = get_settings()
    return get_mongo_client()[settings.MONGODB_DATABASE]


def initialize_indexes() -> None:
    db = get_database()

    db.users.create_index(
        [("email", ASCENDING)],
        unique=True,
        name="unique_user_email",
    )
    db.factories.create_index([("owner_id", ASCENDING)])
    db.machines.create_index([("factory_id", ASCENDING)])
    db.manufacturing_requests.create_index(
        [("user_id", ASCENDING), ("created_at", DESCENDING)]
    )
    db.drawings.create_index([("request_id", ASCENDING)])
    db.orders.create_index(
        [("user_id", ASCENDING), ("created_at", DESCENDING)]
    )
    db.orders.create_index([("factory_id", ASCENDING), ("status", ASCENDING)])
    db.orders.create_index([("request_id", ASCENDING)], unique=True)



def close_mongo_connection() -> None:
    if get_mongo_client.cache_info().currsize:
        get_mongo_client().close()
        get_mongo_client.cache_clear()


def get_mongo_db():
    return get_database()
