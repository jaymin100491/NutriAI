"""
Weekly diet plan scheduling — production rules:

- Plans are fixed Mon–Sun calendar weeks
- Next week's plan is generated/released on Friday
- Recent biometrics influence next week's calorie/macro tilt
- Past plans remain stored for history / improvement review
"""
from __future__ import annotations

import random
from copy import deepcopy
from datetime import date, timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.db.store import (
    get_user_goals,
    get_user_plan,
    get_user_preferences,
    next_plan_id,
    patch_user_plan,
    set_user_plan,
)
from app.db.database import SessionLocal
from app.db import repository as repo
from app.services.professional_meals import build_professional_catalog, PROFESSIONAL_MEALS
from app.services.goal_service import get_goals_for_user, GOAL_DEFINITIONS
from app.services.diet_plan_engine import _nutrition_for_goal, _build_shopping_list, MEAL_TYPES

_MEAL_ORDER = {m: i for i, m in enumerate(MEAL_TYPES)}


def _meal_sort_key(meal: Dict[str, Any]) -> Tuple[str, int]:
    """Breakfast → lunch → dinner → snack (never alphabetical dinner-before-lunch)."""
    mt = str(meal.get("meal_type") or "").lower()
    return (str(meal.get("date") or ""), _MEAL_ORDER.get(mt, 99))


