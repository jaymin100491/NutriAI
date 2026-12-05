"""
Live AI meal generation for NutriAI weekly plans.

When OPENAI_API_KEY or ANTHROPIC_API_KEY is set, generate a full Mon–Sun meal
set on the fly for ANY dietary style + cuisine mix (e.g. Mexican vegetarian).
Falls back to None if no key / API error so callers can use the catalog.

Wellness education only — not medical advice.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional

from app.core.config import settings

logger = logging.getLogger("nutriai.ai_meals")

_MEAL_TYPES = ["breakfast", "lunch", "dinner", "snack"]

_SYSTEM = """You are NutriAI's live dietitian chef for a production nutrition coaching app.
Create a practical, appetizing Mon–Sunday meal plan tailored to the patient's
dietary preference, cuisine preferences, goals, dislikes, and calorie target.

You think like a real registered dietitian with continuity of care:
- You remember what this patient ate recently and what they rejected or swapped.
- You never dump a year of history into your thinking — use the compact DIETITIAN MEMORY brief.
- Two weeks with the same diet/cuisine prefs must NOT produce near-identical weeks.
- Prefer structural variety (different proteins, methods, regional sub-styles) over renaming the same dish.

Rules:
- Respect dietary preference strictly (vegan = no animal products; vegetarian = no meat/fish; pescatarian = no land meat).
- Prefer requested cuisines heavily (if they want Mexican vegetarian, most meals should feel Mexican/Latin while staying vegetarian).
- If a cuisine is uncommon, still invent authentic-feeling meals for that cuisine + diet.
- Avoid every disliked ingredient/meal AND anything similar to rejected/swapped dishes in memory.
- Meals must be home-cookable, grocery-store realistic, and professional-sounding.
- Vary dishes across the week; no duplicate meal names.
- Wellness education only — not medical diagnosis or treatment.

