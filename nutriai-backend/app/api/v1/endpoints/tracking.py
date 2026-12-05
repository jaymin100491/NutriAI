from datetime import date, datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from typing import List, Literal, Optional

from app.schemas.tracking import TrackingCreate, TrackingResponse, ProgressResponse
from app.core.security import get_current_user
from app.db.database import get_db
from app.db import repository as repo
from app.db.store import get_user_preferences, set_user_preferences

router = APIRouter()


class MealAdherenceRequest(BaseModel):
    day: int = Field(..., ge=1, le=7)
    meal_type: str
    status: Literal["done", "skipped"]
    recipe_name: Optional[str] = None
    date: Optional[str] = None  # YYYY-MM-DD; defaults to today


def _normalize_entry(user_id: int, data: dict, entry_id: Optional[int] = None) -> dict:
    mood = data.get("mood")
    if isinstance(mood, str):
        mood_map = {"poor": 2, "fair": 4, "good": 6, "great": 8, "excellent": 10}
        mood = mood_map.get(mood.lower(), 5)
    glucose = data.get("blood_glucose")
    if glucose is None:
        glucose = data.get("glucose_mg_dl")
    return {
        "id": entry_id or data.get("id") or 0,
        "user_id": user_id,
        "date": data["date"],
        "weight_lbs": data.get("weight_lbs"),
        "systolic_bp": data.get("systolic_bp"),
        "diastolic_bp": data.get("diastolic_bp"),
        "blood_glucose": glucose,
        "water_intake_oz": data.get("water_intake_oz"),
        "sleep_hours": data.get("sleep_hours"),
        "exercise_minutes": data.get("exercise_minutes"),
        "mood": mood,
        "notes": data.get("notes"),
        "adherence_percent": data.get("adherence_percent"),
        "source": data.get("source", "manual"),
        "milestone": data.get("milestone"),
    }


@router.get("/meal-adherence")
async def get_meal_adherence(
    date: Optional[str] = None,
    current_user: dict = Depends(get_current_user),
):
    """Return meal done/skipped logs (optionally for one day)."""
    prefs = get_user_preferences(int(current_user["id"]))
    logs = list(prefs.get("meal_adherence_logs") or [])
    if date:
        day = date[:10]
        logs = [e for e in logs if e.get("date") == day]
    return {"logs": logs, "date": date[:10] if date else None}


