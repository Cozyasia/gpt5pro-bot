from fastapi import APIRouter, HTTPException, Query, Request

from app.services.model_catalog import categories, get_model_definition, list_public_models


router = APIRouter(prefix="/api/v1/catalog", tags=["catalog"])


@router.get("/models")
def list_models(
    request: Request,
    category: str | None = Query(default=None, max_length=40),
    q: str | None = Query(default=None, max_length=120),
):
    return {
        "categories": categories(),
        "items": list_public_models(request.app.state.providers, category=category, query=q),
    }


@router.get("/models/{model_id}")
def get_model(model_id: str, request: Request):
    definition = get_model_definition(model_id)
    if definition is None:
        raise HTTPException(status_code=404, detail="Model not found")
    return definition.public(request.app.state.providers)
