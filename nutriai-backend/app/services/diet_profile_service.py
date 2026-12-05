"""
Diet profile completeness — gate first plan generation until coaching essentials exist.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.db.store import get_user_preferences, set_user_preferences
from app.services.goal_service import get_goals_for_user

_KNOWN_DIETS = {"omnivore", "pescatarian", "vegetarian", "vegan"}


def normalize_dietary_preference(raw: Optional[str]) -> str:
    v = (raw or "omnivore").strip().lower()
    if not v:
        return "omnivore"
    # Allow custom diets (keto, jain, halal, etc.)
    return v.replace(" ", "_")[:40]


def profile_checklist(user: Dict[str, Any], prefs: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Required for a strong first plan:
    - intent/goal
    - sex + DOB + activity (demographics)
    - dietary preference (preset or custom Other)
    - at least one cuisine (preset or custom)
    Labs are optional enrichment (not required).
    """
    user_id = int(user["id"])
    prefs = prefs if prefs is not None else get_user_preferences(user_id)
    goals = get_goals_for_user(user_id, user) or []

    dietary = normalize_dietary_preference(
        prefs.get("dietary_preference") or user.get("dietary_preference")
    )
    cuisines = [str(c).strip() for c in (prefs.get("cuisine_preferences") or []) if str(c).strip()]
    sex = (prefs.get("sex") or user.get("sex") or "").strip().lower()
    dob = (prefs.get("date_of_birth") or user.get("date_of_birth") or "").strip()
    activity = (prefs.get("activity_level") or "").strip().lower()
    demographics_flag = bool(prefs.get("demographics_complete"))
    diet_setup_flag = bool(prefs.get("diet_profile_complete"))

    items = [
        {
            "id": "goals",
            "label": "Health goal / intent",
            "done": bool(goals),
            "required": True,
            "hint": "What you want to change",
        },
        {
            "id": "demographics",
            "label": "About you (sex, age, activity)",
            "done": bool(sex in ("male", "female") and len(dob) >= 10 and activity) or demographics_flag,
            "required": True,
            "hint": "Powers calorie targets",
        },
        {
            "id": "dietary",
            "label": "Diet pattern",
            "done": bool(dietary),
            "required": True,
            "hint": "Omnivore, vegan, or your own (e.g. Jain, Halal)",
        },
        {
            "id": "cuisine",
            "label": "Cuisine preferences",
            "done": len(cuisines) >= 1,
            "required": True,
            "hint": "At least one — presets or type your own",
        },
        {
            "id": "labs",
            "label": "Lab results (optional)",
            "done": False,  # filled by caller if needed
            "required": False,
            "hint": "Makes plans more precise — not required to start",
        },
    ]

    # Mark labs done if any stored
    try:
        from app.db.database import SessionLocal
        from app.db import repository as repo

        db = SessionLocal()
        try:
            labs = repo.get_lab_results(db, user_id)
            for it in items:
                if it["id"] == "labs":
                    it["done"] = bool(labs)
        finally:
            db.close()
    except Exception:
        pass

    required = [i for i in items if i["required"]]
    done_required = [i for i in required if i["done"]]
    complete = all(i["done"] for i in required)

    missing = [i["label"] for i in required if not i["done"]]
    pct = int(round(100.0 * len(done_required) / max(1, len(required))))

    return {
        "complete": complete,
        "percent": pct,
        "missing": missing,
        "items": items,
        "dietary_preference": dietary,
        "cuisine_preferences": cuisines,
        "custom_dietary": dietary not in _KNOWN_DIETS,
        "can_generate_plan": complete,
        "message": (
            "Profile ready — you can generate your first week."
            if complete
            else f"Finish your coaching profile to unlock meal plans ({len(done_required)}/{len(required)})."
        ),
    }


def mark_diet_profile_complete(user_id: int, prefs: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    prefs = prefs if prefs is not None else get_user_preferences(user_id)
    prefs["diet_profile_complete"] = True
    prefs["diet_profile_completed_at"] = datetime.now(timezone.utc).isoformat()
    set_user_preferences(user_id, prefs)
    return prefs


def assert_can_generate_plan(user: Dict[str, Any]) -> Dict[str, Any]:
    """Return checklist; raise ValueError if incomplete."""
    status = profile_checklist(user)
    if not status["can_generate_plan"]:
        raise ValueError(status["message"])
    return status
