"""
NutriAI Trainer Engine — production coaching programmer (not a toy catalog).

Design principles (elite-trainer behavior):
- Few high-density movements, not a bulk dump
- Start conservatively; progressive overload from daily check-ins
- Personalize from goals, sex, age, activity level, equipment, time, limitations, labs
- Safety-first modifications from lab context (BP, glucose/A1c, etc.)
- Daily accountability loop: prescribe → check in → adapt tomorrow
"""
from __future__ import annotations

import math
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from app.db.store import get_user_preferences, set_user_preferences
from app.services.goal_service import get_goals_for_user

# ---------------------------------------------------------------------------
# Curated high-density movement library
# ---------------------------------------------------------------------------

MOVEMENTS: List[Dict[str, Any]] = [
    # --- Strength (compound density) ---
    {
        "id": "goblet_squat",
        "name": "Goblet Squat",
        "pattern": "squat",
        "focus": "strength",
        "equipment": ["none", "dumbbells", "gym"],
        "level_min": 1,
        "contraindications": ["knee_pain", "acute_back_flare"],
        "coaching_cues": [
            "Feet about shoulder-width, toes slightly out",
            "Sit between the heels; keep chest tall",
            "Drive through mid-foot to stand",
        ],
        "progressions": [
            {"phase": 1, "prescription": "2×8", "tempo": "2-1-2", "rest_sec": 60},
            {"phase": 2, "prescription": "3×8", "tempo": "2-1-2", "rest_sec": 75},
            {"phase": 3, "prescription": "3×10", "tempo": "3-1-1", "rest_sec": 75},
            {"phase": 4, "prescription": "4×8", "tempo": "3-1-1", "rest_sec": 90},
        ],
        "why_templates": {
            "lose_weight": "Builds leg muscle while keeping impact low — supports calorie burn and insulin sensitivity",
            "build_muscle": "Primary lower-body builder you can load as you progress",
            "default": "Foundational lower-body strength for metabolism and daily function",
        },
    },
    {
        "id": "hip_hinge_rdl",
        "name": "Hip-Hinge RDL (bodyweight or DB)",
        "pattern": "hinge",
        "focus": "strength",
        "equipment": ["none", "dumbbells", "gym"],
        "level_min": 1,
        "contraindications": ["acute_back_flare"],
        "coaching_cues": [
            "Soft knees; push hips back like closing a car door",
            "Keep a long spine — feel hamstrings load",
            "Squeeze glutes to stand tall",
        ],
        "progressions": [
            {"phase": 1, "prescription": "2×8", "tempo": "3-1-2", "rest_sec": 60},
            {"phase": 2, "prescription": "3×8", "tempo": "3-1-2", "rest_sec": 75},
            {"phase": 3, "prescription": "3×10", "tempo": "3-1-1", "rest_sec": 75},
            {"phase": 4, "prescription": "4×8", "tempo": "3-1-1", "rest_sec": 90},
        ],
        "why_templates": {
            "lose_weight": "Posterior-chain work that raises daily energy burn without beating up joints",
            "build_muscle": "Hamstring/glute density move — high ROI for muscle",
            "default": "Protects the back by teaching a strong hip hinge",
        },
    },
    {
        "id": "pushup_progression",
        "name": "Push-Up Progression",
        "pattern": "horizontal_push",
        "focus": "strength",
        "equipment": ["none", "dumbbells", "gym"],
        "level_min": 1,
        "contraindications": ["shoulder_pain", "wrist_pain"],
        "coaching_cues": [
            "Body in one line from head to heels (or knees)",
            "Lower with control; elbows ~45° from torso",
            "Press the floor away without shrugging",
        ],
        "progressions": [
            {"phase": 1, "prescription": "2×6–8 (incline or knee)", "tempo": "2-1-2", "rest_sec": 60},
            {"phase": 2, "prescription": "3×8", "tempo": "2-1-2", "rest_sec": 75},
            {"phase": 3, "prescription": "3×10", "tempo": "3-1-1", "rest_sec": 75},
            {"phase": 4, "prescription": "4×8–10", "tempo": "3-1-1", "rest_sec": 90},
        ],
        "why_templates": {
            "build_muscle": "Upper-body pressing density without machines",
            "default": "Core + chest + arms in one efficient pattern",
        },
    },
    {
        "id": "row_variation",
        "name": "Row Variation (band / DB / towel)",
        "pattern": "horizontal_pull",
        "focus": "strength",
        "equipment": ["none", "dumbbells", "gym"],
        "level_min": 1,
        "contraindications": ["shoulder_pain"],
        "coaching_cues": [
            "Pull elbows toward hips; squeeze shoulder blades",
            "Don’t shrug — keep neck long",
            "Pause briefly at the top",
        ],
        "progressions": [
            {"phase": 1, "prescription": "2×10", "tempo": "2-1-2", "rest_sec": 60},
            {"phase": 2, "prescription": "3×10", "tempo": "2-1-2", "rest_sec": 75},
            {"phase": 3, "prescription": "3×12", "tempo": "2-1-1", "rest_sec": 75},
            {"phase": 4, "prescription": "4×10", "tempo": "3-1-1", "rest_sec": 90},
        ],
        "why_templates": {
            "default": "Balances pressing work and supports posture under desk/lab lifestyle",
        },
    },
    {
        "id": "split_squat",
        "name": "Split Squat / Reverse Lunge",
        "pattern": "lunge",
        "focus": "strength",
        "equipment": ["none", "dumbbells", "gym"],
        "level_min": 2,
        "contraindications": ["knee_pain", "balance_issues"],
        "coaching_cues": [
            "Long stance; front knee tracks over mid-foot",
            "Descend until back knee gently approaches the floor",
            "Drive through front heel to stand",
        ],
        "progressions": [
            {"phase": 2, "prescription": "2×6/side", "tempo": "2-1-2", "rest_sec": 75},
            {"phase": 3, "prescription": "3×8/side", "tempo": "2-1-2", "rest_sec": 75},
            {"phase": 4, "prescription": "3×10/side", "tempo": "3-1-1", "rest_sec": 90},
        ],
        "why_templates": {
            "build_muscle": "Unilateral loading for balanced leg development",
            "lose_weight": "High metabolic cost with controlled joint stress",
            "default": "Single-leg strength that transfers to real walking/stairs",
        },
    },
    {
        "id": "dead_bug",
        "name": "Dead Bug",
        "pattern": "core",
        "focus": "strength",
        "equipment": ["none", "dumbbells", "gym"],
        "level_min": 1,
        "contraindications": [],
        "coaching_cues": [
            "Low back gently pressed into the floor",
            "Exhale as opposite arm/leg extend",
            "Move slow — quality over speed",
        ],
        "progressions": [
            {"phase": 1, "prescription": "2×6/side", "tempo": "2-1-2", "rest_sec": 45},
            {"phase": 2, "prescription": "3×8/side", "tempo": "2-1-2", "rest_sec": 45},
            {"phase": 3, "prescription": "3×10/side", "tempo": "3-1-2", "rest_sec": 45},
            {"phase": 4, "prescription": "3×12/side", "tempo": "3-1-2", "rest_sec": 45},
        ],
        "why_templates": {
            "default": "Trains deep core control that protects the spine under load",
        },
    },
    # --- Cardio / conditioning density ---
    {
        "id": "zone2_walk",
        "name": "Zone 2 Brisk Walk",
        "pattern": "cardio",
        "focus": "cardio",
        "equipment": ["none", "dumbbells", "gym"],
        "level_min": 1,
        "contraindications": [],
        "coaching_cues": [
            "Nose-breathing pace — you can talk in short sentences",
            "Tall posture; soft arm swing",
            "Finish feeling energized, not fried",
        ],
        "progressions": [
            {"phase": 1, "prescription": "12–15 min continuous", "tempo": "easy", "rest_sec": 0},
            {"phase": 2, "prescription": "18–22 min continuous", "tempo": "easy", "rest_sec": 0},
            {"phase": 3, "prescription": "25–30 min continuous", "tempo": "easy-moderate", "rest_sec": 0},
            {"phase": 4, "prescription": "30–40 min continuous", "tempo": "easy-moderate", "rest_sec": 0},
        ],
        "why_templates": {
            "lower_cholesterol": "Zone 2 supports lipid metabolism with low injury risk",
            "control_blood_sugar": "Steady cardio improves insulin sensitivity",
            "lose_weight": "Sustainable calorie burn you can recover from daily",
            "default": "Foundational aerobic base for heart and recovery",
        },
    },
    {
        "id": "incline_or_march",
        "name": "Incline Walk / March in Place",
        "pattern": "cardio",
        "focus": "cardio",
        "equipment": ["none", "dumbbells", "gym"],
        "level_min": 1,
        "contraindications": ["acute_knee_flare"],
        "coaching_cues": [
            "Keep intensity conversational",
            "If outdoors unavailable: high-knee march with arm drive",
        ],
        "progressions": [
            {"phase": 1, "prescription": "10 min", "tempo": "easy", "rest_sec": 0},
            {"phase": 2, "prescription": "15 min", "tempo": "easy", "rest_sec": 0},
            {"phase": 3, "prescription": "20 min", "tempo": "easy-moderate", "rest_sec": 0},
            {"phase": 4, "prescription": "25–30 min", "tempo": "moderate", "rest_sec": 0},
        ],
        "why_templates": {
            "default": "Indoor-friendly Zone 2 alternative that still hits aerobic density",
        },
    },
    {
        "id": "farmer_carry",
        "name": "Farmer Carry / Suitcase Carry",
        "pattern": "carry",
        "focus": "strength",
        "equipment": ["dumbbells", "gym"],
        "level_min": 2,
        "contraindications": ["acute_back_flare", "grip_injury"],
        "coaching_cues": [
            "Ribs stacked over pelvis; don’t lean",
            "Short, proud steps",
            "Breathe steadily — no breath holding",
        ],
        "progressions": [
            {"phase": 2, "prescription": "3×20–30 m", "tempo": "steady", "rest_sec": 60},
            {"phase": 3, "prescription": "4×30–40 m", "tempo": "steady", "rest_sec": 60},
            {"phase": 4, "prescription": "4×40–50 m", "tempo": "steady", "rest_sec": 75},
        ],
        "why_templates": {
            "build_muscle": "Full-body tension and grip — underrated muscle stimulus",
            "default": "Real-world strength that improves posture and core under load",
        },
    },
    # --- Mobility / recovery ---
    {
        "id": "world_greatest_stretch",
        "name": "World’s Greatest Stretch Flow",
        "pattern": "mobility",
        "focus": "mobility",
        "equipment": ["none", "dumbbells", "gym"],
        "level_min": 1,
        "contraindications": [],
        "coaching_cues": [
            "Move with breath; never force end range",
            "Hip opener + thoracic rotation — quality reps",
        ],
        "progressions": [
            {"phase": 1, "prescription": "2×4/side", "tempo": "slow", "rest_sec": 20},
            {"phase": 2, "prescription": "2×5/side", "tempo": "slow", "rest_sec": 20},
            {"phase": 3, "prescription": "3×5/side", "tempo": "slow", "rest_sec": 20},
            {"phase": 4, "prescription": "3×6/side", "tempo": "slow", "rest_sec": 20},
        ],
        "why_templates": {
            "default": "Opens hips and mid-back so strength work stays crisp and safe",
        },
    },
    {
        "id": "hip_flexor_couch",
        "name": "Hip Flexor + Glute Activation",
        "pattern": "mobility",
        "focus": "mobility",
        "equipment": ["none", "dumbbells", "gym"],
        "level_min": 1,
        "contraindications": [],
        "coaching_cues": [
            "Posterior pelvic tilt in the stretch — feel front of hip",
            "Follow with 8 gentle glute bridges",
        ],
        "progressions": [
            {"phase": 1, "prescription": "2×30s/side + 8 bridges", "tempo": "easy", "rest_sec": 15},
            {"phase": 2, "prescription": "2×40s/side + 10 bridges", "tempo": "easy", "rest_sec": 15},
            {"phase": 3, "prescription": "3×40s/side + 12 bridges", "tempo": "easy", "rest_sec": 15},
            {"phase": 4, "prescription": "3×45s/side + 12 bridges", "tempo": "easy", "rest_sec": 15},
        ],
        "why_templates": {
            "default": "Counters sitting — keeps hinges and walks pain-free",
        },
    },
    {
        "id": "breath_reset",
        "name": "90/90 Breathing Reset",
        "pattern": "recovery",
        "focus": "mobility",
        "equipment": ["none", "dumbbells", "gym"],
        "level_min": 1,
        "contraindications": [],
        "coaching_cues": [
            "Quiet nasal inhale; long soft exhale",
            "Feel ribs settle — nervous system downshift",
        ],
        "progressions": [
            {"phase": 1, "prescription": "5 cycles (≈3 min)", "tempo": "calm", "rest_sec": 0},
            {"phase": 2, "prescription": "6 cycles", "tempo": "calm", "rest_sec": 0},
            {"phase": 3, "prescription": "8 cycles", "tempo": "calm", "rest_sec": 0},
            {"phase": 4, "prescription": "8–10 cycles", "tempo": "calm", "rest_sec": 0},
        ],
        "why_templates": {
            "increase_energy": "Better recovery between hard days raises next-day readiness",
            "default": "Recovery tool so progression sticks without burnout",
        },
    },
]

