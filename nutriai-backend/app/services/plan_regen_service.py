"""
Progressive mid-week plan regeneration.

Rules:
- Never change past days
- Never change meals already marked Done
- First regenerable day fills immediately (catalog + why-for-you)
- Remaining days fill in the background one day at a time
"""
from __future__ import annotations

import logging
import random
import threading
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from app.db.store import get_user_plan, get_user_preferences, patch_user_plan, set_user_preferences
from app.services.diet_plan_engine import MEAL_TYPES, _build_shopping_list, _nutrition_for_goal
from app.services.goal_service import get_goals_for_user
from app.services.ai_meal_generator import normalize_cuisine_list
from app.services.weekly_plan_service import (
    _filter_professional,
    _meal_sort_key,
    _recipe_matches_diet,
    _sort_meals,
    week_bounds,
)

logger = logging.getLogger(__name__)

# In-memory progressive jobs (same pattern as lab plan jobs)
_regen_jobs: Dict[int, Dict[str, Any]] = {}
_job_lock = threading.Lock()

_WHY_MAP = {
    "high-fiber": "High fiber to support cholesterol / satiety goals",
    "cholesterol-lowering": "Chosen to support your cholesterol goal",
    "heart-healthy": "Heart-healthy fats and ingredients for your cardiac markers",
    "low-glycemic": "Lower-glycemic pick for blood-sugar stability",
    "high-protein": "Higher protein to support satiety and muscle goals",
    "plant-based": "Plant-forward meal aligned with your diet preference",
    "anti-inflammatory": "Anti-inflammatory focus for your coaching goals",
    "iron-rich": "Iron-rich ingredients for energy support",
    "lean": "Lean protein to hit your calorie and fat targets",
    "complex-carbs": "Steady energy from complex carbs",
    "balanced": "Balanced plate for your daily calorie target",
}


def _why_for_you(recipe: Dict[str, Any], goal_labels: List[str]) -> str:
    tags = [str(t).lower() for t in (recipe.get("health_tags") or [])]
    for t in tags:
        if t in _WHY_MAP:
            base = _WHY_MAP[t]
            if goal_labels:
                return f"{base} · tied to {goal_labels[0]}"
            return base
    if goal_labels:
        return f"Selected to support your priority: {goal_labels[0]}"
    cuisine = recipe.get("cuisine_type") or "your"
    return f"Fits your {cuisine} preference and daily targets"


def _done_keys(user_id: int) -> Set[Tuple[str, str]]:
    prefs = get_user_preferences(user_id)
    keys: Set[Tuple[str, str]] = set()
    for e in prefs.get("meal_adherence_logs") or []:
        if str(e.get("status") or "").lower() != "done":
            continue
        d = str(e.get("date") or "")[:10]
        mt = str(e.get("meal_type") or "").lower()
        if d and mt:
            keys.add((d, mt))
    return keys


def get_regen_job(user_id: int) -> Dict[str, Any]:
    with _job_lock:
        job = dict(_regen_jobs.get(user_id) or {})
    if not job:
        return {"status": "idle", "message": "No plan update in progress"}
    return job


def _set_job(user_id: int, **kwargs: Any) -> None:
    with _job_lock:
        cur = dict(_regen_jobs.get(user_id) or {})
        cur.update(kwargs)
        _regen_jobs[user_id] = cur


