from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
from typing import List, Optional

from app.schemas.diet_plan import DietPlanRequest, DietPlanResponse
from app.core.security import get_current_user
from app.db.database import get_db
from app.db.models import DietPlanRecord
from app.db.store import get_user_preferences, set_user_preferences, get_user_plan
from app.services.diet_plan_engine import (
    generate_diet_plan,
    get_or_create_plan,
    apply_plan_modifications,
    suggest_replacement_meal,
)
from datetime import datetime, timezone

from app.services.weekly_plan_service import (
    ensure_current_week_plan,
    friday_release_next_week,
    schedule_status,
    generate_weekly_plan,
    regenerate_remaining_days,
)
from app.services.plan_regen_service import start_progressive_regen, get_regen_job
from app.services.lab_result_service import get_lab_results_for_user

router = APIRouter()


class MealDislikeRequest(BaseModel):
    day: int
    meal_type: str
    reason: Optional[str] = None
    add_to_dislikes: bool = True


class IngredientSwapRequest(BaseModel):
    swap_from: str
    swap_to: str
    apply_to_all_days: bool = True


class PreferencesUpdate(BaseModel):
    dietary_preference: Optional[str] = None
    dislikes: Optional[List[str]] = None
    cuisine_preferences: Optional[List[str]] = None
    allergies: Optional[List[str]] = None
    sex: Optional[str] = None
    date_of_birth: Optional[str] = None
    activity_level: Optional[str] = None
    demographics_complete: Optional[bool] = None
    diet_profile_complete: Optional[bool] = None
    regenerate_plan: bool = True


@router.get("/preferences")
async def get_preferences(current_user: dict = Depends(get_current_user)):
    from app.services.diet_profile_service import profile_checklist
    from app.services.meal_learning_service import learned_catalog_stats

    prefs = get_user_preferences(int(current_user["id"]))
    status = profile_checklist(current_user, prefs)
    return {
        "dietary_preference": prefs.get("dietary_preference", current_user.get("dietary_preference", "omnivore")),
        "dislikes": prefs.get("dislikes", []),
        "cuisine_preferences": prefs.get("cuisine_preferences", []),
        "allergies": prefs.get("allergies", current_user.get("allergies", [])),
        "favorites": prefs.get("favorites", []),
        "substitutions": prefs.get("substitutions", {}),
        "preference_history": prefs.get("preference_history", []),
        "sex": prefs.get("sex"),
        "date_of_birth": prefs.get("date_of_birth"),
        "activity_level": prefs.get("activity_level") or "moderate",
        "demographics_complete": bool(prefs.get("demographics_complete")),
        "diet_profile_complete": bool(prefs.get("diet_profile_complete")) or status.get("complete"),
        "profile_status": status,
        "learned_catalog": learned_catalog_stats(),
    }


@router.get("/profile-status")
async def get_profile_status(current_user: dict = Depends(get_current_user)):
    from app.services.diet_profile_service import profile_checklist

    return profile_checklist(current_user)


@router.get("/playbook")
async def get_dietitian_playbook(current_user: dict = Depends(get_current_user)):
    """Living dietitian script for this user's diet|cuisine|goal segment."""
    from app.services.dietitian_playbook import (
        SAFE_BASELINE_RULES,
        assemble_system_prompt,
        get_playbook,
        playbook_segment,
        playbook_stats,
        top_directives,
    )

    prefs = get_user_preferences(int(current_user["id"]))
    dietary = prefs.get("dietary_preference") or current_user.get("dietary_preference") or "omnivore"
    cuisines = prefs.get("cuisine_preferences") or []
    plan = get_user_plan(int(current_user["id"])) or {}
    goal = plan.get("primary_goal") or "general"
    segment = playbook_segment(dietary=dietary, cuisine_prefs=cuisines, primary_goal=goal)
    payload = get_playbook(segment)
    _, meta = assemble_system_prompt(
        dietary=dietary,
        cuisine_prefs=cuisines,
        primary_goal=str(goal),
    )
    return {
        "segment": segment,
        "safe_baseline": SAFE_BASELINE_RULES,
        "living_directives": top_directives(payload, n=12),
        "outcome_counts": payload.get("outcome_counts"),
        "auto_rules_created": payload.get("auto_rules_created"),
        "version": payload.get("version"),
        "meta": meta,
        "fleet": playbook_stats(),
    }


@router.get("/current", response_model=DietPlanResponse)
async def get_current_diet_plan(current_user: dict = Depends(get_current_user)):
    """Current Mon–Sun week plan (creates one if missing)."""
    return ensure_current_week_plan(current_user)


@router.get("/schedule")
async def get_plan_schedule(current_user: dict = Depends(get_current_user)):
    """Weekly cadence: Mon–Sun plans; next week released on Friday."""
    return schedule_status(int(current_user["id"]), current_user)


