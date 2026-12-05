"""
Dietitian memory — compact coaching memory so plan generation behaves like a
real RD: remembers what you ate recently, what you swapped away, and avoids
dumping a year of plans into OpenAI.

Design:
- Look back ~4 weeks of plan history (names + meal types), not full year payloads
- Keep a rolling reject list from swaps / dislikes / skips
- Produce a small brief for the LLM + a local post-filter for near-duplicates
"""
from __future__ import annotations

import re
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from app.db.database import SessionLocal
from app.db.models import DietPlanRecord
from app.db.store import get_user_preferences, set_user_preferences

_STOP = {
    "with", "and", "the", "for", "from", "over", "under", "style", "bowl",
    "plate", "meal", "fresh", "homemade", "healthy", "classic", "simple",
    "served", "side", "sauce", "mix", "dish",
}


def _slug_tokens(name: str) -> Set[str]:
    words = re.findall(r"[a-z0-9]+", (name or "").lower())
    return {w for w in words if len(w) > 2 and w not in _STOP}


def meal_fingerprint(name: str) -> str:
    toks = sorted(_slug_tokens(name))
    return "-".join(toks[:6]) if toks else re.sub(r"[^a-z0-9]+", "-", (name or "").lower())[:40]


def similarity(a: str, b: str) -> float:
    """Jaccard overlap on meaningful tokens (0..1)."""
    ta, tb = _slug_tokens(a), _slug_tokens(b)
    if not ta or not tb:
        return 1.0 if (a or "").strip().lower() == (b or "").strip().lower() else 0.0
    inter = len(ta & tb)
    union = len(ta | tb)
    return inter / union if union else 0.0


def record_rejected_meal(
    user_id: int,
    *,
    name: str,
    meal_type: Optional[str] = None,
    reason: Optional[str] = None,
    source: str = "swap",
) -> None:
    """Persist a structured reject so future weeks avoid similar dishes."""
    if not (name or "").strip():
        return
    prefs = get_user_preferences(user_id)
    memory = dict(prefs.get("dietitian_memory") or {})
    rejected = list(memory.get("rejected") or [])
    entry = {
        "name": name.strip(),
        "fingerprint": meal_fingerprint(name),
        "meal_type": (meal_type or "").lower() or None,
        "reason": (reason or "").strip() or None,
        "source": source,
        "at": datetime.now(timezone.utc).isoformat(),
    }
    # Dedupe by fingerprint
    rejected = [r for r in rejected if r.get("fingerprint") != entry["fingerprint"]]
    rejected.append(entry)
    memory["rejected"] = rejected[-80:]  # keep last ~80 rejects (years of swaps, compact)
    prefs["dietitian_memory"] = memory
    set_user_preferences(user_id, prefs)


def record_served_week(user_id: int, meals: List[Dict[str, Any]], *, week_start: Optional[str] = None) -> None:
    """Roll recent served meal names into memory after a plan is generated."""
    prefs = get_user_preferences(user_id)
    memory = dict(prefs.get("dietitian_memory") or {})
    recent = list(memory.get("recent_served") or [])
    names: List[Dict[str, Any]] = []
    for m in meals or []:
        recipe = m.get("recipe") if isinstance(m.get("recipe"), dict) else {}
        name = (recipe.get("name") or m.get("name") or "").strip()
        if not name:
            continue
        names.append(
            {
                "name": name,
                "fingerprint": meal_fingerprint(name),
                "meal_type": str(m.get("meal_type") or "").lower(),
                "week_start": week_start,
            }
        )
    if not names:
        return
    recent.append(
        {
            "week_start": week_start,
            "at": datetime.now(timezone.utc).isoformat(),
            "meals": names,
        }
    )
    memory["recent_served"] = recent[-8:]  # ~2 months of weeks max
    # Bump variety seed so identical prefs still get a different creative tilt
    memory["variety_seed"] = int(memory.get("variety_seed") or 0) + 1
    prefs["dietitian_memory"] = memory
    set_user_preferences(user_id, prefs)