@router.post("/meal-adherence")
async def log_meal_adherence(
    request: MealAdherenceRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Log a planned meal as done or skipped.
    Updates today's adherence % and feeds nutrition learning for next week's targets.
    """
    user_id = int(current_user["id"])
    meal_type = (request.meal_type or "").lower().strip()
    if meal_type not in ("breakfast", "lunch", "dinner", "snack"):
        raise HTTPException(status_code=400, detail="meal_type must be breakfast|lunch|dinner|snack")

    log_date = (request.date or date.today().isoformat())[:10]
    prefs = get_user_preferences(user_id)
    logs = list(prefs.get("meal_adherence_logs") or [])
    # Dedupe same day+meal
    logs = [
        e
        for e in logs
        if not (
            e.get("date") == log_date
            and str(e.get("meal_type") or "").lower() == meal_type
        )
    ]
    entry = {
        "date": log_date,
        "day": request.day,
        "meal_type": meal_type,
        "status": request.status,
        "recipe_name": request.recipe_name,
        "logged_at": datetime.now(timezone.utc).isoformat(),
    }
    logs.append(entry)
    prefs["meal_adherence_logs"] = logs[-200:]
    set_user_preferences(user_id, prefs)

    # Soft dietitian signal: skipped meals should not keep coming back similar
    if request.status == "skipped" and request.recipe_name:
        try:
            from app.services.dietitian_memory import record_rejected_meal

            record_rejected_meal(
                user_id,
                name=str(request.recipe_name),
                meal_type=meal_type,
                reason="skipped",
                source="adherence_skip",
            )
        except Exception:
            pass

    # Living playbook: done strengthens rules; skip demotes + may auto-synthesize avoid tips
    if request.recipe_name:
        try:
            from app.db.store import get_user_plan
            from app.services.dietitian_playbook import record_playbook_outcome

            plan = get_user_plan(user_id) or {}
            record_playbook_outcome(
                dietary=str(prefs.get("dietary_preference") or "omnivore"),
                cuisine_prefs=prefs.get("cuisine_preferences") or plan.get("cuisine_rotation"),
                primary_goal=plan.get("primary_goal"),
                outcome="done" if request.status == "done" else "skip",
                meal_name=str(request.recipe_name),
                reason=request.status,
                directive_ids=(plan.get("dietitian_memory") or {}).get("playbook_applied"),
            )
        except Exception:
            pass

    day_logs = [e for e in prefs["meal_adherence_logs"] if e.get("date") == log_date]
    done_n = sum(1 for e in day_logs if e.get("status") == "done")
    skipped_n = sum(1 for e in day_logs if e.get("status") == "skipped")
    total = done_n + skipped_n
    # 4 meals/day baseline; partial days scale from logged meals
    adherence = round(100.0 * done_n / max(total, 1), 1)
    if total < 4 and request.status == "done":
        # Optimistic partial: credit remaining unlogged as neutral mid
        adherence = round(100.0 * (done_n + 0.5 * (4 - total)) / 4.0, 1)
    elif total < 4 and request.status == "skipped":
        adherence = round(100.0 * (done_n + 0.5 * (4 - total)) / 4.0, 1)

    existing = repo.get_tracking_entries(db, user_id, days=3)
    today_row = next((e for e in reversed(existing) if e.get("date") == log_date), None) or {}
    saved = repo.upsert_tracking_entry(
        db,
        user_id,
        {
            **today_row,
            "date": log_date,
            "adherence_percent": adherence,
            "notes": (
                f"Meals: {done_n} done, {skipped_n} skipped"
                + (f" · last: {request.status} {meal_type}" if meal_type else "")
            ),
            "source": "meal_adherence",
        },
    )

    # Feed continuous learning so next week adapts
    try:
        from app.services.nutrition_learning import learn_from_user_tracking
        from app.services.goal_service import get_goals_for_user

        tracking = repo.get_tracking_entries(db, user_id, days=14)
        goals = get_goals_for_user(user_id, current_user) or []
        primary = "general"
        if goals:
            primary = str(goals[0].get("goal_type") or goals[0].get("label") or "general")
        learn_from_user_tracking(db, user_id, tracking, primary)
    except Exception:
        # Learning is best-effort; adherence log still succeeds
        pass

    return {
        "ok": True,
        "date": log_date,
        "meal_type": meal_type,
        "status": request.status,
        "day_done": done_n,
        "day_skipped": skipped_n,
        "adherence_percent": adherence,
        "tracking": saved,
        "message": (
            f"Logged {meal_type} as {request.status}. "
            f"Today’s adherence ≈ {adherence:.0f}% — next week’s plan will adapt."
        ),
    }


@router.post("/daily", response_model=TrackingResponse, status_code=status.HTTP_201_CREATED)
async def add_daily_tracking(
    tracking_data: TrackingCreate,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    raw = tracking_data.model_dump() if hasattr(tracking_data, "model_dump") else tracking_data.dict()
    # Accept Flutter field names
    if raw.get("blood_glucose") is None and raw.get("glucose_mg_dl") is not None:
        raw["blood_glucose"] = raw["glucose_mg_dl"]
    entry = _normalize_entry(int(current_user["id"]), raw)
    entry["adherence_percent"] = entry.get("adherence_percent") or 85.0
    entry["source"] = "manual"
    saved = repo.upsert_tracking_entry(db, int(current_user["id"]), entry)
    return saved


@router.get("/daily", response_model=List[TrackingResponse])
async def get_daily_tracking(
    days: int = 1500,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    entries = repo.get_tracking_entries(db, int(current_user["id"]), days=days)
    return [_normalize_entry(int(current_user["id"]), e, e.get("id")) for e in entries]


@router.get("/progress", response_model=ProgressResponse)
async def get_progress(
    days: int = 1500,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    user_id = int(current_user["id"])
    entries = repo.get_tracking_entries(db, user_id, days=days)
    if not entries:
        raise HTTPException(status_code=404, detail="No biometric history yet")

    weights = [e["weight_lbs"] for e in entries if e.get("weight_lbs") is not None]
    glucoses = [e["blood_glucose"] for e in entries if e.get("blood_glucose") is not None]
    moods = [e["mood"] for e in entries if isinstance(e.get("mood"), (int, float))]
    systolic = [e["systolic_bp"] for e in entries if e.get("systolic_bp") is not None]

    weight_change = round(weights[-1] - weights[0], 1) if len(weights) >= 2 else 0.0
    bp_change = round(systolic[-1] - systolic[0], 1) if len(systolic) >= 2 else 0.0
    glucose_change = round(glucoses[-1] - glucoses[0], 1) if len(glucoses) >= 2 else 0.0

    # Lab marker improvements from stored labs (LDL / A1c)
    labs = repo.get_lab_results(db, user_id)
    ldl_series = []
    a1c_series = []
    for lab in sorted(labs, key=lambda r: r.get("test_date") or ""):
        for t in lab.get("results", {}).get("tests", []):
            name = (t.get("name") or "").lower()
            val = t.get("value")
            if not isinstance(val, (int, float)):
                continue
            if name.startswith("ldl") and "vldl" not in name:
                ldl_series.append({"date": lab["test_date"], "value": val})
            if "hemoglobin a1c" in name or name.strip() in ("a1c", "hba1c"):
                a1c_series.append({"date": lab["test_date"], "value": val})
            elif "a1c" in name and "please" not in name:
                a1c_series.append({"date": lab["test_date"], "value": val})

    highlights = []
    if len(weights) >= 2:
        highlights.append(f"Weight {weights[0]:.0f} → {weights[-1]:.0f} lbs ({weight_change:+.1f})")
    if len(systolic) >= 2:
        highlights.append(f"Systolic BP {systolic[0]} → {systolic[-1]} ({bp_change:+.0f})")
    if len(glucoses) >= 2:
        highlights.append(f"Glucose {glucoses[0]} → {glucoses[-1]} mg/dL ({glucose_change:+.0f})")
    if len(ldl_series) >= 2:
        highlights.append(f"LDL {ldl_series[0]['value']} → {ldl_series[-1]['value']} mg/dL")
    if len(a1c_series) >= 2:
        highlights.append(f"A1c {a1c_series[0]['value']}% → {a1c_series[-1]['value']}%")

    tracking_data = [
        {
            "id": e.get("id", 0),
            "user_id": user_id,
            "date": e["date"],
            "weight_lbs": e.get("weight_lbs"),
            "systolic_bp": e.get("systolic_bp"),
            "diastolic_bp": e.get("diastolic_bp"),
            "blood_glucose": e.get("blood_glucose"),
            "mood": e.get("mood") if isinstance(e.get("mood"), int) else None,
            "notes": e.get("notes"),
            "milestone": e.get("milestone"),
            "source": e.get("source"),
        }
        for e in entries
    ]

    return {
        "tracking_data": tracking_data,
        "weight_change": weight_change,
        "avg_adherence": 0,
        "days_tracked": len(entries),
        "avg_blood_glucose": round(sum(glucoses) / len(glucoses), 1) if glucoses else None,
        "avg_mood": round(sum(moods) / len(moods), 1) if moods else None,
        "bp_change": bp_change,
        "glucose_change": glucose_change,
        "highlights": highlights,
        "lab_markers": {"ldl": ldl_series, "a1c": a1c_series},
        "story": (
            "Biometrics improved alongside your NutriAI meal plans between lab draws. "
            "Each milestone marks a plan period or wellness checkup."
            if highlights
            else "Log metrics regularly to see trends."
        ),
    }
