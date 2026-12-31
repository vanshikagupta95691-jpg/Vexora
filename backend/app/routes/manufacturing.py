from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.ai import (
    analyse_business_request,
    FactoryMatchEvidence,
    explain_factory_match,
)
from app.core.limiter import limiter
from app.core.security import get_current_user
from app.database.mongodb import get_mongo_db
from app.schemas.manufacturing import (
    ManufacturingRequestCreate,
    ManufacturingRequestListResponse,
    ManufacturingRequestResponse,
)

router = APIRouter(
    prefix="/manufacturing-requests",
    tags=["Manufacturing Requests"],
)


def serialize_request(item: dict):
    return ManufacturingRequestResponse(
        id=item["_id"],
        description=item["description"],
        status=item["status"],
        requirements=item.get("requirements"),
        intelligence_result=item.get("intelligence_result"),
        created_at=item["created_at"],
    )


def get_owned_request(request_id: UUID, user: dict, db):
    item = db.manufacturing_requests.find_one({
        "_id": str(request_id),
        "user_id": user["_id"],
    })
    if item is None:
        raise HTTPException(
            status_code=404,
            detail="Manufacturing request not found.",
        )
    return item


def _mark_request_failed(db, request_id: str, user_id: str):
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


@router.post(
    "",
    response_model=ManufacturingRequestResponse,
    status_code=status.HTTP_201_CREATED,
)
@limiter.limit("10/minute")
async def create_manufacturing_request(
    request: Request,
    data: ManufacturingRequestCreate,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    now = datetime.now(timezone.utc)
    item = {
        "_id": str(uuid4()),
        "user_id": user["_id"],
        "description": data.description.strip(),
        "status": "PROCESSING",
        "requirements": None,
        "intelligence_result": None,
        "created_at": now,
        "updated_at": now,
    }

    try:
        db.manufacturing_requests.insert_one(item)
    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Manufacturing request storage is temporarily unavailable.",
        )

    try:
        result = await analyse_business_request(item["description"])
        updates = {
            "requirements": result.intelligence.requirements.model_dump(
                mode="json"
            ),
            "intelligence_result": result.model_dump(mode="json"),
            "status": "ANALYSED",
            "updated_at": datetime.now(timezone.utc),
        }

    except ValueError:
        _mark_request_failed(db, item["_id"], user["_id"])
        raise HTTPException(
            status_code=422,
            detail="The manufacturing description could not be processed.",
        )

    except RuntimeError:
        _mark_request_failed(db, item["_id"], user["_id"])
        raise HTTPException(
            status_code=503,
            detail="Manufacturing analysis is temporarily unavailable.",
        )

    except Exception:
        _mark_request_failed(db, item["_id"], user["_id"])
        raise HTTPException(
            status_code=500,
            detail="Manufacturing analysis could not be completed.",
        )

    try:
        final_update = db.manufacturing_requests.update_one(
            {
                "_id": item["_id"],
                "user_id": user["_id"],
                "status": "PROCESSING",
            },
            {"$set": updates},
        )
    except Exception:
        _mark_request_failed(db, item["_id"], user["_id"])
        raise HTTPException(
            status_code=503,
            detail="Manufacturing request storage is temporarily unavailable.",
        )

    if final_update.matched_count != 1:
        raise HTTPException(
            status_code=409,
            detail="Manufacturing request changed before analysis could be saved.",
        )

    item.update(updates)
    return serialize_request(item)


@router.get("", response_model=ManufacturingRequestListResponse)
def list_manufacturing_requests(
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    items = list(
        db.manufacturing_requests.find(
            {"user_id": user["_id"]}
        ).sort("created_at", -1)
    )
    return ManufacturingRequestListResponse(
        count=len(items),
        requests=[serialize_request(item) for item in items],
    )


@router.get(
    "/{request_id}",
    response_model=ManufacturingRequestResponse,
)
def get_manufacturing_request(
    request_id: UUID,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    return serialize_request(get_owned_request(request_id, user, db))


@router.get("/{request_id}/factory-candidates")
def get_factory_candidates(
    request_id: UUID,
    db=Depends(get_mongo_db),
    user: dict = Depends(get_current_user),
):
    item = get_owned_request(request_id, user, db)

    if not item.get("intelligence_result"):
        raise HTTPException(
            status_code=409,
            detail="Manufacturing analysis is not available.",
        )

    intelligence = item["intelligence_result"].get("intelligence", {})
    process_analyses = intelligence.get("process_analyses", [])

    required_categories = []
    seen_categories = set()

    for analysis in process_analyses:
        for category in analysis.get("machine_categories", []):
            name = category.get("category", "").strip()
            if name and name.casefold() not in seen_categories:
                seen_categories.add(name.casefold())
                required_categories.append({
                    "category": name,
                    "purpose": category.get("purpose"),
                    "required_process": category.get("required_process"),
                })

    if not required_categories:
        return {
            "success": True,
            "request_id": item["_id"],
            "count": 0,
            "candidates": [],
            "message": "No machine categories were identified for this request.",
        }

    required_lookup = {
        value["category"].casefold(): value
        for value in required_categories
    }

    requirements = item.get("requirements") or {}
    quantity = requirements.get("quantity")
    deadline = requirements.get("deadline_days")

    valid_quantity = (
        isinstance(quantity, int)
        and not isinstance(quantity, bool)
        and quantity > 0
    )
    valid_deadline = (
        isinstance(deadline, int)
        and not isinstance(deadline, bool)
        and deadline > 0
    )

    machines = db.machines.find(
        {"is_active": True}
    ).sort("name", 1)

    candidates = {}

    for machine in machines:
        category_value = machine.get("category")
        factory_id_value = machine.get("factory_id")

        if not isinstance(category_value, str):
            continue

        category_name = category_value.strip()

        if not category_name:
            continue

        if not isinstance(factory_id_value, str) or not factory_id_value:
            continue

        required = required_lookup.get(category_name.casefold())

        if required is None:
            continue

        factory = db.factories.find_one({
            "_id": factory_id_value
        })
        if factory is None:
            continue

        factory_id = factory["_id"]

        if factory_id not in candidates:
            explanation = None

            if valid_quantity:
                evidence = FactoryMatchEvidence(
                    factory_name=factory["name"],
                    order_quantity=quantity,
                    machine_capabilities_match=None,
                    available_capacity=None,
                    deadline_days=deadline if valid_deadline else None,
                )
                explanation = explain_factory_match(evidence)

            candidates[factory_id] = {
                "factory_id": factory_id,
                "factory_name": factory["name"],
                "city": factory.get("city"),
                "state": factory.get("state"),
                "country": factory.get("country"),
                "status": "needs_review",
                "explanation": (
                    explanation.model_dump(mode="json")
                    if explanation else None
                ),
                "machines": [],
                "missing_information": [
                    "Machine technical capability verification",
                    "Available production capacity",
                    "Production and delivery feasibility",
                ],
            }

        candidates[factory_id]["machines"].append({
            "machine_id": machine["_id"],
            "machine_name": machine["name"],
            "category": machine["category"],
            "manufacturing_process": machine.get("manufacturing_process"),
            "potential_category_overlap": required["category"],
            "purpose": required["purpose"],
            "required_process": required["required_process"],
        })

    results = list(candidates.values())

    return {
        "success": True,
        "request_id": item["_id"],
        "count": len(results),
        "candidates": results,
        "message": (
            "These are preliminary category matches, not confirmed "
            "manufacturing feasibility results."
        ),
    }
