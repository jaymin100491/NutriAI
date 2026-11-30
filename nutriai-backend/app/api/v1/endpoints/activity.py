"""Activity / exercise goals + logging for engagement graphs."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.core.security import get_current_user
from app.db.store import get_user_preferences, set_user_preferences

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


def _catalog() -> List[Dict[str, Any]]:
    return [dict(a) for a in _DEFAULT_ACTIVITIES]


def _week_start(ref: Optional[date] = None) -> date:
    d = ref or date.today()
    return d - timedelta(days=d.weekday())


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
    return {"ok": True, "entry": entry, "progress": await _progress_payload(user_id)}


@router.get("/progress")
async def activity_progress(
    days: int = 28,
    current_user: dict = Depends(get_current_user),
):
    return await _progress_payload(int(current_user["id"]), days=days)


async def _progress_payload(user_id: int, days: int = 28) -> Dict[str, Any]:
    prefs = get_user_preferences(user_id)
    selected = list(prefs.get("activity_selected_ids") or ["walk", "strength"])
    overrides = dict(prefs.get("activity_target_overrides") or {})
    catalog = {a["id"]: a for a in _catalog()}
    logs = list(prefs.get("activity_logs") or [])
    cutoff = (date.today() - timedelta(days=max(1, days) - 1)).isoformat()
    logs = [e for e in logs if str(e.get("date") or "") >= cutoff]

    week_start = _week_start()
    week_end = week_start + timedelta(days=6)
    series: Dict[str, List[Dict[str, Any]]] = {}
    this_week_totals: Dict[str, float] = {sid: 0.0 for sid in selected}

    for e in logs:
        aid = str(e.get("activity_id") or "")
        if aid not in selected:
            continue
        d = str(e.get("date") or "")[:10]
        val = float(e.get("value") or 0)
        series.setdefault(aid, []).append({"date": d, "value": val})
        try:
            ed = date.fromisoformat(d)
        except ValueError:
            continue
        if week_start <= ed <= week_end:
            this_week_totals[aid] = this_week_totals.get(aid, 0) + val

    cards = []
    for sid in selected:
        base = catalog.get(sid) or {"id": sid, "label": sid, "unit": "units", "weekly_target": 1}
        target = int(overrides.get(sid) or base.get("weekly_target") or 1)
        done = round(this_week_totals.get(sid, 0), 1)
        pct = min(100, round(100.0 * done / max(target, 1), 1))
        cards.append(
            {
                "id": sid,
                "label": base.get("label"),
                "unit": base.get("unit"),
                "weekly_target": target,
                "this_week": done,
                "percent": pct,
                "why": base.get("why"),
                "icon": base.get("icon"),
                "on_track": done >= target * 0.7,
            }
        )

    # Daily stacked totals for chart (sum of selected activity minutes/sessions)
    by_day: Dict[str, float] = {}
    for e in logs:
        if str(e.get("activity_id") or "") not in selected:
            continue
        d = str(e.get("date") or "")[:10]
        by_day[d] = by_day.get(d, 0) + float(e.get("value") or 0)
    chart = [{"date": k, "value": round(v, 1)} for k, v in sorted(by_day.items())]

    story = (
        "This week vs your targets — what you logged is what the graph shows. "
        "Hit the plan and activity together for stronger engagement with your goals."
        if cards
        else "Pick 1–3 activities and log a few sessions to unlock your progress graph."
    )

    return {
        "cards": cards,
        "series": series,
        "chart": chart,
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "story": story,
        "selected_ids": selected,
    }