def _sort_meals(meals: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return sorted(meals, key=_meal_sort_key)
from app.services.ai_meal_generator import (
    ai_meal_generation_enabled_for,
    generate_ai_week_meals,
    normalize_cuisine_list,
)
from app.services.nutrition_learning import persist_plan_decision, resolve_targets_for_user


def week_bounds(ref: Optional[date] = None) -> Tuple[date, date]:
    """Return Monday–Sunday for the week containing ref (default today)."""
    d = ref or date.today()
    monday = d - timedelta(days=d.weekday())  # Monday=0
    sunday = monday + timedelta(days=6)
    return monday, sunday


def next_week_bounds(ref: Optional[date] = None) -> Tuple[date, date]:
    monday, _ = week_bounds(ref)
    next_monday = monday + timedelta(days=7)
    return next_monday, next_monday + timedelta(days=6)


def is_friday(ref: Optional[date] = None) -> bool:
    return (ref or date.today()).weekday() == 4


def _biometric_adjustments(user_id: int) -> Dict[str, Any]:
    """Tilt next week's targets using last ~7 days of biometrics."""
    db = SessionLocal()
    try:
        entries = repo.get_tracking_entries(db, user_id, days=14)
    finally:
        db.close()

    notes: List[str] = []
    calorie_delta = 0
    tags: List[str] = []

    if len(entries) < 2:
        return {"calorie_delta": 0, "extra_tags": [], "notes": ["Not enough biometric history yet — using baseline targets."]}

    recent = entries[-7:]
    weights = [e["weight_lbs"] for e in recent if e.get("weight_lbs") is not None]
    glucose = [e["blood_glucose"] for e in recent if e.get("blood_glucose") is not None]
    adherence = [e.get("adherence_percent") for e in recent if e.get("adherence_percent") is not None]

    if len(weights) >= 2:
        delta = weights[-1] - weights[0]
        if delta > 1.5:
            calorie_delta -= 150
            tags += ["lean", "high-protein", "high-fiber"]
            notes.append(f"Weight up ~{delta:.1f} lbs this week — slight calorie reduction and higher protein focus.")
        elif delta < -1.5:
            calorie_delta += 100
            tags += ["nutrient-dense", "balanced"]
            notes.append(f"Weight down ~{abs(delta):.1f} lbs — supporting recovery calories.")

    if glucose:
        avg_g = sum(glucose) / len(glucose)
        if avg_g >= 110:
            tags += ["low-glycemic", "high-fiber", "complex-carbs"]
            notes.append(f"Average glucose ~{avg_g:.0f} — prioritizing low-glycemic meals.")

    if adherence:
        avg_a = sum(float(a) for a in adherence) / len(adherence)
        if avg_a < 70:
            notes.append("Adherence was lower — next week uses simpler, familiar meal patterns.")

    if not notes:
        notes.append("Biometrics stable — maintaining current nutrition targets.")

    return {"calorie_delta": calorie_delta, "extra_tags": list(set(tags)), "notes": notes}


def _recipe_matches_diet(recipe: Dict[str, Any], dietary: str) -> bool:
    """Hard diet gate — never serve chicken/fish/etc. for vegetarian users."""
    dietary = (dietary or "omnivore").lower()
    if dietary in ("", "omnivore"):
        return True

    name = (recipe.get("name") or "").lower()
    protein = (recipe.get("primary_protein") or "").lower()
    tags = {t.lower() for t in (recipe.get("dietary_tags") or [])}
    ingredients = " ".join(
        str((i or {}).get("item") or "").lower() for i in (recipe.get("ingredients") or [])
    )
    haystack = f"{name} {protein} {ingredients}"

    meat = [
        "chicken", "turkey", "beef", "steak", "shrimp", "salmon", "cod", "fish",
        "pork", "lamb", "bacon", "meat", "seafood", "prawn", "tuna", "anchovy",
    ]
    land = ["chicken", "turkey", "beef", "steak", "pork", "lamb", "bacon", "meat"]
    animal = meat + [
        "yogurt", "paneer", "feta", "cheese", "egg", "omelette", "cottage",
        "whey", "raita", "honey", "butter", "ghee", "milk",
    ]

    if dietary == "vegetarian":
        if tags & {"vegetarian", "vegan"}:
            # Still block if name clearly contains meat (bad tagging)
            return not any(m in haystack for m in meat)
        return not any(m in haystack for m in meat)
    if dietary == "pescatarian":
        return not any(m in haystack for m in land)
    if dietary == "vegan":
        if "vegan" in tags:
            return True
        return not any(a in haystack for a in animal)
    return True


def _learned_as_catalog_entries(
    meal_type: str,
    dietary: str,
    cuisine_prefs: List[str],
    *,
    exclusive_cuisine: bool = False,
) -> List[Dict[str, Any]]:
    """Shape learned AI meals like professional catalog recipes."""
    try:
        from app.services.meal_learning_service import get_learned_meals

        learned = get_learned_meals(
            meal_type=meal_type,
            dietary=dietary,
            cuisine_prefs=cuisine_prefs,
            exclusive_cuisine=exclusive_cuisine,
            limit=60,
        )
    except Exception:
        return []

    out: List[Dict[str, Any]] = []
    for m in learned:
        entry = deepcopy(m)
        # Catalog uses meal_type as a list for membership checks
        entry["meal_type"] = [meal_type]
        entry["health_tags"] = list(m.get("goal_tags") or m.get("health_tags") or [])
        entry["professional"] = False
        entry["learned"] = True
        # Boost frequently reused AI meals
        entry["_learn_boost"] = min(6, int(m.get("use_count") or 1))
        out.append(entry)
    return out


def _filter_professional(
    meal_type: str,
    dietary: str,
    dislikes: List[str],
    goal_tags: List[str],
    cuisine_prefs: List[str],
    *,
    exclusive_cuisine: bool = False,
) -> List[Dict[str, Any]]:
    dietary = (dietary or "omnivore").lower()
    dislikes = [d.lower() for d in dislikes if d]
    catalog = build_professional_catalog() + _learned_as_catalog_entries(
        meal_type,
        dietary,
        cuisine_prefs,
        exclusive_cuisine=exclusive_cuisine,
    )
    cuisine_set = {str(c).lower() for c in (cuisine_prefs or []) if c}

    scored: List[Tuple[int, Dict[str, Any]]] = []
    for r in catalog:
        mt = r.get("meal_type", [])
        if isinstance(mt, str):
            mt = [mt]
        if meal_type not in mt:
            continue
        if not _recipe_matches_diet(r, dietary):
            continue
        name = (r.get("name") or "").lower()
        if any(d in name for d in dislikes):
            continue
        ctype = str(r.get("cuisine_type") or "").lower()
        if exclusive_cuisine and cuisine_set and ctype not in cuisine_set:
            # Soft prefer: still allow if name hints at cuisine
            if not any(c in name for c in cuisine_set):
                continue

        score = len(set(goal_tags) & set(r.get("health_tags", [])))
        if cuisine_set and ctype in cuisine_set:
            score += 5 if exclusive_cuisine else 2
        if r.get("learned"):
            score += 3 + int(r.get("_learn_boost") or 0)
        scored.append((score, r))

    scored.sort(key=lambda x: x[0], reverse=True)
    ranked = [r for _, r in scored]
    if ranked:
        return ranked

    # Exclusive cuisine: never silently fill with unrelated cuisines
    if exclusive_cuisine and cuisine_set:
        cuisine_only = [
            r
            for r in catalog
            if meal_type in (r.get("meal_type") if isinstance(r.get("meal_type"), list) else [r.get("meal_type")])
            and (
                str(r.get("cuisine_type") or "").lower() in cuisine_set
                or any(c in (r.get("name") or "").lower() for c in cuisine_set)
            )
        ]
        if cuisine_only:
            return cuisine_only
        # Last resort: any meal_type match for that cuisine (ignore diet tags)
        any_cuisine = [
            r
            for r in catalog
            if str(r.get("cuisine_type") or "").lower() in cuisine_set
            or any(c in (r.get("name") or "").lower() for c in cuisine_set)
        ]
        if any_cuisine:
            return any_cuisine

    # Prefer mode fallback — same diet only, never open the full (meat) catalog
    return [
        r for r in catalog
        if meal_type in (r.get("meal_type") if isinstance(r.get("meal_type"), list) else [r.get("meal_type")])
        and _recipe_matches_diet(r, dietary)
    ]


def _locked_plan_stub(user: Dict[str, Any], status: Dict[str, Any]) -> Dict[str, Any]:
    monday, sunday = week_bounds()
    return {
        "id": 0,
        "user_id": int(user["id"]),
        "title": "Complete your coaching profile",
        "plan_type": "locked",
        "week_start": monday.isoformat(),
        "week_end": sunday.isoformat(),
        "start_date": monday.isoformat(),
        "end_date": sunday.isoformat(),
        "duration_days": 7,
        "goals": [],
        "meals": [],
        "shopping_list": [],
        "profile_locked": True,
        "profile_status": status,
        "ai_rationale": status.get("message")
        or "Finish diet, cuisine, and about-you so we can build a real week.",
        "generation_source": "locked",
        "target_calories": None,
        "macro_targets": {},
    }


def generate_weekly_plan(
    user: Dict[str, Any],
    *,
    for_next_week: bool = False,
    lab_summary: Optional[str] = None,
    allow_ai: bool = True,
    cuisine_override: Optional[List[str]] = None,
    cuisine_mode: str = "prefer",
    skip_profile_gate: bool = False,
) -> Dict[str, Any]:
    """
    Generate a Mon–Sun professional weekly plan and archive the previous current plan.

    Targets come from the production NutritionTargetEngine (BMR/TDEE + labs + learning).
    New product users get OpenAI meals; cohort seeds stay on the catalog.
    AI meals are ingested into the learned catalog so the engine strengthens over time.

    cuisine_override: force cuisine list for this generation (e.g. ["Indian"]).
    cuisine_mode: "prefer" (weighted) or "exclusive" (almost all meals that cuisine).
    """
    from app.services.diet_profile_service import profile_checklist

    user_id = int(user["id"])
    if not skip_profile_gate:
        status = profile_checklist(user)
        if not status.get("can_generate_plan"):
            raise ValueError(status.get("message") or "Complete your coaching profile first.")

    use_ai = allow_ai and ai_meal_generation_enabled_for(user)
    today = date.today()
    if for_next_week:
        start, end = next_week_bounds(today)
        week_label = "Next week"
    else:
        start, end = week_bounds(today)
        week_label = "This week"

    goals = get_goals_for_user(user_id, user) or []
    goal_types = [g["goal_type"] for g in sorted(goals, key=lambda g: g.get("priority", 99))]
    if not goal_types:
        goal_types = ["increase_energy"]
    primary_goal = goal_types[0]

    bio = _biometric_adjustments(user_id)
    labs: List[Dict[str, Any]] = []
    tracking: List[Dict[str, Any]] = []
    db = SessionLocal()
    try:
        labs = repo.get_lab_results(db, user_id)
        tracking = repo.get_tracking_entries(db, user_id, days=14)
    finally:
        db.close()

    prefs = get_user_preferences(user_id)
    # Merge demographics captured from PDF import / prefs into the user dict
    user_for_engine = {
        **user,
        "sex": prefs.get("sex") or user.get("sex"),
        "date_of_birth": prefs.get("date_of_birth") or user.get("date_of_birth"),
        "age": prefs.get("age") or user.get("age"),
        "activity_level": prefs.get("activity_level") or user.get("activity_level") or "moderate",
    }
    nutrition = resolve_targets_for_user(
        user=user_for_engine,
        goals=goals if goals else [{"goal_type": primary_goal}],
        lab_results=labs,
        tracking=tracking,
        biometric_calorie_delta=int(bio.get("calorie_delta") or 0),
    )
    target_calories = int(nutrition.target_calories)
    macro_targets = dict(nutrition.macro_targets)
    goal_tags = list(set(list(nutrition.health_tags) + list(bio.get("extra_tags") or [])))
    if not lab_summary:
        lab_summary = nutrition.lab_summary

    dietary = prefs.get("dietary_preference") or user.get("dietary_preference") or "omnivore"
    dislikes = prefs.get("dislikes") or prefs.get("disliked_ingredients") or []
    if cuisine_override:
        cuisine_prefs = normalize_cuisine_list(cuisine_override) or ["Indian"]
    else:
        cuisine_prefs = normalize_cuisine_list(
            prefs.get("cuisine_preferences")
            or user.get("cuisine_preferences")
            or ["Indian", "Mediterranean", "Mexican", "Thai", "Japanese", "American", "Middle Eastern", "Asian"]
        )
    exclusive_cuisine = (cuisine_mode or "prefer").lower() == "exclusive"

    weekdays: List[str] = []
    d = start
    while d <= end:
        weekdays.append(d.strftime("%A"))
        d += timedelta(days=1)

    meals: List[Dict[str, Any]] = []
    generation_source = "catalog"
    ai_rationale_extra = ""

    goal_labels = [
        next((g.get("label") for g in goals if g.get("goal_type") == gt), gt) for gt in goal_types
    ]

    # Compact RD memory — recent/rejected names only (never a year of full plans)
    from app.services.dietitian_memory import (
        build_dietitian_brief,
        filter_ai_meals_against_memory,
        is_too_similar,
        record_served_week,
    )

    dietitian_brief = build_dietitian_brief(user_id)
    variety_seed = int(dietitian_brief.get("variety_seed") or 0)
    memory_recent = list(dietitian_brief.get("recent_meal_names") or [])
    memory_rejected = list(dietitian_brief.get("rejected_meal_names") or [])
    dietitian_meta: Dict[str, Any] = {"brief": dietitian_brief.get("summary")}

    def _catalog_replacement(bad_meal: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Swap an AI near-duplicate for a catalog/learned meal that passes memory checks."""
        mt = str(bad_meal.get("meal_type") or "lunch").lower()
        pool = _filter_professional(
            mt,
            dietary,
            dislikes,
            goal_tags,
            cuisine_prefs,
            exclusive_cuisine=exclusive_cuisine,
        )
        used = set(memory_recent) | set(memory_rejected)
        for r in pool:
            name = r.get("name") or ""
            if name in used:
                continue
            bad, _ = is_too_similar(name, recent=memory_recent, rejected=memory_rejected)
            if bad:
                continue
            recipe = deepcopy(r)
            return {
                **bad_meal,
                "recipe_id": recipe.get("id"),
                "recipe": recipe,
                "cuisine_focus": recipe.get("cuisine_type"),
                "dietitian_replaced": True,
                "ai_generated": False,
            }
        return None

    if use_ai:
        ai = generate_ai_week_meals(
            dietary=dietary,
            cuisine_prefs=cuisine_prefs,
            dislikes=dislikes,
            goal_labels=goal_labels,
            target_calories=target_calories,
            week_start=start.isoformat(),
            weekdays=weekdays,
            lab_summary=lab_summary,
            biometric_notes=list(bio.get("notes") or []) + list(nutrition.notes),
            exclusive_cuisine=exclusive_cuisine,
            dietitian_brief=dietitian_brief,
            variety_seed=variety_seed,
            primary_goal=primary_goal,
        )
        if ai and ai.get("meals"):
            generation_source = "ai_live"
            ai_rationale_extra = ai.get("rationale") or ""
            dietitian_meta["playbook"] = ai.get("playbook")
            dietitian_meta["playbook_applied"] = ai.get("playbook_applied")
            day = start
            day_num = 1
            by_day: Dict[int, List[Dict[str, Any]]] = {}
            for m in ai["meals"]:
                by_day.setdefault(int(m["day"]), []).append(m)
            while day <= end:
                day_meals = by_day.get(day_num, [])
                # Enforce breakfast → lunch → dinner → snack even if AI returns shuffled
                day_meals = sorted(
                    day_meals,
                    key=lambda m: _MEAL_ORDER.get(str(m.get("meal_type") or "").lower(), 99),
                )
                for m in day_meals:
                    item = deepcopy(m)
                    item["date"] = day.isoformat()
                    item["weekday"] = day.strftime("%A")
                    meals.append(item)
                day += timedelta(days=1)
                day_num += 1

            # Local RD gate: replace near-duplicates of recent/rejected dishes
            meals, dietitian_meta = filter_ai_meals_against_memory(
                meals,
                dietitian_brief,
                replace_fn=_catalog_replacement,
            )
            if dietitian_meta.get("replaced"):
                ai_rationale_extra = (
                    (ai_rationale_extra + " ").strip()
                    + f" Dietitian engine refreshed {dietitian_meta['replaced']} "
                    "near-duplicate dish(es) from your history."
                )

            # Persist AI meals into the shared learned catalog (engine gets stronger)
            try:
                from app.services.meal_learning_service import ingest_ai_meals

                ingest_ai_meals(
                    user_id=user_id,
                    meals=meals,
                    dietary=str(dietary).lower(),
                    cuisine_prefs=cuisine_prefs,
                    source="ai_live",
                )
            except Exception:
                pass

    if not meals:
        # Catalog fallback (also used when AI keys are not yet configured)
        generation_source = "catalog"
        rng = random.Random(
            hash(
                f"{user_id}|{start.isoformat()}|{primary_goal}|{dietary}|"
                f"{','.join(dislikes)}|v{variety_seed}"
            )
            & 0xFFFFFFFF
        )
        recent_names: List[str] = list(memory_recent[-12:])
        day = start
        day_num = 1
        while day <= end:
            for meal_type in MEAL_TYPES:
                pool = _filter_professional(
                    meal_type,
                    dietary,
                    dislikes,
                    goal_tags,
                    cuisine_prefs,
                    exclusive_cuisine=exclusive_cuisine,
                )
                fresh = []
                for p in pool:
                    name = p.get("name") or ""
                    if name in recent_names[-10:]:
                        continue
                    bad, _ = is_too_similar(name, recent=recent_names, rejected=memory_rejected)
                    if not bad:
                        fresh.append(p)
                pool = fresh or pool
                recipe = deepcopy(rng.choice(pool[: max(3, min(12, len(pool)))]))
                recent_names.append(recipe["name"])
                meals.append(
                    {
                        "day": day_num,
                        "weekday": day.strftime("%A"),
                        "date": day.isoformat(),
                        "meal_type": meal_type,
                        "recipe_id": recipe["id"],
                        "recipe": recipe,
                        "cuisine_focus": recipe.get("cuisine_type"),
                    }
                )
            day += timedelta(days=1)
            day_num += 1
        ai_rationale_extra = (
            "Built from the professional meal engine with dietitian memory "
            "(recent + rejected dishes avoided). "
            "Add OPENAI_API_KEY or ANTHROPIC_API_KEY for live on-the-fly generation of any cuisine."
        )

    primary_label = next((g.get("label") for g in goals if g.get("goal_type") == primary_goal), primary_goal)
    source_note = (
        "Live AI chef generated meals for your exact diet + cuisine preferences."
        if generation_source == "ai_live"
        else "Catalog engine used (AI keys not configured or AI unavailable)."
    )
    engine_note = " ".join(nutrition.notes)
    plan = {
        "id": next_plan_id(),
        "user_id": user_id,
        "title": f"{week_label}: {primary_label} (Mon–Sun)",
        "plan_type": "weekly_fixed",
        "week_start": start.isoformat(),
        "week_end": end.isoformat(),
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "duration_days": 7,
        "goals": goal_types,
        "goal_details": goals,
        "primary_goal": primary_goal,
        "target_calories": target_calories,
        "macro_targets": macro_targets,
        "nutrition_engine": nutrition.as_engine_payload(),
        "cuisine_rotation": cuisine_prefs,
        "cuisine_mode": "exclusive" if exclusive_cuisine else "prefer",
        "dietary_preference": dietary,
        "meals": _sort_meals(meals),
        "shopping_list": _build_shopping_list(meals),
        "biometric_notes": bio.get("notes", []),
        "generation_source": generation_source,
        "dietitian_memory": dietitian_meta,
        "ai_rationale": (
            f"Fixed Mon–Sun plan for {start.isoformat()} → {end.isoformat()}. "
            f"Primary focus: {primary_label}. {source_note} "
            + (ai_rationale_extra + " " if ai_rationale_extra else "")
            + f" Continuity: {dietitian_brief.get('summary', 'fresh patient')}. "
            + engine_note + " "
            + " ".join(bio.get("notes", []))
            + (f" Labs: {lab_summary}" if lab_summary else "")
            + " Next week's plan is prepared every Friday from your biometrics + goals."
        ),
        "released_on": today.isoformat(),
        "customization_count": 0,
        "professional": True,
    }
    saved = set_user_plan(user_id, plan)
    persist_plan_decision(user_id=user_id, plan=saved, targets=nutrition)
    try:
        record_served_week(user_id, meals, week_start=start.isoformat())
    except Exception:
        pass
    return saved


def ensure_current_week_plan(user: Dict[str, Any]) -> Dict[str, Any]:
    """Return current week's plan; create if missing or week rolled over."""
    from app.services.diet_profile_service import profile_checklist

    existing = get_user_plan(int(user["id"]))
    monday, sunday = week_bounds()
    if existing and existing.get("week_start") == monday.isoformat() and existing.get("meals"):
        return existing

    status = profile_checklist(user)
    if not status.get("can_generate_plan"):
        return _locked_plan_stub(user, status)

    return generate_weekly_plan(user, for_next_week=False)


def regenerate_remaining_days(
    user: Dict[str, Any],
    *,
    effective_after: Optional[date] = None,
) -> Dict[str, Any]:
    """
    Preference change mid-week — progressive path:
    keep past + today + Done meals; first future day ready immediately.
    """
    from app.services.plan_regen_service import start_progressive_regen

    result = start_progressive_regen(user, change_summary="Preferences updated")
    return result["plan"]


def friday_release_next_week(user: Dict[str, Any]) -> Dict[str, Any]:
    """Generate next week's plan (call on Fridays or via admin/manual)."""
    return generate_weekly_plan(user, for_next_week=True)


def schedule_status(user_id: int, user: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    today = date.today()
    monday, sunday = week_bounds(today)
    n_mon, n_sun = next_week_bounds(today)
    existing = get_user_plan(user_id)
    identity = user or {"id": user_id}
    ai_live = ai_meal_generation_enabled_for(identity)
    return {
        "today": today.isoformat(),
        "weekday": today.strftime("%A"),
        "is_friday": is_friday(today),
        "current_week": {"start": monday.isoformat(), "end": sunday.isoformat()},
        "next_week": {"start": n_mon.isoformat(), "end": n_sun.isoformat()},
        "current_plan_week_start": (existing or {}).get("week_start"),
        "next_plan_available": bool(existing and existing.get("week_start") == n_mon.isoformat()),
        "ai_meal_generation": ai_live,
        "generation_mode": "ai_live" if ai_live else "catalog_fallback",
        "message": (
            "Friday release: next week's Mon–Sun plan is ready to generate from your latest biometrics."
            if is_friday(today)
            else "Track biometrics daily. Your next Mon–Sun plan is prepared every Friday."
        ),
    }
