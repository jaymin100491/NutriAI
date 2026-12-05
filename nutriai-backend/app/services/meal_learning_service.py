"""
AI meal learning — store OpenAI/Anthropic-generated meals into a shared catalog
so the plan engine gets stronger over time (not just one-shot JSON in a plan).
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set

from app.db.database import SessionLocal
from app.db.models import LearnedMealRecord

logger = logging.getLogger(__name__)

_NEXT_LEARNED_ID_BASE = 800_000


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:80] or "meal"


def _fingerprint(name: str, meal_type: str, cuisine: str, dietary: str) -> str:
    key = f"{_slug(name)}|{meal_type}|{_slug(cuisine)}|{_slug(dietary)}"
    return hashlib.sha256(key.encode()).hexdigest()[:32]


def _recipe_payload(meal: Dict[str, Any], *, dietary: str, cuisine_prefs: List[str]) -> Dict[str, Any]:
    recipe = meal.get("recipe") if isinstance(meal.get("recipe"), dict) else {}
    if not recipe and meal.get("name"):
        recipe = {
            "name": meal.get("name"),
            "description": meal.get("description") or "",
            "ingredients": meal.get("ingredients") or [],
            "instructions": meal.get("instructions") or [],
            "nutrition": meal.get("nutrition") or {},
            "prep_time_minutes": meal.get("prep_time_minutes") or 20,
            "cuisine_type": meal.get("cuisine_type") or meal.get("cuisine_focus"),
            "dietary_tags": meal.get("dietary_tags") or [],
            "goal_tags": meal.get("goal_tags") or [],
        }
    name = (recipe.get("name") or meal.get("name") or "Untitled meal").strip()
    cuisine = (
        recipe.get("cuisine_type")
        or meal.get("cuisine_focus")
        or meal.get("cuisine_type")
        or (cuisine_prefs[0] if cuisine_prefs else "fusion")
    )
    tags = list(recipe.get("dietary_tags") or [])
    if dietary and dietary not in tags:
        tags.append(dietary)
    nutrition = recipe.get("nutrition") or {}
    return {
        "name": name,
        "description": recipe.get("description") or meal.get("description") or "",
        "ingredients": list(recipe.get("ingredients") or []),
        "instructions": list(recipe.get("instructions") or []),
        "nutrition": {
            "calories": int(nutrition.get("calories") or 400),
            "protein_g": float(nutrition.get("protein_g") or 20),
            "carbs_g": float(nutrition.get("carbs_g") or 40),
            "fat_g": float(nutrition.get("fat_g") or 15),
            "fiber_g": float(nutrition.get("fiber_g") or 5),
        },
        "prep_time_minutes": int(recipe.get("prep_time_minutes") or 20),
        "cuisine_type": str(cuisine).lower(),
        "dietary_tags": [str(t).lower() for t in tags],
        "goal_tags": [str(t).lower() for t in (recipe.get("goal_tags") or [])],
        "allergens": list(recipe.get("allergens") or []),
        "source": "ai_learned",
    }


def ingest_ai_meals(
    *,
    user_id: int,
    meals: List[Dict[str, Any]],
    dietary: str,
    cuisine_prefs: Optional[List[str]] = None,
    source: str = "ai_live",
) -> int:
    """
    Persist AI-generated meals into learned_meals.
    Dedupes by fingerprint; bumps use_count on repeats.
    Returns number of new rows inserted.
    """
    if not meals:
        return 0
    cuisine_prefs = cuisine_prefs or []
    db = SessionLocal()
    inserted = 0
    try:
        for m in meals:
            meal_type = str(m.get("meal_type") or "lunch").lower()
            payload = _recipe_payload(m, dietary=dietary, cuisine_prefs=cuisine_prefs)
            name = payload["name"]
            cuisine = payload["cuisine_type"]
            fp = _fingerprint(name, meal_type, cuisine, dietary)
            existing = (
                db.query(LearnedMealRecord)
                .filter(LearnedMealRecord.fingerprint == fp)
                .first()
            )
            if existing:
                existing.use_count = int(existing.use_count or 1) + 1
                existing.last_used_at = datetime.now(timezone.utc)
                # Refresh payload lightly if richer
                try:
                    old = json.loads(existing.payload_json or "{}")
                    if len(payload.get("ingredients") or []) > len(old.get("ingredients") or []):
                        existing.payload_json = json.dumps(payload)
                except Exception:
                    pass
                continue

            # Allocate stable catalog id in learned range
            max_row = (
                db.query(LearnedMealRecord)
                .order_by(LearnedMealRecord.catalog_id.desc())
                .first()
            )
            next_id = (max_row.catalog_id + 1) if max_row and max_row.catalog_id else _NEXT_LEARNED_ID_BASE
            row = LearnedMealRecord(
                fingerprint=fp,
                catalog_id=next_id,
                name=name,
                meal_type=meal_type,
                cuisine_type=cuisine,
                dietary_preference=dietary,
                source=source,
                created_by_user_id=user_id,
                use_count=1,
                payload_json=json.dumps(payload),
                last_used_at=datetime.now(timezone.utc),
            )
            db.add(row)
            inserted += 1
        db.commit()
        if inserted:
            logger.info("Learned %s new AI meals (user=%s dietary=%s)", inserted, user_id, dietary)
    except Exception as e:
        db.rollback()
        logger.warning("meal learning ingest failed: %s", e)
    finally:
        db.close()
    return inserted


def get_learned_meals(
    *,
    meal_type: Optional[str] = None,
    dietary: Optional[str] = None,
    cuisine_prefs: Optional[List[str]] = None,
    exclusive_cuisine: bool = False,
    limit: int = 80,
) -> List[Dict[str, Any]]:
    """Return learned meals shaped like professional_meals catalog entries."""
    db = SessionLocal()
    try:
        q = db.query(LearnedMealRecord)
        if meal_type:
            q = q.filter(LearnedMealRecord.meal_type == meal_type.lower())
        if dietary:
            q = q.filter(LearnedMealRecord.dietary_preference == dietary.lower())
        rows = q.order_by(LearnedMealRecord.use_count.desc()).limit(limit * 3).all()
        out: List[Dict[str, Any]] = []
        cuisine_set = {c.lower() for c in (cuisine_prefs or []) if c}
        for r in rows:
            try:
                payload = json.loads(r.payload_json or "{}")
            except Exception:
                continue
            cuisine = (r.cuisine_type or payload.get("cuisine_type") or "").lower()
            if exclusive_cuisine and cuisine_set and cuisine not in cuisine_set:
                continue
            if cuisine_set and not exclusive_cuisine and cuisine and cuisine not in cuisine_set:
                # soft prefer — still include but later
                pass
            item = deepcopy(payload)
            item["id"] = int(r.catalog_id)
            item["meal_type"] = r.meal_type
            item["cuisine_type"] = cuisine
            item["learned"] = True
            item["use_count"] = int(r.use_count or 1)
            item["source"] = r.source or "ai_learned"
            out.append(item)
            if len(out) >= limit:
                break

        # Prefer cuisine matches first
        if cuisine_set:
            matched = [m for m in out if (m.get("cuisine_type") or "").lower() in cuisine_set]
            rest = [m for m in out if m not in matched]
            out = matched + rest
        return out[:limit]
    except Exception as e:
        logger.warning("get_learned_meals failed: %s", e)
        return []
    finally:
        db.close()


def learned_catalog_stats() -> Dict[str, Any]:
    db = SessionLocal()
    try:
        total = db.query(LearnedMealRecord).count()
        by_cuisine: Dict[str, int] = {}
        for r in db.query(LearnedMealRecord).all():
            c = (r.cuisine_type or "unknown").lower()
            by_cuisine[c] = by_cuisine.get(c, 0) + 1
        return {"total": total, "by_cuisine": by_cuisine}
    except Exception:
        return {"total": 0, "by_cuisine": {}}
    finally:
        db.close()