@router.post("/weekly/generate", response_model=DietPlanResponse)
async def generate_this_week_plan(current_user: dict = Depends(get_current_user)):
    """Force-generate / refresh this week's Mon–Sun plan."""
    try:
        return generate_weekly_plan(current_user, for_next_week=False)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.post("/weekly/next", response_model=DietPlanResponse)
async def generate_next_week_plan(current_user: dict = Depends(get_current_user)):
    """
    Generate next Mon–Sun week (normally done on Friday from biometrics + goals).
    Allowed any day for admin/demo; UI should highlight Fridays.
    """
    try:
        return friday_release_next_week(current_user)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc


@router.get("/history")
async def get_diet_plan_history(
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """All past + current plans for improvement review."""
    rows = (
        db.query(DietPlanRecord)
        .filter(DietPlanRecord.user_id == int(current_user["id"]))
        .order_by(DietPlanRecord.created_at.desc())
        .all()
    )
    return {
        "plans": [
            {
                "id": row.id,
                "is_current": row.is_current,
                "created_at": row.created_at.isoformat() if row.created_at else None,
                "week_start": (row.payload or {}).get("week_start"),
                "week_end": (row.payload or {}).get("week_end"),
                "title": (row.payload or {}).get("title"),
                "target_calories": (row.payload or {}).get("target_calories"),
                "primary_goal": (row.payload or {}).get("primary_goal"),
                "biometric_notes": (row.payload or {}).get("biometric_notes"),
                "payload": row.payload,
            }
            for row in rows
        ],
        "total": len(rows),
        "improvement_hint": (
            "Compare week-over-week calories, goals, and biometric notes "
            "alongside Tracking → Progress to see how your plan adapted."
        ),
    }


@router.post("/generate", response_model=DietPlanResponse, status_code=status.HTTP_201_CREATED)
async def generate_diet_plan_endpoint(
    request: DietPlanRequest,
    current_user: dict = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if current_user["subscription_tier"] == "basic" and request.duration_days > 7:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Basic tier limited to 7-day plans.",
        )

    # Persist preference overrides for world-class personalization
    prefs = get_user_preferences(int(current_user["id"]))
    if request.dietary_preference:
        prefs["dietary_preference"] = request.dietary_preference
        current_user = {**current_user, "dietary_preference": request.dietary_preference}
    if request.allergies:
        prefs["allergies"] = request.allergies
        current_user = {**current_user, "allergies": request.allergies}

    lab_summary = None
    if request.lab_result_id:
        labs = get_lab_results_for_user(db, int(current_user["id"]))
        lab = next((r for r in labs if r["id"] == request.lab_result_id), None)
        if lab:
            lab_summary = lab.get("interpretation", {}).get("summary")

    return generate_diet_plan(
        user=current_user,
        duration_days=request.duration_days,
        goals_override=request.goals if request.goals else None,
        lab_summary=lab_summary,
    )


@router.post("/swap-ingredient", response_model=DietPlanResponse)
async def swap_ingredient(
    request: IngredientSwapRequest,
    current_user: dict = Depends(get_current_user),
):
    try:
        return apply_plan_modifications(
            int(current_user["id"]),
            request.swap_from,
            request.swap_to,
            request.apply_to_all_days,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/dislike-meal", response_model=DietPlanResponse)
async def dislike_meal(
    request: MealDislikeRequest,
    current_user: dict = Depends(get_current_user),
):
    """Replace a meal the user doesn't like and learn the preference."""
    try:
        return suggest_replacement_meal(
            user=current_user,
            day=request.day,
            meal_type=request.meal_type,
            reason=request.reason,
            add_to_dislikes=request.add_to_dislikes,
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.put("/preferences")
async def update_preferences(
    request: PreferencesUpdate,
    current_user: dict = Depends(get_current_user),
):
    user_id = int(current_user["id"])
    prefs = get_user_preferences(user_id)
    before = {
        "dietary_preference": prefs.get("dietary_preference", "omnivore"),
        "dislikes": list(prefs.get("dislikes") or []),
        "cuisine_preferences": list(prefs.get("cuisine_preferences") or []),
        "allergies": list(prefs.get("allergies") or []),
    }

    if request.dietary_preference is not None:
        from app.services.diet_profile_service import normalize_dietary_preference

        prefs["dietary_preference"] = normalize_dietary_preference(request.dietary_preference)
    if request.dislikes is not None:
        prefs["dislikes"] = [d.strip().lower() for d in request.dislikes if d.strip()]
    if request.cuisine_preferences is not None:
        from app.services.ai_meal_generator import normalize_cuisine_list

        prefs["cuisine_preferences"] = normalize_cuisine_list(request.cuisine_preferences)
    if request.allergies is not None:
        prefs["allergies"] = request.allergies
    if request.sex is not None:
        sex = request.sex.strip().lower()
        prefs["sex"] = sex if sex in ("male", "female") else prefs.get("sex")
    if request.date_of_birth is not None:
        prefs["date_of_birth"] = request.date_of_birth.strip()[:10]
    if request.activity_level is not None:
        level = request.activity_level.strip().lower()
        prefs["activity_level"] = level if level else "moderate"
    if request.demographics_complete is not None:
        prefs["demographics_complete"] = bool(request.demographics_complete)
    if request.diet_profile_complete is not None:
        prefs["diet_profile_complete"] = bool(request.diet_profile_complete)
        if request.diet_profile_complete:
            from datetime import datetime, timezone as _tz

            prefs["diet_profile_completed_at"] = datetime.now(_tz.utc).isoformat()

    after = {
        "dietary_preference": prefs.get("dietary_preference", "omnivore"),
        "dislikes": list(prefs.get("dislikes") or []),
        "cuisine_preferences": list(prefs.get("cuisine_preferences") or []),
        "allergies": list(prefs.get("allergies") or []),
    }
    changed = before != after
    history = list(prefs.get("preference_history") or [])
    if changed:
        history.append(
            {
                "changed_at": datetime.now(timezone.utc).isoformat(),
                "from": before,
                "to": after,
                "scope": "remaining_days" if request.regenerate_plan else "prefs_only",
            }
        )
        # Keep last 50 preference changes
        prefs["preference_history"] = history[-50:]

    set_user_preferences(user_id, prefs)

    from app.services.diet_profile_service import profile_checklist

    profile_status = profile_checklist(current_user, prefs)

    plan = None
    patch_meta = None
    regen_job = None
    if request.regenerate_plan and changed:
        if not profile_status.get("can_generate_plan"):
            # Don't regenerate while profile is incomplete — save prefs only
            pass
        else:
            user = {
                **current_user,
                "dietary_preference": prefs.get("dietary_preference", "omnivore"),
                "cuisine_preferences": prefs.get("cuisine_preferences", []),
                "allergies": prefs.get("allergies", []),
            }
            # Progressive: first future day ready now; rest fill in background.
            # Never touches past days or meals marked Done.
            result = start_progressive_regen(
                user,
                change_summary=(
                    f"Preferences → {prefs.get('dietary_preference', 'omnivore')}"
                    f" / {', '.join(prefs.get('cuisine_preferences') or []) or 'mixed cuisine'}"
                ),
            )
            plan = result.get("plan")
            regen_job = result.get("job")
            patch_meta = (plan or {}).get("preference_patch")
            if history:
                history[-1]["plan_patch"] = patch_meta
                prefs["preference_history"] = history[-50:]
                set_user_preferences(user_id, prefs)

    return {
        "preferences": {
            "dietary_preference": prefs.get("dietary_preference", "omnivore"),
            "dislikes": prefs.get("dislikes", []),
            "cuisine_preferences": prefs.get("cuisine_preferences", []),
            "allergies": prefs.get("allergies", []),
            "favorites": prefs.get("favorites", []),
            "substitutions": prefs.get("substitutions", {}),
            "sex": prefs.get("sex"),
            "date_of_birth": prefs.get("date_of_birth"),
            "activity_level": prefs.get("activity_level") or "moderate",
            "demographics_complete": bool(prefs.get("demographics_complete")),
            "diet_profile_complete": bool(prefs.get("diet_profile_complete")) or profile_status.get("complete"),
            "preference_history": prefs.get("preference_history", []),
            "profile_status": profile_status,
        },
        "profile_status": profile_status,
        "plan_regenerated": plan is not None,
        "remaining_days_only": bool(patch_meta),
        "preference_patch": patch_meta,
        "regen_job": regen_job,
        "plan": plan,
    }


@router.get("/regen-status")
async def plan_regen_status(current_user: dict = Depends(get_current_user)):
    """Poll progressive preference-regen job + current plan snapshot."""
    user_id = int(current_user["id"])
    job = get_regen_job(user_id)
    plan = get_user_plan(user_id) if job.get("status") in ("running", "done", "error") else None
    # Always attach latest plan while a job exists so UI can refresh day-by-day
    if plan is None and job.get("status") != "idle":
        plan = get_user_plan(user_id)
    return {
        "job": job,
        "plan": plan,
        "pending_dates": job.get("pending_dates") or [],
        "ready_dates": job.get("ready_dates") or [],
        "status": job.get("status") or "idle",
        "message": job.get("message") or "",
    }


@router.get("/{plan_id}", response_model=DietPlanResponse)
async def get_diet_plan_by_id(plan_id: int, current_user: dict = Depends(get_current_user)):
    plan = get_or_create_plan(current_user)
    if plan["id"] != plan_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Diet plan not found.")
    return plan