_LIMITATION_ALIASES = {
    "knees": "knee_pain",
    "knee": "knee_pain",
    "knee_pain": "knee_pain",
    "back": "acute_back_flare",
    "low_back": "acute_back_flare",
    "back_pain": "acute_back_flare",
    "shoulders": "shoulder_pain",
    "shoulder": "shoulder_pain",
    "wrists": "wrist_pain",
    "wrist": "wrist_pain",
    "balance": "balance_issues",
    "none": None,
    "no": None,
}

_GOAL_FOCUS = {
    "lose_weight": ["cardio", "strength"],
    "build_muscle": ["strength", "strength", "mobility"],
    "lower_cholesterol": ["cardio", "strength", "mobility"],
    "control_blood_sugar": ["cardio", "strength"],
    "lower_blood_pressure": ["cardio", "mobility", "strength"],
    "increase_energy": ["mobility", "cardio", "strength"],
    "improve_gut_health": ["mobility", "cardio"],
    "athletic_performance": ["strength", "cardio"],
}


def _age_from_dob(dob: Optional[str]) -> Optional[int]:
    if not dob:
        return None
    try:
        born = date.fromisoformat(str(dob)[:10])
        today = date.today()
        return today.year - born.year - ((today.month, today.day) < (born.month, born.day))
    except ValueError:
        return None