def _plans_from_history(user_id: int, limit_weeks: int = 4) -> List[Dict[str, Any]]:
    db = SessionLocal()
    try:
        rows = (
            db.query(DietPlanRecord)
            .filter(DietPlanRecord.user_id == user_id)
            .order_by(DietPlanRecord.created_at.desc())
            .limit(max(1, limit_weeks) + 2)
            .all()
        )
        return [r.payload for r in rows if isinstance(r.payload, dict)]
    except Exception:
        return []
    finally:
        db.close()


def build_dietitian_brief(
    user_id: int,
    *,
    lookback_weeks: int = 4,
    max_recent_names: int = 36,
    max_rejected: int = 24,
) -> Dict[str, Any]:
    """
    Compact brief for OpenAI + local filtering.
    Never dumps full historical plans — only names / rejects / cues.
    """
    prefs = get_user_preferences(user_id)
    memory = dict(prefs.get("dietitian_memory") or {})
    recent_served = list(memory.get("recent_served") or [])
    rejected = list(memory.get("rejected") or [])

    # Also pull from archived plan payloads (last few weeks)
    history_names: List[str] = []
    for plan in _plans_from_history(user_id, limit_weeks=lookback_weeks):
        for m in plan.get("meals") or []:
            recipe = m.get("recipe") if isinstance(m.get("recipe"), dict) else {}
            name = (recipe.get("name") or m.get("name") or "").strip()
            if name:
                history_names.append(name)

    # Merge rolling memory + history, prefer newest
    from_memory: List[str] = []
    for week in reversed(recent_served):
        for m in week.get("meals") or []:
            n = (m.get("name") or "").strip()
            if n:
                from_memory.append(n)

    recent_names: List[str] = []
    seen_fp: Set[str] = set()
    for n in list(reversed(from_memory)) + history_names:
        fp = meal_fingerprint(n)
        if not fp or fp in seen_fp:
            continue
        seen_fp.add(fp)
        recent_names.append(n)
        if len(recent_names) >= max_recent_names:
            break

    rejected_names: List[str] = []
    reject_reasons: List[str] = []
    for r in reversed(rejected):
        n = (r.get("name") or "").strip()
        if not n:
            continue
        rejected_names.append(n)
        if r.get("reason"):
            reject_reasons.append(f"{n}: {r['reason']}")
        if len(rejected_names) >= max_rejected:
            break

    # Ingredient-level dislikes + substitutions (already in prefs)
    dislikes = [str(d) for d in (prefs.get("dislikes") or []) if d][:30]
    substitutions = prefs.get("substitutions") or {}
    sub_lines = [f"prefer {v} instead of {k}" for k, v in list(substitutions.items())[:12]]

    # Soft "family" cues from recent names (dal, taco, omelette…) to encourage rotation
    family_counts: Dict[str, int] = {}
    family_keys = (
        "dal", "curry", "taco", "burrito", "omelette", "oats", "salad", "soup",
        "stir", "pasta", "rice", "bowl", "wrap", "toast", "smoothie", "paneer",
        "chicken", "tofu", "salmon", "lentil", "quinoa", "idli", "dosa", "chilaquiles",
    )
    for n in recent_names:
        low = n.lower()
        for f in family_keys:
            if f in low:
                family_counts[f] = family_counts.get(f, 0) + 1
    overused = [f for f, c in sorted(family_counts.items(), key=lambda x: -x[1]) if c >= 3][:8]

    variety_seed = int(memory.get("variety_seed") or 0)

    return {
        "recent_meal_names": recent_names,
        "rejected_meal_names": rejected_names,
        "reject_reason_lines": reject_reasons[:12],
        "ingredient_dislikes": dislikes,
        "substitution_cues": sub_lines,
        "overused_families": overused,
        "variety_seed": variety_seed,
        "lookback_weeks": lookback_weeks,
        "summary": (
            f"{len(recent_names)} recent dishes · {len(rejected_names)} rejected · "
            f"variety_seed={variety_seed}"
        ),
    }