Return ONLY valid JSON:
{
  "rationale": "2-3 sentences explaining the plan",
  "meals": [
    {
      "day": 1,
      "weekday": "Monday",
      "meal_type": "breakfast|lunch|dinner|snack",
      "name": "Dish name",
      "cuisine_type": "e.g. Mexican",
      "description": "1 sentence",
      "calories": 400,
      "protein_g": 20,
      "carbs_g": 40,
      "fat_g": 12,
      "fiber_g": 8,
      "prep_time_minutes": 10,
      "cook_time_minutes": 20,
      "servings": 1,
      "ingredients": [
        {"item": "black beans", "quantity": "1", "unit": "cup", "notes": "drained"},
        {"item": "olive oil", "quantity": "1", "unit": "tbsp"}
      ],
      "instructions": [
        "Rinse and drain the black beans.",
        "Warm olive oil in a skillet over medium heat.",
        "Add remaining ingredients and cook 8–10 minutes.",
        "Season to taste and serve immediately."
      ],
      "health_tags": ["high-fiber", "plant-based"]
    }
  ]
}
Exactly 28 meals: days 1-7 × breakfast, lunch, dinner, snack.
Each meal MUST include 5–10 ingredients with real quantities/units AND 4–8 concrete cook steps
(no vague lines like "cook the meal" or "season to taste" alone).
"""


def ai_meal_generation_enabled() -> bool:
    if not getattr(settings, "AI_MEAL_GENERATION", True):
        return False
    return bool(settings.OPENAI_API_KEY or settings.ANTHROPIC_API_KEY)


def ai_meal_user_allowlist() -> List[str]:
    raw = (getattr(settings, "AI_MEAL_USER_EMAILS", None) or "").strip()
    if not raw:
        return []
    return [p.strip().lower() for p in raw.replace("\n", ",").split(",") if p.strip()]


def ai_meal_generation_enabled_for(user: Optional[Dict[str, Any]] = None) -> bool:
    """
    Who gets live OpenAI meals:
      - new_users (default): real product users; cohort seeds stay on catalog
      - allowlist: only AI_MEAL_USER_EMAILS
      - all: every user when keys exist
      - off: never
    """
    if not ai_meal_generation_enabled():
        return False
    mode = str(getattr(settings, "AI_MEAL_MODE", "new_users") or "new_users").strip().lower()
    if mode in ("off", "false", "0", "none"):
        return False
    if mode == "all":
        return True
    if not user:
        return False
    email = str(user.get("email") or "").strip().lower()
    role = str(user.get("role") or "").strip().lower()
    if mode == "allowlist":
        allowlist = ai_meal_user_allowlist()
        if not allowlist:
            return True
        return email in allowlist
    # new_users — production default
    if role == "admin":
        return False
    if email.endswith("@cohort.nutriai.app"):
        return False
    if email == "admin@nutriai.app":
        return False
    return bool(email)


def normalize_cuisine_list(cuisines: Optional[List[str]]) -> List[str]:
    """Fix common typos and title-case cuisine names."""
    if not cuisines:
        return []
    fixes = {
        "maxican": "Mexican",
        "meixcan": "Mexican",
        "mexcian": "Mexican",
        "mediteranean": "Mediterranean",
        "mediaterranean": "Mediterranean",
        "midle eastern": "Middle Eastern",
        "middle-eastern": "Middle Eastern",
        "veg": "Vegetarian",  # ignore if slipped into cuisine list
    }
    out: List[str] = []
    for c in cuisines:
        raw = (c or "").strip()
        if not raw:
            continue
        key = raw.lower()
        if key in fixes:
            fixed = fixes[key]
            if fixed == "Vegetarian":
                continue
            out.append(fixed)
        else:
            out.append(raw[:1].upper() + raw[1:] if raw else raw)
    # dedupe preserve order
    seen = set()
    uniq = []
    for c in out:
        if c.lower() not in seen:
            seen.add(c.lower())
            uniq.append(c)
    return uniq


def _extract_json(text: str) -> Optional[Dict[str, Any]]:
    text = (text or "").strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    m = re.search(r"\{[\s\S]*\}", text)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def _call_openai(
    prompt: str,
    temperature: float = 0.7,
    system: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    if not settings.OPENAI_API_KEY:
        return None
    try:
        import openai

        client = openai.OpenAI(api_key=settings.OPENAI_API_KEY)
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            temperature=max(0.4, min(1.0, float(temperature))),
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system or _SYSTEM},
                {"role": "user", "content": prompt},
            ],
        )
        return _extract_json(resp.choices[0].message.content or "")
    except Exception as exc:
        logger.warning("OpenAI meal generation failed: %s", exc)
        return None


def _call_anthropic(prompt: str, system: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not settings.ANTHROPIC_API_KEY:
        return None
    try:
        import anthropic

        client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
        resp = client.messages.create(
            model="claude-3-5-haiku-20241022",
            max_tokens=8000,
            system=system or _SYSTEM,
            messages=[{"role": "user", "content": prompt}],
        )
        text = "".join(getattr(b, "text", "") for b in resp.content)
        return _extract_json(text)
    except Exception as exc:
        logger.warning("Anthropic meal generation failed: %s", exc)
        return None


def _normalize_ingredients(raw: Any, fallback_name: str) -> List[Dict[str, Any]]:
    if not isinstance(raw, list) or not raw:
        return [{"item": fallback_name, "quantity": "1", "unit": "serving"}]
    out: List[Dict[str, Any]] = []
    for ing in raw:
        if not isinstance(ing, dict):
            continue
        item = str(ing.get("item") or "").strip()
        if not item:
            continue
        out.append(
            {
                "item": item,
                "quantity": str(ing.get("quantity") or "1").strip(),
                "unit": str(ing.get("unit") or "").strip(),
                "notes": str(ing.get("notes") or "").strip() or None,
            }
        )
    return out or [{"item": fallback_name, "quantity": "1", "unit": "serving"}]


def _normalize_instructions(raw: Any, name: str, ingredients: List[Dict[str, Any]]) -> List[str]:
    steps: List[str] = []
    if isinstance(raw, list):
        for s in raw:
            text = str(s or "").strip()
            if text:
                steps.append(text)
    # Reject vague placeholder-only lists
    vague = {"prep fresh ingredients.", "season to taste.", "serve."}
    concrete = [s for s in steps if s.lower().strip() not in vague and "using healthy methods" not in s.lower()]
    if len(concrete) >= 3:
        return concrete
    # Build usable steps from ingredients when the model omitted detail
    mise = ", ".join(
        f"{i.get('quantity', '')} {i.get('unit', '')} {i.get('item', '')}".strip()
        for i in ingredients[:8]
    )
    return [
        f"Gather and measure: {mise}." if mise else f"Gather ingredients for {name}.",
        "Prep produce and proteins (wash, chop, portion) before you turn on heat.",
        f"Cook {name} using the method that fits the dish (sauté, simmer, bake, or grill) until done.",
        "Taste, adjust seasoning with herbs/spices (keep salt moderate), and plate the planned serving size.",
    ]


def _recipe_from_ai_meal(meal: Dict[str, Any], recipe_id: int) -> Dict[str, Any]:
    name = (meal.get("name") or "Balanced meal").strip()
    cuisine = meal.get("cuisine_type") or "International"
    meal_type = meal.get("meal_type") or "lunch"
    ingredients = _normalize_ingredients(meal.get("ingredients"), name)
    instructions = _normalize_instructions(meal.get("instructions"), name, ingredients)
    prep = int(meal.get("prep_time_minutes") or 15)
    cook = int(meal.get("cook_time_minutes") or 20)
    servings = int(meal.get("servings") or 1)
    return {
        "id": recipe_id,
        "name": name,
        "slug": re.sub(r"[^a-z0-9]+", "-", name.lower())[:80],
        "description": meal.get("description") or f"A {cuisine} {meal_type} aligned to your goals.",
        "cuisine_type": cuisine,
        "meal_type": [meal_type] if isinstance(meal_type, str) else list(meal_type),
        "dietary_tags": [],
        "health_tags": meal.get("health_tags") or ["balanced"],
        "prep_time_minutes": prep,
        "cook_time_minutes": cook,
        "servings": servings,
        "difficulty": "easy",
        "image_url": "",
        "ingredients": ingredients,
        "instructions": instructions,
        "nutrition": {
            "calories": int(meal.get("calories") or 400),
            "protein_g": float(meal.get("protein_g") or 20),
            "carbs_g": float(meal.get("carbs_g") or 40),
            "fat_g": float(meal.get("fat_g") or 12),
            "fiber_g": float(meal.get("fiber_g") or 8),
        },
        "primary_protein": (ingredients[0].get("item") if ingredients else "protein"),
        "substitutable_ingredients": [],
        "professional": True,
        "ai_generated": True,
    }


def generate_ai_week_meals(
    *,
    dietary: str,
    cuisine_prefs: List[str],
    dislikes: List[str],
    goal_labels: List[str],
    target_calories: int,
    week_start: str,
    weekdays: List[str],
    lab_summary: Optional[str] = None,
    biometric_notes: Optional[List[str]] = None,
    exclusive_cuisine: bool = False,
    dietitian_brief: Optional[Dict[str, Any]] = None,
    variety_seed: int = 0,
    primary_goal: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """
    Returns {rationale, meals: [plan meal dicts with recipe]} or None.

    dietitian_brief: compact memory (recent names, rejects) — never a full year of plans.
    System prompt is assembled from the living dietitian playbook (safe baseline + learned rules).
    """
    if not ai_meal_generation_enabled():
        return None

    from app.services.dietitian_playbook import assemble_system_prompt

    cuisines = normalize_cuisine_list(cuisine_prefs) or ["Mediterranean", "American"]
    dietary = (dietary or "omnivore").lower()
    goal_key = primary_goal or (goal_labels[0] if goal_labels else "general")

    system_prompt, playbook_meta = assemble_system_prompt(
        dietary=dietary,
        cuisine_prefs=cuisines,
        primary_goal=str(goal_key),
        lab_summary=lab_summary,
    )

    if exclusive_cuisine and cuisines:
        cuisine_rule = (
            f"EXCLUSIVE CUISINE WEEK: EVERY meal (all 28) MUST be authentic {cuisines[0]} cuisine. "
            f"cuisine_type must be \"{cuisines[0]}\" on every meal. No American, Mediterranean, or other cuisines."
        )
    else:
        cuisine_rule = f"Cuisine preferences (prioritize these): {', '.join(cuisines)}"

    memory_block = ""
    if dietitian_brief:
        from app.services.dietitian_memory import format_brief_for_prompt

        memory_block = format_brief_for_prompt(dietitian_brief) + "\n"

    # Temperature rises slightly with variety_seed so long-term users don't get sticky weeks
    creativity_note = (
        f"Creative direction seed: {int(variety_seed)} — "
        "use this to pick a different weekly theme (protein rotation, cooking methods, "
        "regional sub-styles) than prior weeks with the same diet/cuisine prefs.\n"
    )

    prompt = (
        f"Week starting: {week_start}\n"
        f"Weekdays in order: {', '.join(weekdays)}\n"
        f"Dietary preference: {dietary}\n"
        f"{cuisine_rule}\n"
        f"Dislikes / avoid: {', '.join(dislikes) if dislikes else 'none'}\n"
        f"Goals: {', '.join(goal_labels) if goal_labels else 'general wellness'}\n"
        f"Daily calorie target: {target_calories} (distribute roughly across breakfast/lunch/dinner/snack)\n"
        f"Lab context: {lab_summary or 'n/a'}\n"
        f"Biometric notes: {'; '.join(biometric_notes or []) or 'n/a'}\n"
        f"{memory_block}"
        f"{creativity_note}"
        "Each meal needs 5–10 ingredients with real quantities AND 4–8 concrete cook steps.\n"
        "Vary dishes across the week; keep names appetizing and specific (not 'Healthy Bowl').\n"
        "In playbook_applied, list the directive ids you actually used.\n"
        "Generate the full 28-meal JSON now."
    )

    # Slightly higher temperature for long-tenured users (caps at 0.95)
    temp = min(0.95, 0.7 + (0.03 * min(8, int(variety_seed or 0))))
    data = _call_openai(prompt, temperature=temp, system=system_prompt) or _call_anthropic(
        prompt, system=system_prompt
    )
    if not data or not isinstance(data.get("meals"), list):
        logger.warning("AI meal generation returned no usable meals")
        return None

    raw_meals = data["meals"]
    # Index by (day, meal_type) for reliable ordering
    by_key: Dict[tuple, Dict[str, Any]] = {}
    for m in raw_meals:
        if not isinstance(m, dict):
            continue
        day = int(m.get("day") or 0)
        mt = (m.get("meal_type") or "").lower().strip()
        if day < 1 or day > 7 or mt not in _MEAL_TYPES:
            continue
        by_key[(day, mt)] = m

    plan_meals: List[Dict[str, Any]] = []
    recipe_id_base = 900000
    n = 0
    for day_num, weekday in enumerate(weekdays, start=1):
        for mt in _MEAL_TYPES:
            src = by_key.get((day_num, mt))
            if not src:
                # synthesize minimal placeholder from cuisine — should be rare
                src = {
                    "day": day_num,
                    "weekday": weekday,
                    "meal_type": mt,
                    "name": f"{cuisines[0]} {dietary.title()} {mt.title()}",
                    "cuisine_type": cuisines[0],
                    "description": f"Balanced {cuisines[0]} {mt} for {dietary} diet.",
                    "calories": max(150, target_calories // 4),
                    "protein_g": 18,
                    "carbs_g": 40,
                    "fat_g": 12,
                    "fiber_g": 8,
                    "ingredients": [{"item": "seasonal produce", "quantity": "1", "unit": "serving"}],
                    "health_tags": ["balanced"],
                }
            if exclusive_cuisine and cuisines:
                # Force exclusive cuisine tagging even if the model drifts
                src = {**src, "cuisine_type": cuisines[0]}
                name = str(src.get("name") or "")
                # Soft authenticity check — rewrite vague western placeholders
                banned = ("smoothie bowl", "avocado toast", "trail mix", "protein bar", "caesar")
                if any(b in name.lower() for b in banned) and cuisines[0].lower() not in (
                    "american",
                    "mediterranean",
                ):
                    src["name"] = f"{cuisines[0]} {mt.title()} Bowl"
                    src["description"] = f"Authentic-leaning {cuisines[0]} {mt}."
            recipe = _recipe_from_ai_meal(src, recipe_id_base + n)
            n += 1
            plan_meals.append(
                {
                    "day": day_num,
                    "weekday": weekday,
                    "date": "",  # filled by caller
                    "meal_type": mt,
                    "recipe_id": recipe["id"],
                    "recipe": recipe,
                    "cuisine_focus": recipe.get("cuisine_type"),
                    "ai_generated": True,
                }
            )

    if len(plan_meals) < 28:
        logger.warning("AI meal generation incomplete (%s meals)", len(plan_meals))
        return None

    return {
        "rationale": data.get("rationale")
        or f"Live AI plan for {dietary} with {', '.join(cuisines)} focus.",
        "meals": plan_meals,
        "source": "ai_live",
        "cuisines": cuisines,
        "dietary": dietary,
        "playbook": playbook_meta,
        "playbook_applied": data.get("playbook_applied") or playbook_meta.get("directives_used"),
    }
