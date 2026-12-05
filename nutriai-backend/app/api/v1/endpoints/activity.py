"""Activity + NutriAI Trainer (professional progressive coaching)."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.security import get_current_user
from app.db.database import get_db
from app.db.store import get_user_preferences, set_user_preferences
from app.services.lab_result_service import get_lab_results_for_user
from app.services.trainer_engine import (
    acknowledge_trainer_next_step,
    check_in_today,
    get_or_create_today_session,
    save_trainer_setup,
    trainer_progress,
)

router = APIRouter()

_DEFAULT_ACTIVITIES = [
    {
        "id": "walk",
        "label": "Walking",
        "unit": "minutes",
        "weekly_target": 150,
        "icon": "directions_walk",
        "why": "Supports heart health, weight goals, and glucose control",
    },
    {
        "id": "strength",
        "label": "Strength training",
        "unit": "sessions",
        "weekly_target": 3,
        "icon": "fitness_center",
        "why": "Preserves muscle and metabolic rate on a calorie plan",
    },
    {
        "id": "zone2",
        "label": "Zone 2 cardio",
        "unit": "minutes",
        "weekly_target": 120,
        "icon": "favorite",
        "why": "Steady cardio that pairs well with lipid and A1c goals",
    },
    {
        "id": "mobility",
        "label": "Mobility / stretch",
        "unit": "minutes",
        "weekly_target": 70,
        "icon": "self_improvement",
        "why": "Recovery so you can stick with the weekly plan",
    },
]


class ActivityTargetsUpdate(BaseModel):
    selected_ids: List[str] = Field(default_factory=list)
    custom_targets: Optional[Dict[str, int]] = None


class ActivityLogRequest(BaseModel):
    activity_id: str
    value: float = Field(..., gt=0)
    date: Optional[str] = None
    notes: Optional[str] = None


class TrainerSetupRequest(BaseModel):
    equipment: str = "none"  # none | dumbbells | gym
    minutes_available: int = 20
    experience: str = "beginner"  # beginner | intermediate | advanced
    limitations: List[str] = Field(default_factory=list)


class TrainerCheckInRequest(BaseModel):
    status: str  # done | partial | skipped
    notes: Optional[str] = None


def _catalog() -> List[Dict[str, Any]]:
    return [dict(a) for a in _DEFAULT_ACTIVITIES]


def _week_start(ref: Optional[date] = None) -> date:
    d = ref or date.today()
    return d - timedelta(days=d.weekday())


def _labs(db: Session, user_id: int) -> List[Dict[str, Any]]:
    try:
        return get_lab_results_for_user(db, user_id) or []
    except Exception:
        return []


# ----- Trainer (primary) -----


@router.get("/trainer/today")
async def trainer_today(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    labs = _labs(db, int(current_user["id"]))
    return get_or_create_today_session(current_user, lab_results=labs)


@router.put("/trainer/setup")
async def trainer_setup(
    request: TrainerSetupRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    save_trainer_setup(
        int(current_user["id"]),
        request.model_dump() if hasattr(request, "model_dump") else request.dict(),
    )
    labs = _labs(db, int(current_user["id"]))
    return get_or_create_today_session(current_user, lab_results=labs, force_new=True)


@router.post("/trainer/check-in")
async def trainer_check_in(
    request: TrainerCheckInRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    labs = _labs(db, int(current_user["id"]))
    try:
        return check_in_today(
            current_user,
            status=request.status,
            notes=request.notes,
            lab_results=labs,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/trainer/progress")
async def trainer_progress_endpoint(
    days: int = 28,
    current_user: dict = Depends(get_current_user),
):
    return trainer_progress(current_user, days=days)


@router.post("/trainer/next-step/ack")
async def trainer_next_step_ack(current_user: dict = Depends(get_current_user)):
    acknowledge_trainer_next_step(int(current_user["id"]))
    return {"ok": True}


@router.get("/trainer/options")
async def trainer_options(current_user: dict = Depends(get_current_user)):
    return {
        "equipment": [
            {"id": "none", "label": "Bodyweight only", "hint": "Home / travel"},
            {"id": "dumbbells", "label": "Dumbbells / bands", "hint": "Home gym light"},
            {"id": "gym", "label": "Full gym", "hint": "Machines + free weights"},
        ],
        "minutes": [10, 15, 20, 30, 45],
        "experience": [
            {"id": "beginner", "label": "Beginner", "hint": "New or returning"},
            {"id": "intermediate", "label": "Intermediate", "hint": "Consistent 3–6 months"},
            {"id": "advanced", "label": "Advanced", "hint": "Years of training"},
        ],
        "limitations": [
            {"id": "none", "label": "No limitations"},
            {"id": "knees", "label": "Knees"},
            {"id": "back", "label": "Low back"},
            {"id": "shoulders", "label": "Shoulders"},
            {"id": "wrists", "label": "Wrists"},
            {"id": "balance", "label": "Balance"},
        ],
        "note": (
            "Nutrition goals from Profile drive training intent. "
            "This setup only asks what a trainer must know: equipment, time, experience, limits."
        ),
    }


# ----- Legacy simple activity logging (kept for charts / compat) -----


@router.get("/catalog")
async def activity_catalog(current_user: dict = Depends(get_current_user)):
    return {"activities": _catalog()}


@router.get("/targets")
async def get_activity_targets(current_user: dict = Depends(get_current_user)):
    prefs = get_user_preferences(int(current_user["id"]))
    selected = list(prefs.get("activity_selected_ids") or ["walk", "strength"])
    overrides = dict(prefs.get("activity_target_overrides") or {})
    catalog = _catalog()
    by_id = {a["id"]: a for a in catalog}
    targets = []
    for sid in selected:
        base = by_id.get(sid)
        if not base:
            continue
        item = dict(base)
        if sid in overrides:
            item["weekly_target"] = int(overrides[sid])
        targets.append(item)
    return {
        "selected_ids": selected,
        "targets": targets,
        "catalog": catalog,
    }


@router.put("/targets")
async def update_activity_targets(
    request: ActivityTargetsUpdate,
    current_user: dict = Depends(get_current_user),
):
    user_id = int(current_user["id"])
    prefs = get_user_preferences(user_id)
    valid = {a["id"] for a in _DEFAULT_ACTIVITIES}
    selected = [s for s in request.selected_ids if s in valid][:4]
    if not selected:
        selected = ["walk"]
    prefs["activity_selected_ids"] = selected
    if request.custom_targets:
        clean = {
            k: int(v)
            for k, v in request.custom_targets.items()
            if k in valid and int(v) > 0
        }
        prefs["activity_target_overrides"] = {
            **dict(prefs.get("activity_target_overrides") or {}),
            **clean,
        }
    set_user_preferences(user_id, prefs)
    return await get_activity_targets(current_user)


@router.post("/log")
async def log_activity(
    request: ActivityLogRequest,
    current_user: dict = Depends(get_current_user),
):
    user_id = int(current_user["id"])
    prefs = get_user_preferences(user_id)
    valid = {a["id"] for a in _DEFAULT_ACTIVITIES}
    if request.activity_id not in valid:
        return {"ok": False, "error": "Unknown activity"}
    log_date = (request.date or date.today().isoformat())[:10]
    logs = list(prefs.get("activity_logs") or [])
    entry = {
        "date": log_date,
        "activity_id": request.activity_id,
        "value": float(request.value),
        "notes": request.notes,
        "logged_at": datetime.now(timezone.utc).isoformat(),
    }
    logs.append(entry)
    prefs["activity_logs"] = logs[-400:]
    set_user_preferences(user_id, prefs)
    return {"ok": True, "entry": entry}


@router.get("/progress")
async def activity_progress(
    days: int = 28,
    current_user: dict = Depends(get_current_user),
):
    # Prefer trainer progress as the engagement story
    return trainer_progress(current_user, days=days)
