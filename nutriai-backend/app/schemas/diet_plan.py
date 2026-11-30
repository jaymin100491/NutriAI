from pydantic import BaseModel
from typing import List, Dict, Optional, Any
from datetime import date


class DietPlanRequest(BaseModel):
    goals: List[str] = []
    dietary_preference: str = "omnivore"
    allergies: List[str] = []
    duration_days: int = 7
    lab_result_id: Optional[int] = None
    target_calories: Optional[int] = None
    macro_targets: Optional[Dict[str, Any]] = None


class MealPlan(BaseModel):
    day: int
    date: str
    meal_type: str
    recipe_id: int
    recipe: Optional[Dict[str, Any]] = None
    why_for_you: Optional[str] = None
    regen_status: Optional[str] = "ready"
    adherence_locked: Optional[bool] = False
    locked: Optional[bool] = False
    preference_updated: Optional[bool] = False
    cuisine_focus: Optional[str] = None


class DietPlanResponse(BaseModel):
    id: int
    user_id: int
    title: str
    start_date: str
    end_date: str
    duration_days: int
    goals: List[str]
    target_calories: int
    macro_targets: Dict[str, Any]
    meals: List[MealPlan]
    shopping_list: Dict[str, List[Dict[str, str]]]
    ai_rationale: Optional[str] = None
    primary_goal: Optional[str] = None
    goal_details: Optional[List[Dict[str, Any]]] = None
    customization_count: Optional[int] = 0
    last_customization: Optional[str] = None
    week_start: Optional[str] = None
    week_end: Optional[str] = None
    plan_type: Optional[str] = None
    biometric_notes: Optional[List[str]] = None
    professional: Optional[bool] = None
    released_on: Optional[str] = None
    preference_patch: Optional[Dict[str, Any]] = None
    regen_job: Optional[Dict[str, Any]] = None
    dietary_preference: Optional[str] = None
    cuisine_rotation: Optional[List[str]] = None
    nutrition_engine: Optional[Dict[str, Any]] = None
    generation_source: Optional[str] = None

    class Config:
        from_attributes = True
        extra = "allow"

