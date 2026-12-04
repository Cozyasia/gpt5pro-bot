import os

from fastapi import APIRouter, HTTPException, Query, Request

from app.services.scenario_catalog import get_scenario, list_public_scenarios, scenario_categories


router = APIRouter(prefix="/api/v1/catalog", tags=["scenarios"])


@router.get("/scenarios")
def list_scenarios(
    category: str | None = Query(default=None, max_length=40),
    q: str | None = Query(default=None, max_length=120),
):
    return {
        "categories": scenario_categories(),
        "items": list_public_scenarios(
            category=category,
            query=q,
            bot_username=os.getenv("BOT_USERNAME", "neyronixbot"),
        ),
    }


@router.get("/scenarios/{scenario_id}")
def get_scenario_by_id(scenario_id: str, request: Request):
    scenario = get_scenario(scenario_id)
    if scenario is None:
        raise HTTPException(status_code=404, detail="Telegram scenario not found")
    return scenario.public(os.getenv("BOT_USERNAME", "neyronixbot"))
