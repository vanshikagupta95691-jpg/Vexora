
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status

from app.ai import analyse_business_request_with_drawing
from app.ai.drawing_processor import MAX_FILE_SIZE_MB, process_drawing
from app.core.limiter import limiter
from app.core.security import get_current_user
from app.database.mongodb import get_mongo_db

router = APIRouter(prefix="/manufacturing-requests", tags=["Drawing Uploads"])

DRAWINGS_STORAGE_DIR = Path(__file__).resolve().parents[2] / "uploads" / "drawings"
MAX_FILE_SIZE = MAX_FILE_SIZE_MB * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}


def _mark_request_failed(db, request_id, user_id):
    try:
        db.manufacturing_requests.update_one(
            {
                "_id": request_id,
                "user_id": user_id,
                "status": "PROCESSING",
            },
            {
                "$set": {
                    "status": "FAILED",
                    "updated_at": datetime.now(timezone.utc),
                }
            },
        )
    except Exception:
        pass


def _remove_uploaded_file(storage_path):
    if storage_path is None:
        return

    try:
        storage_path.unlink(missing_ok=True)
    except OSError:
        pass


def _remove_drawing_record(db, drawing_id):
    if drawing_id is None:
        return

    try:
        db.drawings.delete_one({"_id": drawing_id})
    except Exception:
        pass


@router.post("/{request_id}/drawings", status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
async def upload_manufacturing_drawing(
    request: Request,
    request_id: UUID,
    file: UploadFile = File(...),
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    item = db.manufacturing_requests.find_one(
        {
            "_id": str(request_id),
            "user_id": user["_id"],
        }
    )

    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Manufacturing request not found.",
        )

    original_name = Path(file.filename or "drawing").name
    extension = Path(original_name).suffix.lower()

    if extension not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=415,
            detail="Unsupported drawing file type.",
        )

    storage_path = None
    processing_started = False
    drawing_id = None
    file_size = 0

    try:
        DRAWINGS_STORAGE_DIR.mkdir(parents=True, exist_ok=True)
        storage_path = DRAWINGS_STORAGE_DIR / f"{uuid4().hex}{extension}"

        with storage_path.open("wb") as output:
            while True:
                chunk = await file.read(1024 * 1024)

                if not chunk:
                    break

                file_size += len(chunk)

                if file_size > MAX_FILE_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail=f"Drawing file exceeds the {MAX_FILE_SIZE_MB} MB limit.",
                    )

                output.write(chunk)

        if file_size == 0:
            raise HTTPException(
                status_code=422,
                detail="The uploaded drawing file is empty.",
            )

        document = process_drawing(storage_path)

        now = datetime.now(timezone.utc)

        processing_update = db.manufacturing_requests.update_one(
            {
                "_id": item["_id"],
                "user_id": user["_id"],
                "status": {"$in": ["ANALYSED", "FAILED"]},
            },
            {
                "$set": {
                    "status": "PROCESSING",
                    "updated_at": now,
                }
            },
        )

        if processing_update.matched_count != 1:
            raise HTTPException(
                status_code=409,
                detail="This manufacturing request is already being processed or is unavailable.",
            )

        processing_started = True

        result = await analyse_business_request_with_drawing(
            item["description"],
            str(storage_path),
        )

        drawing = {
            "_id": str(uuid4()),
            "request_id": item["_id"],
            "filename": original_name,
            "storage_path": str(storage_path),
            "file_type": extension.lstrip("."),
            "file_size": file_size,
            "page_count": document.page_count,
            "drawing_specifications": (
                result.drawing_specifications.model_dump(mode="json")
            ),
            "created_at": datetime.now(timezone.utc),
        }

        drawing_id = drawing["_id"]
        db.drawings.insert_one(drawing)

        updates = {
            "requirements": result.intelligence.requirements.model_dump(
                mode="json"
            ),
            "intelligence_result": result.model_dump(mode="json"),
            "status": "ANALYSED",
            "updated_at": datetime.now(timezone.utc),
        }

        final_update = db.manufacturing_requests.update_one(
            {
                "_id": item["_id"],
                "user_id": user["_id"],
                "status": "PROCESSING",
            },
            {"$set": updates},
        )

        if final_update.matched_count != 1:
            raise HTTPException(
                status_code=409,
                detail="Manufacturing request status changed unexpectedly. Please try again.",
            )

        return {
            "success": True,
            "drawing": {
                "id": drawing["_id"],
                "request_id": drawing["request_id"],
                "filename": drawing["filename"],
                "file_type": drawing["file_type"],
                "file_size": drawing["file_size"],
                "page_count": drawing["page_count"],
                "drawing_specifications": drawing["drawing_specifications"],
                "created_at": drawing["created_at"],
            },
            "manufacturing_request": {
                "id": item["_id"],
                "description": item["description"],
                **updates,
            },
        }

    except HTTPException:
        if processing_started:
            _mark_request_failed(db, item["_id"], user["_id"])

        _remove_drawing_record(db, drawing_id)
        _remove_uploaded_file(storage_path)
        raise

    except ValueError as exc:
        if processing_started:
            _mark_request_failed(db, item["_id"], user["_id"])

        _remove_drawing_record(db, drawing_id)
        _remove_uploaded_file(storage_path)

        raise HTTPException(
            status_code=422,
            detail="The drawing could not be processed.",
        ) from exc

    except RuntimeError as exc:
        if processing_started:
            _mark_request_failed(db, item["_id"], user["_id"])

        _remove_drawing_record(db, drawing_id)
        _remove_uploaded_file(storage_path)

        raise HTTPException(
            status_code=503,
            detail="Drawing analysis is temporarily unavailable.",
        ) from exc

    except Exception as exc:
        if processing_started:
            _mark_request_failed(db, item["_id"], user["_id"])

        _remove_drawing_record(db, drawing_id)
        _remove_uploaded_file(storage_path)

        raise HTTPException(
            status_code=500,
            detail="Drawing analysis could not be completed.",
        ) from exc

    finally:
        await file.close()
