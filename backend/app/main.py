from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded

from app.core.limiter import limiter
from app.core.config import get_settings
from app.database.mongodb import initialize_indexes, close_mongo_connection
from app.routes.auth import router as auth_router
from app.routes.manufacturing import router as manufacturing_router
from app.routes.drawings import router as drawings_router
from app.routes.factories import router as factories_router
from app.routes.machines import router as machines_router
from app.routes.orders import router as orders_router

@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        initialize_indexes()
        yield
    finally:
        close_mongo_connection()


app = FastAPI(
    title="VÉXORA API",
    version="1.0.0",
    lifespan=lifespan,
)

settings = get_settings()
allowed_origins = [
    origin.strip()
    for origin in settings.CORS_ORIGINS.split(",")
    if origin.strip()
]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

app.include_router(auth_router, prefix="/api")
app.include_router(manufacturing_router, prefix="/api")
app.include_router(drawings_router, prefix="/api")
app.include_router(factories_router, prefix="/api")
app.include_router(machines_router, prefix="/api")
app.include_router(orders_router, prefix="/api")


@app.get("/api/health", tags=["Health"])
def health_check():
    return {"success": True, "message": "VÉXORA backend is running."}