def format_brief_for_prompt(brief: Dict[str, Any]) -> str:
    """Tiny dietitian-style brief — fits in the user prompt without year-long dumps."""
    lines = [
        "DIETITIAN MEMORY (behave like a real RD who remembers this patient):",
        f"- Variety seed: {brief.get('variety_seed', 0)} — invent a FRESH weekly rotation; do not echo prior weeks.",
    ]
    recent = brief.get("recent_meal_names") or []
    if recent:
        lines.append(
            "- Do NOT repeat or near-duplicate these recent dishes "
            f"(last ~{brief.get('lookback_weeks', 4)} weeks): "
            + "; ".join(recent[:28])
        )
    rejected = brief.get("rejected_meal_names") or []
    if rejected:
        lines.append(
            "- Patient rejected / swapped these away — avoid similar names & templates: "
            + "; ".join(rejected[:20])
        )
    reasons = brief.get("reject_reason_lines") or []
    if reasons:
        lines.append("- Reject reasons: " + " | ".join(reasons[:8]))
    overused = brief.get("overused_families") or []
    if overused:
        lines.append(
            "- Rotate away from overused dish families this week: " + ", ".join(overused)
        )
    subs = brief.get("substitution_cues") or []
    if subs:
        lines.append("- Ingredient preferences: " + "; ".join(subs))
    lines.append(
        "- Aim for novelty within their cuisine/diet: new proteins, cooking methods, "
        "and dish structures vs the last month — not the same plan with renamed titles."
    )
    return "\n".join(lines)


def is_too_similar(
    candidate: str,
    *,
    recent: List[str],
    rejected: List[str],
    threshold_recent: float = 0.55,
    threshold_rejected: float = 0.45,
) -> Tuple[bool, str]:
    for r in rejected:
        if similarity(candidate, r) >= threshold_rejected:
            return True, f"similar_to_rejected:{r}"
    for r in recent:
        if similarity(candidate, r) >= threshold_recent:
            return True, f"similar_to_recent:{r}"
    # Exact / fingerprint collision
    cfp = meal_fingerprint(candidate)
    for r in rejected + recent:
        if meal_fingerprint(r) == cfp and cfp:
            return True, f"fingerprint:{r}"
    return False, ""


def filter_ai_meals_against_memory(
    meals: List[Dict[str, Any]],
    brief: Dict[str, Any],
    *,
    replace_fn=None,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Post-OpenAI gate: if a generated meal is too close to recent/rejected,
    optionally replace via replace_fn(meal) -> new meal dict, else keep a flag.
    """
    recent = list(brief.get("recent_meal_names") or [])
    rejected = list(brief.get("rejected_meal_names") or [])
    out: List[Dict[str, Any]] = []
    replaced = 0
    flagged = 0
    week_names: List[str] = []

    for m in meals:
        recipe = m.get("recipe") if isinstance(m.get("recipe"), dict) else {}
        name = (recipe.get("name") or m.get("name") or "").strip()
        bad, why = is_too_similar(name, recent=recent + week_names, rejected=rejected)
        # Also avoid duplicates inside the same generated week
        if not bad:
            for wn in week_names:
                if similarity(name, wn) >= 0.7:
                    bad, why = True, f"within_week:{wn}"
                    break

        item = deepcopy(m)
        if bad:
            if replace_fn is not None:
                try:
                    alt = replace_fn(item)
                    if alt:
                        item = alt
                        replaced += 1
                        new_recipe = item.get("recipe") if isinstance(item.get("recipe"), dict) else {}
                        name = (new_recipe.get("name") or item.get("name") or name).strip()
                    else:
                        flagged += 1
                        item["dietitian_flag"] = why
                except Exception:
                    flagged += 1
                    item["dietitian_flag"] = why
            else:
                flagged += 1
                item["dietitian_flag"] = why

        if name:
            week_names.append(name)
        out.append(item)

    meta = {
        "replaced": replaced,
        "flagged": flagged,
        "checked": len(meals),
        "brief_summary": brief.get("summary"),
    }
    return out, meta