def _build_day_meals(
    *,
    day_date: date,
    monday: date,
    dietary: str,
    dislikes: List[str],
    goal_tags: List[str],
    goal_labels: List[str],
    cuisine_prefs: List[str],
    recent_names: List[str],
    rng: random.Random,
    exclusive: bool = False,
    rejected_names: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    from app.services.dietitian_memory import is_too_similar

    rejected = list(rejected_names or [])
    meals: List[Dict[str, Any]] = []
    for meal_type in MEAL_TYPES:
        pool = _filter_professional(
            meal_type,
            dietary,
            dislikes,
            goal_tags,
            cuisine_prefs,
            exclusive_cuisine=exclusive,
        )
        fresh = []
        for p in pool:
            name = p.get("name") or ""
            if name in recent_names[-10:]:
                continue
            bad, _ = is_too_similar(name, recent=recent_names, rejected=rejected)
            if not bad:
                fresh.append(p)
        pool = fresh or [p for p in pool if p.get("name") not in recent_names[-8:]] or pool
        if not pool:
            continue
        recipe = deepcopy(rng.choice(pool[: max(3, min(10, len(pool)))]))
        why = _why_for_you(recipe, goal_labels)
        recipe["why_for_you"] = why
        recent_names.append(recipe.get("name") or "")
        meals.append(
            {
                "day": (day_date - monday).days + 1,
                "weekday": day_date.strftime("%A"),
                "date": day_date.isoformat(),
                "meal_type": meal_type,
                "recipe_id": recipe["id"],
                "recipe": recipe,
                "cuisine_focus": recipe.get("cuisine_type"),
                "why_for_you": why,
                "preference_updated": True,
                "regen_status": "ready",
            }
        )
    return meals


def _protected_meals(
    existing_meals: List[Dict[str, Any]],
    *,
    today: date,
    done_keys: Set[Tuple[str, str]],
) -> Tuple[List[Dict[str, Any]], List[date]]:
    """
    Keep past days, today, and any Done meals (even on future days).
    Returns (kept_meals, dates_still_needing_full_regen).
    """
    keep: List[Dict[str, Any]] = []
    meal_dates: Set[date] = set()
    for m in existing_meals:
        try:
            md = date.fromisoformat(str(m.get("date") or "")[:10])
        except ValueError:
            continue
        meal_dates.add(md)
        mt = str(m.get("meal_type") or "").lower()
        key = (md.isoformat(), mt)
        if md < today or md == today or key in done_keys:
            item = deepcopy(m)
            item["regen_status"] = "ready"
            item["locked"] = md < today or key in done_keys
            if key in done_keys:
                item["adherence_locked"] = True
            keep.append(item)

    # Future dates that still need regeneration (not fully covered by Done locks)
    monday, sunday = week_bounds(today)
    need: List[date] = []
    d = today + timedelta(days=1)
    while d <= sunday:
        # If every meal type that day is Done, skip regenerating that day
        day_done = all((d.isoformat(), mt) in done_keys for mt in MEAL_TYPES)
        if not day_done:
            need.append(d)
        else:
            # Keep all done meals for that day (already in keep via done_keys)
            pass
        d += timedelta(days=1)
    return _sort_meals(keep), need


def _merge_replace_day(
    plan_meals: List[Dict[str, Any]],
    day_date: date,
    new_day_meals: List[Dict[str, Any]],
    done_keys: Set[Tuple[str, str]],
) -> List[Dict[str, Any]]:
    """Replace non-Done meals on day_date; keep Done slots."""
    kept = []
    for m in plan_meals:
        try:
            md = date.fromisoformat(str(m.get("date") or "")[:10])
        except ValueError:
            kept.append(m)
            continue
        mt = str(m.get("meal_type") or "").lower()
        if md == day_date and (md.isoformat(), mt) not in done_keys:
            continue  # drop to replace
        kept.append(m)

    for m in new_day_meals:
        mt = str(m.get("meal_type") or "").lower()
        if (day_date.isoformat(), mt) in done_keys:
            continue
        kept.append(m)
    return _sort_meals(kept)


def start_progressive_regen(
    user: Dict[str, Any],
    *,
    change_summary: str = "Preferences updated",
) -> Dict[str, Any]:
    """
    Save-safe progressive regen:
    1) Keep past + today + Done meals
    2) Immediately generate the first future day
    3) Background-fill remaining days
    Returns current plan snapshot + job meta (non-blocking for remaining days).
    """
    user_id = int(user["id"])
    today = date.today()
    monday, sunday = week_bounds(today)
    existing = get_user_plan(user_id)
    if not existing or existing.get("week_start") != monday.isoformat():
        from app.services.weekly_plan_service import generate_weekly_plan

        plan = generate_weekly_plan(user, for_next_week=False, allow_ai=False)
        _set_job(
            user_id,
            status="done",
            message="Full week regenerated",
            pending_dates=[],
            ready_dates=[m.get("date") for m in plan.get("meals") or []],
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        return {"plan": plan, "job": get_regen_job(user_id), "immediate": True}

    prefs = get_user_preferences(user_id)
    dietary = prefs.get("dietary_preference") or user.get("dietary_preference") or "omnivore"
    dislikes = prefs.get("dislikes") or []
    cuisine_prefs = normalize_cuisine_list(
        prefs.get("cuisine_preferences")
        or user.get("cuisine_preferences")
        or ["Indian", "Mediterranean", "Mexican", "Thai", "Japanese", "American"]
    )
    goals = get_goals_for_user(user_id, user) or []
    primary = (goals[0] if goals else {}).get("goal_type") or "increase_energy"
    target_calories, macro_targets, goal_tags = _nutrition_for_goal(primary, goals)
    goal_labels = [
        str(g.get("label") or g.get("goal_type") or "")
        for g in goals
        if g.get("label") or g.get("goal_type")
    ] or [primary]
    done_keys = _done_keys(user_id)
    keep, need_dates = _protected_meals(
        list(existing.get("meals") or []),
        today=today,
        done_keys=done_keys,
    )

    if not need_dates:
        plan = deepcopy(existing)
        plan["meals"] = keep
        plan["ai_rationale"] = (
            f"{change_summary} on {today.isoformat()}. "
            "Past days and meals you already marked Done were left unchanged. "
            "No future days needed updating."
        )
        plan["preference_patch"] = {
            "effective_after": today.isoformat(),
            "kept_through": today.isoformat(),
            "regenerated_from": None,
            "pending_dates": [],
            "locked_done_meals": len(done_keys),
        }
        plan = patch_user_plan(user_id, plan)
        _set_job(user_id, status="done", message="Nothing to regenerate", pending_dates=[], ready_dates=[])
        return {"plan": plan, "job": get_regen_job(user_id), "immediate": True}

    from app.services.dietitian_memory import build_dietitian_brief

    brief = build_dietitian_brief(user_id)
    rejected_names = list(brief.get("rejected_meal_names") or [])
    rng = random.Random(
        hash(
            f"{user_id}|prog|{today.isoformat()}|{dietary}|{','.join(cuisine_prefs)}|"
            f"v{brief.get('variety_seed', 0)}"
        )
        & 0xFFFFFFFF
    )
    recent_names = list(brief.get("recent_meal_names") or [])[-16:]
    recent_names += [str((m.get("recipe") or {}).get("name") or "") for m in keep][-8:]

    first_day = need_dates[0]
    first_meals = _build_day_meals(
        day_date=first_day,
        monday=monday,
        dietary=dietary,
        dislikes=dislikes,
        goal_tags=list(goal_tags),
        goal_labels=goal_labels,
        cuisine_prefs=cuisine_prefs,
        recent_names=recent_names,
        rng=rng,
        exclusive=len(cuisine_prefs) == 1,
        rejected_names=rejected_names,
    )

    # Placeholder pending markers for later days (so UI can show updating state)
    pending_placeholders: List[Dict[str, Any]] = []
    for d in need_dates[1:]:
        for meal_type in MEAL_TYPES:
            if (d.isoformat(), meal_type) in done_keys:
                continue
            pending_placeholders.append(
                {
                    "day": (d - monday).days + 1,
                    "weekday": d.strftime("%A"),
                    "date": d.isoformat(),
                    "meal_type": meal_type,
                    "recipe_id": 0,
                    "recipe": None,
                    "regen_status": "pending",
                    "why_for_you": "Updating this meal for your new preferences…",
                }
            )

    merged = _merge_replace_day(keep, first_day, first_meals, done_keys)
    # Drop old meals on pending dates (except Done), add placeholders
    filtered = []
    pending_set = set(need_dates[1:])
    for m in merged:
        try:
            md = date.fromisoformat(str(m.get("date") or "")[:10])
        except ValueError:
            filtered.append(m)
            continue
        mt = str(m.get("meal_type") or "").lower()
        if md in pending_set and (md.isoformat(), mt) not in done_keys:
            continue
        filtered.append(m)
    merged = _sort_meals(filtered + pending_placeholders)

    plan = deepcopy(existing)
    plan["meals"] = merged
    plan["dietary_preference"] = dietary
    plan["cuisine_rotation"] = cuisine_prefs
    plan["target_calories"] = int(existing.get("target_calories") or target_calories)
    plan["macro_targets"] = existing.get("macro_targets") or macro_targets
    plan["shopping_list"] = _build_shopping_list(
        [m for m in merged if m.get("regen_status") != "pending"]
    )
    plan["preference_patch"] = {
        "effective_after": today.isoformat(),
        "kept_through": today.isoformat(),
        "regenerated_from": first_day.isoformat(),
        "regenerated_to": sunday.isoformat(),
        "ready_dates": [first_day.isoformat()],
        "pending_dates": [d.isoformat() for d in need_dates[1:]],
        "locked_done_meals": len(done_keys),
        "progressive": True,
    }
    plan["ai_rationale"] = (
        f"{change_summary} on {today.isoformat()}. "
        f"Past days and Done meals stayed locked. "
        f"{first_day.strftime('%A')} is ready now; "
        f"{len(need_dates) - 1} more day(s) updating in the background."
    )
    plan["customization_count"] = int(plan.get("customization_count") or 0) + 1
    plan["regen_job"] = {
        "status": "running" if len(need_dates) > 1 else "done",
        "pending_dates": [d.isoformat() for d in need_dates[1:]],
        "ready_dates": [first_day.isoformat()],
    }
    plan = patch_user_plan(user_id, plan)

    _set_job(
        user_id,
        status="running" if len(need_dates) > 1 else "done",
        message=f"{first_day.strftime('%A')} ready — updating remaining days…",
        pending_dates=[d.isoformat() for d in need_dates[1:]],
        ready_dates=[first_day.isoformat()],
        change_summary=change_summary,
        updated_at=datetime.now(timezone.utc).isoformat(),
    )

    if len(need_dates) > 1:
        thread = threading.Thread(
            target=_background_fill_days,
            kwargs={
                "user_id": user_id,
                "user": user,
                "need_dates": need_dates[1:],
                "monday": monday,
                "dietary": dietary,
                "dislikes": dislikes,
                "goal_tags": list(goal_tags),
                "goal_labels": goal_labels,
                "cuisine_prefs": cuisine_prefs,
                "seed_names": list(recent_names),
            },
            daemon=True,
        )
        thread.start()

    return {"plan": plan, "job": get_regen_job(user_id), "immediate": True}


def _background_fill_days(
    *,
    user_id: int,
    user: Dict[str, Any],
    need_dates: List[date],
    monday: date,
    dietary: str,
    dislikes: List[str],
    goal_tags: List[str],
    goal_labels: List[str],
    cuisine_prefs: List[str],
    seed_names: List[str],
) -> None:
    try:
        from app.services.dietitian_memory import build_dietitian_brief

        brief = build_dietitian_brief(user_id)
        rejected_names = list(brief.get("rejected_meal_names") or [])
        rng = random.Random(hash(f"{user_id}|bg|{date.today().isoformat()}") & 0xFFFFFFFF)
        recent_names = list(seed_names)
        ready = list((get_regen_job(user_id).get("ready_dates") or []))
        pending = [d.isoformat() for d in need_dates]

        for d in need_dates:
            done_keys = _done_keys(user_id)
            day_meals = _build_day_meals(
                day_date=d,
                monday=monday,
                dietary=dietary,
                dislikes=dislikes,
                goal_tags=goal_tags,
                goal_labels=goal_labels,
                cuisine_prefs=cuisine_prefs,
                recent_names=recent_names,
                rng=rng,
                exclusive=len(cuisine_prefs) == 1,
                rejected_names=rejected_names,
            )
            plan = get_user_plan(user_id)
            if not plan:
                break
            meals = _merge_replace_day(list(plan.get("meals") or []), d, day_meals, done_keys)
            # Remove pending placeholders for this date
            meals = [
                m
                for m in meals
                if not (
                    str(m.get("date") or "")[:10] == d.isoformat()
                    and m.get("regen_status") == "pending"
                    and (d.isoformat(), str(m.get("meal_type") or "").lower()) not in done_keys
                )
            ]
            # Ensure new day meals present
            have = {
                (str(m.get("date") or "")[:10], str(m.get("meal_type") or "").lower())
                for m in meals
            }
            for m in day_meals:
                key = (d.isoformat(), str(m.get("meal_type") or "").lower())
                if key in done_keys:
                    continue
                if key not in have:
                    meals.append(m)
            meals = _sort_meals(meals)
            plan["meals"] = meals
            plan["shopping_list"] = _build_shopping_list(
                [m for m in meals if m.get("regen_status") != "pending"]
            )
            ready.append(d.isoformat())
            pending = [p for p in pending if p != d.isoformat()]
            plan["regen_job"] = {
                "status": "running" if pending else "done",
                "pending_dates": pending,
                "ready_dates": ready,
            }
            patch = dict(plan.get("preference_patch") or {})
            patch["ready_dates"] = ready
            patch["pending_dates"] = pending
            plan["preference_patch"] = patch
            if not pending:
                plan["ai_rationale"] = (
                    f"Preferences applied. Past days and Done meals stayed locked. "
                    f"All remaining days are ready for {dietary}."
                )
            patch_user_plan(user_id, plan)
            _set_job(
                user_id,
                status="running" if pending else "done",
                message=(
                    f"Updated {d.strftime('%A')}…"
                    if pending
                    else "All remaining days are ready"
                ),
                pending_dates=pending,
                ready_dates=ready,
                updated_at=datetime.now(timezone.utc).isoformat(),
            )
        _set_job(
            user_id,
            status="done",
            message="All remaining days are ready",
            pending_dates=[],
            ready_dates=ready,
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
    except Exception:
        logger.exception("Background plan regen failed for user %s", user_id)
        _set_job(
            user_id,
            status="error",
            message="Background update hit an error — open Plan and tap refresh",
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
