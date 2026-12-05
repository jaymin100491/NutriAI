"""
Self-improving Dietitian Playbook — the "script" that teaches OpenAI how to
coach like a world-class RD, and updates itself from real patient outcomes.

Architecture:
- SAFE_BASELINE: immutable clinical/product rules (never auto-edited)
- LEARNABLE directives: weighted coaching tips that rise/fall from keep/swap/skip
- Segmented by dietary|primary_cuisine|goal so Indian-vegan ≠ American-omnivore
- Auto-synthesis: repeated rejects become new candidate directives
- Caps + floors so learning cannot erase safety or invent medical claims

Wellness education only — not medical diagnosis or treatment.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.db.database import SessionLocal
from app.db.models import DietitianPlaybookRecord

logger = logging.getLogger("nutriai.dietitian_playbook")

# ---------------------------------------------------------------------------
# Immutable baseline — Labcorp-grade trust; never mutated by learning
# ---------------------------------------------------------------------------

SAFE_BASELINE_RULES: List[str] = [
    "Wellness education and coaching only — never diagnose, prescribe, or claim to treat disease.",
    "Respect dietary preference as a hard constraint (vegan / vegetarian / pescatarian / custom).",
    "Prefer requested cuisines with authentic technique, spices, and grocery-realistic ingredients.",
    "Use compact patient memory (recent + rejected dishes) — never require a year of full plans.",
    "No near-duplicate weeks: change proteins, methods, and dish structures, not just titles.",
    "Home-cookable meals with real quantities and concrete cook steps (4–8 steps).",
    "Calorie and macro targets are coaching targets, not medical prescriptions.",
    "When labs are present, gently tilt food choices (fiber, sodium awareness, glycemic steadiness) without alarmist language.",
]

JSON_CONTRACT = """
Return ONLY valid JSON:
{
  "rationale": "2-3 sentences explaining the plan like an RD handoff note",
  "playbook_applied": ["short ids of coaching directives you leaned on"],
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
        {"item": "black beans", "quantity": "1", "unit": "cup", "notes": "drained"}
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
Each meal MUST include 5–10 ingredients with real quantities/units AND 4–8 concrete cook steps.
""".strip()

# Seed learnable directives (global + will clone into segments)
_SEED_DIRECTIVES: List[Dict[str, Any]] = [
    {
        "id": "protein_rotation",
        "text": "Rotate primary proteins across the week (legumes, dairy/alt, eggs/alt, fish/poultry if allowed) — avoid the same protein 3+ days.",
        "weight": 1.0,
        "tags": ["variety", "protein"],
    },
    {
        "id": "method_rotation",
        "text": "Vary cooking methods (sauté, simmer, roast, grill, steam, pressure-cook) so the week feels different even within one cuisine.",
        "weight": 1.0,
        "tags": ["variety", "method"],
    },
    {
        "id": "prep_honesty",
        "text": "Keep weeknight dinners ≤35 minutes active cook time; save longer techniques for weekends.",
        "weight": 0.9,
        "tags": ["adherence", "time"],
    },
    {
        "id": "fiber_first",
        "text": "Anchor most plates with vegetables + legumes/whole grains for satiety and cardiometabolic-friendly patterns.",
        "weight": 0.95,
        "tags": ["labs", "fiber"],
    },
    {
        "id": "flavor_authenticity",
        "text": "Use cuisine-true spice pastes, aromatics, and finishing touches (tadka, salsa verde, za'atar, gochujang, etc.) — not generic 'seasoned protein bowls'.",
        "weight": 1.1,
        "tags": ["cuisine", "quality"],
    },
    {
        "id": "snack_substance",
        "text": "Snacks should be intentional (protein + fiber), not candy-bar substitutes or vague trail mix every day.",
        "weight": 0.85,
        "tags": ["snack", "adherence"],
    },
    {
        "id": "reject_memory",
        "text": "Treat rejected/swapped/skipped dish names as hard negatives — invent structurally different meals.",
        "weight": 1.2,
        "tags": ["memory", "safety"],
    },
    {
        "id": "batch_friendly",
        "text": "Include 2–3 meals that batch well (dal, chili, grain bowls) for busy patients without making the whole week leftovers.",
        "weight": 0.8,
        "tags": ["adherence", "lifestyle"],
    },
]

_LR = 0.08
_MIN_W = 0.25
_MAX_W = 2.5
_TOP_N = 8
_MAX_DIRECTIVES = 40


def playbook_segment(
    *,
    dietary: str,
    cuisine_prefs: Optional[List[str]] = None,
    primary_goal: Optional[str] = None,
) -> str:
    diet = re.sub(r"[^a-z0-9_]+", "_", (dietary or "omnivore").lower())[:40]
    cuisine = "mixed"
    if cuisine_prefs:
        cuisine = re.sub(r"[^a-z0-9_]+", "_", str(cuisine_prefs[0]).lower())[:30]
    goal = re.sub(r"[^a-z0-9_]+", "_", (primary_goal or "general").lower())[:40]
    return f"{diet}|{cuisine}|{goal}"


def _default_payload() -> Dict[str, Any]:
    return {
        "version": 1,
        "directives": [dict(d) for d in _SEED_DIRECTIVES],
        "outcome_counts": {"keep": 0, "swap": 0, "skip": 0, "done": 0},
        "auto_rules_created": 0,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def get_playbook(segment: str) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        row = (
            db.query(DietitianPlaybookRecord)
            .filter(DietitianPlaybookRecord.segment == segment)
            .first()
        )
        if not row:
            # Clone global if present, else seed
            global_row = (
                db.query(DietitianPlaybookRecord)
                .filter(DietitianPlaybookRecord.segment == "global")
                .first()
            )
            payload = dict(global_row.payload) if global_row and global_row.payload else _default_payload()
            payload = {
                **_default_payload(),
                **payload,
                "directives": list(payload.get("directives") or _SEED_DIRECTIVES),
            }
            row = DietitianPlaybookRecord(segment=segment, payload=payload)
            db.add(row)
            db.commit()
            db.refresh(row)
        return dict(row.payload or _default_payload())
    except Exception as e:
        logger.warning("get_playbook failed: %s", e)
        return _default_payload()
    finally:
        db.close()


def _save_playbook(segment: str, payload: Dict[str, Any]) -> None:
    payload = dict(payload)
    payload["updated_at"] = datetime.now(timezone.utc).isoformat()
    # Cap directive list
    dirs = list(payload.get("directives") or [])
    dirs.sort(key=lambda d: float(d.get("weight") or 0), reverse=True)
    payload["directives"] = dirs[:_MAX_DIRECTIVES]
    db = SessionLocal()
    try:
        row = (
            db.query(DietitianPlaybookRecord)
            .filter(DietitianPlaybookRecord.segment == segment)
            .first()
        )
        if not row:
            row = DietitianPlaybookRecord(segment=segment, payload=payload)
            db.add(row)
        else:
            row.payload = payload
        db.commit()
    except Exception as e:
        db.rollback()
        logger.warning("save_playbook failed: %s", e)
    finally:
        db.close()


def ensure_global_playbook() -> Dict[str, Any]:
    return get_playbook("global")


def top_directives(payload: Dict[str, Any], n: int = _TOP_N) -> List[Dict[str, Any]]:
    dirs = list(payload.get("directives") or [])
    dirs.sort(key=lambda d: float(d.get("weight") or 0), reverse=True)
    # Always include reject_memory if present
    out = dirs[:n]
    ids = {d.get("id") for d in out}
    for d in dirs:
        if d.get("id") == "reject_memory" and "reject_memory" not in ids:
            out.append(d)
            break
    return out


def assemble_system_prompt(
    *,
    dietary: str,
    cuisine_prefs: Optional[List[str]] = None,
    primary_goal: Optional[str] = None,
    lab_summary: Optional[str] = None,
) -> Tuple[str, Dict[str, Any]]:
    """
    Dynamic system script = SAFE_BASELINE + top learned directives for segment.
    Returns (prompt_text, meta).
    """
    ensure_global_playbook()
    segment = playbook_segment(
        dietary=dietary,
        cuisine_prefs=cuisine_prefs,
        primary_goal=primary_goal,
    )
    payload = get_playbook(segment)
    # Blend: average weights with global for cold-start stability
    global_payload = get_playbook("global")
    blended = _blend_directives(payload, global_payload)
    top = top_directives({"directives": blended}, n=_TOP_N)

    lines = [
        "You are NutriAI's world-class virtual dietitian for a production Labcorp-adjacent coaching app.",
        "Write plans with the continuity, authenticity, and judgment of an elite RD — not a generic meal chatbot.",
        "",
        "SAFE BASELINE (immutable):",
    ]
    for r in SAFE_BASELINE_RULES:
        lines.append(f"- {r}")

    lines.append("")
    lines.append("LIVING PLAYBOOK (auto-learned from patient keep/swap/skip outcomes — follow the strongest tips):")
    for d in top:
        w = float(d.get("weight") or 1)
        lines.append(f"- [{d.get('id')}|w={w:.2f}] {d.get('text')}")

    if lab_summary:
        lines.append("")
        lines.append(f"Lab coaching context (gentle, non-diagnostic): {lab_summary[:500]}")

    lines.append("")
    lines.append(JSON_CONTRACT)

    meta = {
        "segment": segment,
        "directives_used": [d.get("id") for d in top],
        "playbook_version": payload.get("version"),
        "outcome_counts": payload.get("outcome_counts"),
    }
    return "\n".join(lines), meta


def _blend_directives(
    segment_payload: Dict[str, Any],
    global_payload: Dict[str, Any],
) -> List[Dict[str, Any]]:
    by_id: Dict[str, Dict[str, Any]] = {}
    for d in global_payload.get("directives") or []:
        by_id[str(d.get("id"))] = dict(d)
    for d in segment_payload.get("directives") or []:
        did = str(d.get("id"))
        if did in by_id:
            # Prefer segment weight if it has more evidence
            g = by_id[did]
            sw = float(d.get("weight") or 1)
            gw = float(g.get("weight") or 1)
            blended = dict(d)
            blended["weight"] = round(0.65 * sw + 0.35 * gw, 3)
            by_id[did] = blended
        else:
            by_id[did] = dict(d)
    return list(by_id.values())


def _clamp_w(w: float) -> float:
    return max(_MIN_W, min(_MAX_W, w))


def record_playbook_outcome(
    *,
    dietary: str,
    cuisine_prefs: Optional[List[str]] = None,
    primary_goal: Optional[str] = None,
    outcome: str,
    meal_name: Optional[str] = None,
    reason: Optional[str] = None,
    directive_ids: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """
    Online learning:
    - done/keep → boost active (or top) directives slightly
    - swap/skip → demote them; synthesize avoid-rule from meal name tokens
    """
    outcome = (outcome or "").lower().strip()
    if outcome not in ("keep", "done", "swap", "skip", "reject"):
        return {}

    segment = playbook_segment(
        dietary=dietary,
        cuisine_prefs=cuisine_prefs,
        primary_goal=primary_goal,
    )
    payload = get_playbook(segment)
    counts = dict(payload.get("outcome_counts") or {})
    key = "done" if outcome == "keep" else ("swap" if outcome == "reject" else outcome)
    counts[key] = int(counts.get(key) or 0) + 1
    payload["outcome_counts"] = counts

    dirs = [dict(d) for d in (payload.get("directives") or _SEED_DIRECTIVES)]
    active = set(directive_ids or [])
    # If none provided, nudge the top-weighted set
    if not active:
        active = {d.get("id") for d in top_directives({"directives": dirs}, n=5)}

    delta = _LR if outcome in ("keep", "done") else -_LR
    for d in dirs:
        if d.get("id") in active:
            d["weight"] = round(_clamp_w(float(d.get("weight") or 1) + delta), 3)
            d["last_outcome"] = outcome
            d["updated_at"] = datetime.now(timezone.utc).isoformat()

    # Auto-synthesize avoid directive from reject patterns
    if outcome in ("swap", "skip", "reject") and meal_name:
        new_rule = _maybe_synthesize_avoid_rule(dirs, meal_name, reason)
        if new_rule:
            dirs.append(new_rule)
            payload["auto_rules_created"] = int(payload.get("auto_rules_created") or 0) + 1

    payload["directives"] = dirs
    payload["version"] = int(payload.get("version") or 1) + 1
    _save_playbook(segment, payload)

    # Soft-update global with smaller LR
    g = get_playbook("global")
    g_dirs = [dict(d) for d in (g.get("directives") or _SEED_DIRECTIVES)]
    g_delta = delta * 0.35
    for d in g_dirs:
        if d.get("id") in active:
            d["weight"] = round(_clamp_w(float(d.get("weight") or 1) + g_delta), 3)
    g["directives"] = g_dirs
    g_counts = dict(g.get("outcome_counts") or {})
    g_counts[key] = int(g_counts.get(key) or 0) + 1
    g["outcome_counts"] = g_counts
    _save_playbook("global", g)

    return {"segment": segment, "outcome": outcome, "version": payload["version"]}


def _maybe_synthesize_avoid_rule(
    dirs: List[Dict[str, Any]],
    meal_name: str,
    reason: Optional[str],
) -> Optional[Dict[str, Any]]:
    """
    From 'Spinach Paneer Scramble' → directive to avoid similar scramble/paneer breakfasts
    if not already present. Conservative wording only.
    """
    tokens = [
        t
        for t in re.findall(r"[a-z0-9]+", (meal_name or "").lower())
        if len(t) > 3
        and t
        not in {
            "with", "and", "fresh", "bowl", "style", "homemade", "healthy", "classic",
        }
    ][:3]
    if len(tokens) < 2:
        return None
    rid = "auto_avoid_" + "_".join(tokens)[:48]
    if any(d.get("id") == rid for d in dirs):
        # Reinforce existing
        for d in dirs:
            if d.get("id") == rid:
                d["weight"] = round(_clamp_w(float(d.get("weight") or 1) + _LR), 3)
                d["hits"] = int(d.get("hits") or 0) + 1
        return None

    why = f" ({reason})" if reason else ""
    text = (
        f"Patients often reject dishes like '{meal_name}'{why}. "
        f"Avoid near-duplicates featuring {' / '.join(tokens)}; invent a different structure."
    )
    return {
        "id": rid,
        "text": text,
        "weight": 1.15,
        "tags": ["auto", "avoid", "memory"],
        "source": "auto_synthesize",
        "hits": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }


def playbook_stats(segment: Optional[str] = None) -> Dict[str, Any]:
    db = SessionLocal()
    try:
        q = db.query(DietitianPlaybookRecord)
        if segment:
            q = q.filter(DietitianPlaybookRecord.segment == segment)
        rows = q.all()
        return {
            "segments": len(rows),
            "items": [
                {
                    "segment": r.segment,
                    "version": (r.payload or {}).get("version"),
                    "directives": len((r.payload or {}).get("directives") or []),
                    "outcomes": (r.payload or {}).get("outcome_counts"),
                    "auto_rules": (r.payload or {}).get("auto_rules_created"),
                }
                for r in rows[:50]
            ],
        }
    except Exception:
        return {"segments": 0, "items": []}
    finally:
        db.close()