def _normalize_limitations(raw: Any) -> Set[str]:
    out: Set[str] = set()
    items = raw if isinstance(raw, list) else [raw]
    for item in items:
        if not item:
            continue
        key = str(item).strip().lower().replace(" ", "_")
        mapped = _LIMITATION_ALIASES.get(key, key)
        if mapped:
            out.add(mapped)
    return out


def _lab_safety_flags(lab_results: Optional[List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Conservative coaching flags from latest panels — not diagnosis."""
    flags = {
        "prefer_zone2": False,
        "avoid_hiit": False,
        "keep_isometric_light": False,
        "notes": [],
    }
    if not lab_results:
        return flags
    latest = sorted(lab_results, key=lambda r: str(r.get("test_date") or ""), reverse=True)[:1]
    tests = []
    for lab in latest:
        tests.extend((lab.get("results") or {}).get("tests") or [])
    for t in tests:
        name = str(t.get("name") or "").lower()
        try:
            val = float(t.get("value"))
        except (TypeError, ValueError):
            continue
        if ("a1c" in name or "hemoglobin a1c" in name) and val >= 6.5:
            flags["prefer_zone2"] = True
            flags["avoid_hiit"] = True
            flags["notes"].append("A1c context → prioritize Zone 2 and avoid all-out HIIT for now")
        if name.startswith("ldl") and "vldl" not in name and val >= 130:
            flags["prefer_zone2"] = True
            flags["notes"].append("LDL context → aerobic base + strength density")
        if "systolic" in name and val >= 140:
            flags["avoid_hiit"] = True
            flags["keep_isometric_light"] = True
            flags["notes"].append("BP context → conversational cardio; skip breath-hold strain")
        if ("glucose" in name or "fasting" in name) and val >= 126:
            flags["prefer_zone2"] = True
            flags["notes"].append("Glucose context → steady aerobic work after meals when possible")
    return flags


def build_trainer_profile(
    user: Dict[str, Any],
    prefs: Dict[str, Any],
    goals: List[Dict[str, Any]],
    lab_results: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    setup = dict(prefs.get("trainer_setup") or {})
    age = _age_from_dob(prefs.get("date_of_birth") or user.get("date_of_birth"))
    sex = (prefs.get("sex") or user.get("sex") or "").lower() or None
    activity = (prefs.get("activity_level") or "moderate").lower()
    equipment = (setup.get("equipment") or "none").lower()
    if equipment not in ("none", "dumbbells", "gym"):
        equipment = "none"
    minutes = int(setup.get("minutes_available") or 20)
    minutes = 10 if minutes < 10 else 45 if minutes > 45 else minutes
    experience = (setup.get("experience") or "beginner").lower()
    if experience not in ("beginner", "intermediate", "advanced"):
        experience = "beginner"
    limitations = _normalize_limitations(setup.get("limitations") or [])
    primary = (goals[0].get("goal_type") if goals else None) or "increase_energy"
    safety = _lab_safety_flags(lab_results)

    # Starting phase: beginners always 1; age 55+ or sedentary soft-start
    phase = int(prefs.get("trainer_phase") or 0)
    if phase < 1:
        phase = 1
        if experience == "intermediate":
            phase = 2
        if experience == "advanced" and age and age < 50 and activity in ("active", "very_active"):
            phase = 2
        if age and age >= 55:
            phase = 1
        if activity == "sedentary":
            phase = 1
    phase = max(1, min(4, phase))

    return {
        "sex": sex,
        "age": age,
        "activity_level": activity,
        "equipment": equipment,
        "minutes_available": minutes,
        "experience": experience,
        "limitations": sorted(limitations),
        "primary_goal": primary,
        "goal_labels": [str(g.get("label") or g.get("goal_type")) for g in goals[:3]],
        "phase": phase,
        "setup_complete": bool(setup.get("complete")),
        "safety": safety,
        "program_day": int(prefs.get("trainer_program_day") or 1),
        "adherence_streak": int(prefs.get("trainer_streak") or 0),
    }


def _pick_progression(movement: Dict[str, Any], phase: int) -> Dict[str, Any]:
    progs = movement.get("progressions") or []
    eligible = [p for p in progs if int(p.get("phase") or 1) <= phase]
    if not eligible:
        eligible = progs[:1]
    return deepcopy(eligible[-1]) if eligible else {"prescription": "2×8", "tempo": "controlled", "rest_sec": 60}


def _why_line(movement: Dict[str, Any], primary_goal: str, safety_notes: List[str]) -> str:
    templates = movement.get("why_templates") or {}
    base = templates.get(primary_goal) or templates.get("default") or "Selected for today’s coaching focus"
    if safety_notes and movement.get("focus") == "cardio":
        return f"{base}. {safety_notes[0]}"
    return base


def _filter_movements(
    *,
    equipment: str,
    limitations: Set[str],
    phase: int,
    focus: Optional[str] = None,
) -> List[Dict[str, Any]]:
    out = []
    for m in MOVEMENTS:
        if equipment not in (m.get("equipment") or []):
            continue
        if int(m.get("level_min") or 1) > phase + 1:
            continue
        contra = set(m.get("contraindications") or [])
        if contra & limitations:
            continue
        if focus and m.get("focus") != focus:
            continue
        out.append(m)
    return out


def _session_template(program_day: int, primary_goal: str, safety: Dict[str, Any]) -> List[str]:
    """
    Weekly wave (repeats): strength / cardio+mobility / strength / easy / strength / cardio / recovery
    High-density, not random.
    """
    day = ((max(1, program_day) - 1) % 7) + 1
    prefer_cardio = bool(safety.get("prefer_zone2")) or primary_goal in (
        "lower_cholesterol",
        "control_blood_sugar",
        "lower_blood_pressure",
        "lose_weight",
    )
    if day in (1, 3, 5):
        return ["mobility", "strength", "strength", "strength", "mobility"]
    if day in (2, 6):
        if prefer_cardio:
            return ["mobility", "cardio", "strength", "mobility"]
        return ["mobility", "strength", "cardio", "mobility"]
    # day 4 & 7 — recovery density
    return ["mobility", "mobility", "cardio", "mobility"]


def _fit_to_minutes(blocks: List[Dict[str, Any]], minutes: int) -> List[Dict[str, Any]]:
    """Trim to time budget while keeping warm-up + at least 2 working pieces."""
    if minutes <= 12:
        keep_focus = {"mobility", "cardio", "strength"}
        slim = []
        for b in blocks:
            if b["focus"] in keep_focus and len(slim) < 3:
                slim.append(b)
        return slim or blocks[:3]
    if minutes <= 20:
        return blocks[:4]
    return blocks[:5]


def generate_daily_session(
    *,
    profile: Dict[str, Any],
    session_date: Optional[date] = None,
) -> Dict[str, Any]:
    session_date = session_date or date.today()
    phase = int(profile["phase"])
    equipment = profile["equipment"]
    limitations = set(profile.get("limitations") or [])
    minutes = int(profile["minutes_available"])
    primary = profile["primary_goal"]
    safety = profile.get("safety") or {}
    program_day = int(profile.get("program_day") or 1)

    focus_order = _session_template(program_day, primary, safety)
    used: Set[str] = set()
    blocks: List[Dict[str, Any]] = []

    for focus in focus_order:
        candidates = _filter_movements(
            equipment=equipment,
            limitations=limitations,
            phase=phase,
            focus=focus,
        )
        # Prefer unused patterns
        candidates = [c for c in candidates if c["id"] not in used] or candidates
        if not candidates:
            continue
        # Slight preference: cardio → zone2_walk when safety asks
        if focus == "cardio" and safety.get("prefer_zone2"):
            preferred = [c for c in candidates if c["id"] in ("zone2_walk", "incline_or_march")]
            candidates = preferred or candidates
        # Rotate by program day for variety without chaos
        pick = candidates[(program_day + len(blocks)) % len(candidates)]
        used.add(pick["id"])
        prog = _pick_progression(pick, phase)
        blocks.append(
            {
                "movement_id": pick["id"],
                "name": pick["name"],
                "focus": pick["focus"],
                "pattern": pick["pattern"],
                "prescription": prog.get("prescription"),
                "tempo": prog.get("tempo"),
                "rest_sec": prog.get("rest_sec"),
                "cues": list(pick.get("coaching_cues") or [])[:3],
                "why_for_you": _why_line(pick, primary, list(safety.get("notes") or [])),
            }
        )

    blocks = _fit_to_minutes(blocks, minutes)

    title = {
        1: "Strength density",
        2: "Aerobic + support",
        3: "Strength density",
        4: "Easy recovery",
        5: "Strength density",
        6: "Conditioning",
        7: "Recovery & reset",
    }.get(((program_day - 1) % 7) + 1, "Today’s session")

    intent = (
        f"Phase {phase} · ~{minutes} min · {equipment} equipment · "
        f"programmed for {profile.get('goal_labels') and profile['goal_labels'][0] or primary}"
    )
    if profile.get("age"):
        intent += f" · age {profile['age']}"
    if safety.get("notes"):
        intent += " · lab-aware intensity"

    return {
        "date": session_date.isoformat(),
        "title": title,
        "intent": intent,
        "phase": phase,
        "program_day": program_day,
        "estimated_minutes": minutes,
        "blocks": blocks,
        "coach_note": _coach_note(profile, safety, phase),
        "check_in": None,
        "safety_notes": list(safety.get("notes") or []),
    }


def _coach_note(profile: Dict[str, Any], safety: Dict[str, Any], phase: int) -> str:
    streak = int(profile.get("adherence_streak") or 0)
    if phase == 1:
        base = "We start easy on purpose — crisp form beats heroic fatigue. Finish with 1–2 reps in reserve."
    elif phase == 2:
        base = "Solid base. Add a little density today; stop if form breaks."
    elif phase == 3:
        base = "Progressive overload week — same moves, slightly harder prescriptions."
    else:
        base = "Peak density for this block. Own the tempo; quality still wins."
    if streak >= 5:
        base += f" You’re on a {streak}-day completion streak — that’s how real adaptation happens."
    elif streak == 0:
        base += " Today’s check-in after the session teaches me how hard tomorrow should be."
    if safety.get("avoid_hiit"):
        base += " Intensity stays conversational given your lab context."
    return base


def _apply_checkin_adaptation(prefs: Dict[str, Any], status: str) -> Dict[str, Any]:
    """Update phase / program day / streak from Done | partial | skipped."""
    phase = int(prefs.get("trainer_phase") or 1)
    program_day = int(prefs.get("trainer_program_day") or 1)
    streak = int(prefs.get("trainer_streak") or 0)
    done_count = int(prefs.get("trainer_done_count") or 0)
    skip_streak = int(prefs.get("trainer_skip_streak") or 0)

    status = status.lower().strip()
    if status == "done":
        streak += 1
        skip_streak = 0
        done_count += 1
        program_day += 1
        # Advance phase every ~10 completed sessions, capped at 4
        if done_count >= phase * 10 and phase < 4:
            phase += 1
    elif status == "partial":
        streak = 0
        skip_streak = 0
        program_day += 1
        # Hold phase; slight deload signal stored
        prefs["trainer_deload_hint"] = True
    else:  # skipped
        streak = 0
        skip_streak += 1
        # Don’t advance program day aggressively; repeat easier stimulus
        if skip_streak >= 2 and phase > 1:
            phase -= 1
        prefs["trainer_deload_hint"] = True

    prefs["trainer_phase"] = phase
    prefs["trainer_program_day"] = program_day
    prefs["trainer_streak"] = streak
    prefs["trainer_done_count"] = done_count
    prefs["trainer_skip_streak"] = skip_streak
    return prefs


def get_or_create_today_session(
    user: Dict[str, Any],
    *,
    lab_results: Optional[List[Dict[str, Any]]] = None,
    force_new: bool = False,
) -> Dict[str, Any]:
    user_id = int(user["id"])
    prefs = get_user_preferences(user_id)
    goals = get_goals_for_user(user_id, user) or []
    profile = build_trainer_profile(user, prefs, goals, lab_results)
    today = date.today().isoformat()

    next_step = compute_trainer_next_step(user, prefs)

    cached = prefs.get("trainer_today_session")
    if (
        not force_new
        and isinstance(cached, dict)
        and cached.get("date") == today
        and cached.get("blocks")
    ):
        return {
            "profile": profile,
            "session": cached,
            "setup_complete": profile["setup_complete"],
            "next_step": next_step,
        }

    if not profile["setup_complete"]:
        return {
            "profile": profile,
            "session": None,
            "setup_complete": False,
            "next_step": next_step,
            "message": "Complete a 30-second training setup so I can coach you properly.",
        }

    session = generate_daily_session(profile=profile)
    prefs["trainer_today_session"] = session
    set_user_preferences(user_id, prefs)
    return {
        "profile": profile,
        "session": session,
        "setup_complete": True,
        "next_step": next_step,
    }


def save_trainer_setup(user_id: int, setup: Dict[str, Any]) -> Dict[str, Any]:
    prefs = get_user_preferences(user_id)
    clean = {
        "equipment": (setup.get("equipment") or "none").lower(),
        "minutes_available": int(setup.get("minutes_available") or 20),
        "experience": (setup.get("experience") or "beginner").lower(),
        "limitations": list(setup.get("limitations") or []),
        "complete": True,
        "completed_at": datetime.now(timezone.utc).isoformat(),
    }
    if clean["equipment"] not in ("none", "dumbbells", "gym"):
        clean["equipment"] = "none"
    if clean["experience"] not in ("beginner", "intermediate", "advanced"):
        clean["experience"] = "beginner"
    prefs["trainer_setup"] = clean
    # Soft reset phase on first setup only
    if not prefs.get("trainer_phase"):
        prefs["trainer_phase"] = 1
        prefs["trainer_program_day"] = 1
        prefs["trainer_streak"] = 0
        prefs["trainer_done_count"] = 0
    # Force regenerate today’s session with new constraints
    prefs.pop("trainer_today_session", None)
    set_user_preferences(user_id, prefs)
    return clean


def check_in_today(
    user: Dict[str, Any],
    *,
    status: str,
    notes: Optional[str] = None,
    lab_results: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    if status not in ("done", "partial", "skipped"):
        raise ValueError("status must be done|partial|skipped")
    user_id = int(user["id"])
    prefs = get_user_preferences(user_id)
    today = date.today().isoformat()
    session = prefs.get("trainer_today_session")
    if not isinstance(session, dict) or session.get("date") != today:
        built = get_or_create_today_session(user, lab_results=lab_results)
        session = built.get("session") or {}
        prefs = get_user_preferences(user_id)

    check = {
        "status": status,
        "notes": notes,
        "at": datetime.now(timezone.utc).isoformat(),
    }
    session = {**session, "check_in": check}
    prefs["trainer_today_session"] = session

    history = list(prefs.get("trainer_checkins") or [])
    history.append({"date": today, **check, "phase": prefs.get("trainer_phase"), "program_day": prefs.get("trainer_program_day")})
    prefs["trainer_checkins"] = history[-120:]
    prefs = _apply_checkin_adaptation(prefs, status)
    set_user_preferences(user_id, prefs)

    # Preview tomorrow’s intent without writing it yet
    goals = get_goals_for_user(user_id, user) or []
    profile = build_trainer_profile(user, prefs, goals, lab_results)
    tomorrow_preview = generate_daily_session(profile=profile)

    messages = {
        "done": "Logged complete. Tomorrow progresses from this — that’s how elite coaching compounds.",
        "partial": "Logged partial. I’ll keep tomorrow honest (not harder) so consistency stays.",
        "skipped": "Logged skipped. No guilt — I’ll ease density so the next win is easy to take.",
    }
    return {
        "ok": True,
        "message": messages[status],
        "session": session,
        "profile": profile,
        "tomorrow_preview_title": tomorrow_preview.get("title"),
        "streak": profile.get("adherence_streak"),
        "phase": profile.get("phase"),
    }


def compute_trainer_next_step(user: Dict[str, Any], prefs: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """
    Soft next-step nudges:
    - One-time trainer setup if incomplete
    - Every ~12 days (10–15 window) suggest progression / setup review
    """
    user_id = int(user["id"])
    prefs = prefs if prefs is not None else get_user_preferences(user_id)
    setup = dict(prefs.get("trainer_setup") or {})

    if not setup.get("complete"):
        return {
            "kind": "setup",
            "title": "Set up your Trainer",
            "body": "30 seconds — equipment, time available, and any limits. Then you get a real daily session.",
            "cta": "Open Trainer",
            "priority": "high",
            "days_due": 0,
        }

    program_day = int(prefs.get("trainer_program_day") or 1)
    phase = int(prefs.get("trainer_phase") or 1)
    history = list(prefs.get("trainer_checkins") or [])
    done_recent = sum(1 for h in history[-15:] if h.get("status") == "done")
    last_nudge_day = int(prefs.get("trainer_next_step_at_day") or 0)

    # Nudge every 12 program days (within 10–15 day coaching cadence)
    due = program_day >= 12 and (program_day - last_nudge_day) >= 12
    if not due:
        return None

    if done_recent >= 8 and phase < 4:
        return {
            "kind": "progress_phase",
            "title": "Ready for the next coaching step?",
            "body": (
                f"You’ve been consistent on Phase {phase} for ~{program_day} days. "
                "Tell me in Trainer if you want more volume — or keep building the habit."
            ),
            "cta": "Review Trainer",
            "priority": "medium",
            "days_due": program_day,
            "suggested_phase": min(4, phase + 1),
        }

    minutes = int(setup.get("minutes_available") or 20)
    return {
        "kind": "review_setup",
        "title": "Check your training setup",
        "body": (
            f"It’s been ~{program_day} days. Still {minutes} minutes with "
            f"{setup.get('equipment') or 'bodyweight'}? Update anytime so sessions stay honest."
        ),
        "cta": "Update setup",
        "priority": "low",
        "days_due": program_day,
    }


def acknowledge_trainer_next_step(user_id: int) -> None:
    prefs = get_user_preferences(user_id)
    prefs["trainer_next_step_at_day"] = int(prefs.get("trainer_program_day") or 1)
    prefs["trainer_next_step_ack_at"] = datetime.now(timezone.utc).isoformat()
    set_user_preferences(user_id, prefs)


def trainer_progress(user: Dict[str, Any], days: int = 28) -> Dict[str, Any]:
    prefs = get_user_preferences(user_id := int(user["id"]))
    history = list(prefs.get("trainer_checkins") or [])
    cutoff = (date.today() - timedelta(days=max(1, days) - 1)).isoformat()
    recent = [h for h in history if str(h.get("date") or "") >= cutoff]
    by_day = {}
    for h in recent:
        d = str(h.get("date") or "")[:10]
        by_day[d] = h.get("status")
    chart = []
    for i in range(max(1, days)):
        d = (date.today() - timedelta(days=max(1, days) - 1 - i)).isoformat()
        st = by_day.get(d)
        val = 1.0 if st == "done" else 0.5 if st == "partial" else 0.0 if st == "skipped" else None
        if val is not None:
            chart.append({"date": d, "value": val, "status": st})

    done_n = sum(1 for h in recent if h.get("status") == "done")
    partial_n = sum(1 for h in recent if h.get("status") == "partial")
    skipped_n = sum(1 for h in recent if h.get("status") == "skipped")
    goals = get_goals_for_user(user_id, user) or []
    profile = build_trainer_profile(user, prefs, goals, None)
    next_step = compute_trainer_next_step(user, prefs)

    adherence = 0.0
    logged = done_n + partial_n + skipped_n
    if logged:
        adherence = round(100.0 * (done_n + 0.5 * partial_n) / logged, 1)

    return {
        "profile": profile,
        "chart": chart,
        "stats": {
            "done": done_n,
            "partial": partial_n,
            "skipped": skipped_n,
            "adherence_percent": adherence,
            "streak": profile.get("adherence_streak"),
            "phase": profile.get("phase"),
            "program_day": profile.get("program_day"),
        },
        "next_step": next_step,
        "story": (
            f"Phase {profile.get('phase')} coaching · {done_n} sessions completed in the last {days} days. "
            f"Adherence ≈ {adherence:.0f}%. Consistency beats intensity — this is what management-grade engagement looks like."
            if logged
            else "Complete today’s session and check in — your adherence graph starts with the first Done."
        ),
    }
