import 'package:dio/dio.dart';

import '../../core/constants/api_constants.dart';
import '../../core/network/dio_client.dart';
import '../models/diet_plan_model.dart';

Options get _aiPlanOptions => Options(
      sendTimeout: const Duration(milliseconds: ApiConstants.aiPlanConnectionTimeout),
      receiveTimeout: const Duration(milliseconds: ApiConstants.aiPlanReceiveTimeout),
    );

class DietPlanHistoryResponse {
  final List<Map<String, dynamic>> plans;
  final int total;
  final String? improvementHint;

  DietPlanHistoryResponse({
    required this.plans,
    required this.total,
    this.improvementHint,
  });
}

class DietPlanRepository {
  final DioClient _dioClient;

  DietPlanRepository(this._dioClient);

  Future<DietPlan> getCurrentDietPlan() async {
    try {
      final response = await _dioClient.dio.get(ApiConstants.currentDietPlan);
      return DietPlan.fromJson(Map<String, dynamic>.from(response.data as Map));
    } catch (e) {
      throw Exception('Failed to fetch current diet plan: $e');
    }
  }

  Future<DietPlanHistoryResponse> getDietPlanHistory() async {
    try {
      final response = await _dioClient.dio.get(ApiConstants.dietPlanHistory);
      final data = Map<String, dynamic>.from(response.data as Map);
      final plans = (data['plans'] as List<dynamic>? ?? [])
          .map((e) => Map<String, dynamic>.from(e as Map))
          .toList();
      return DietPlanHistoryResponse(
        plans: plans,
        total: data['total'] as int? ?? plans.length,
        improvementHint: data['improvement_hint'] as String?,
      );
    } catch (e) {
      throw Exception('Failed to fetch diet plan history: $e');
    }
  }

  Future<Map<String, dynamic>> getSchedule() async {
    final response = await _dioClient.dio.get(ApiConstants.dietPlanSchedule);
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<DietPlan> generateWeeklyPlan({bool nextWeek = false}) async {
    final path = nextWeek ? ApiConstants.dietPlanWeeklyNext : ApiConstants.dietPlanWeeklyGenerate;
    final response = await _dioClient.dio.post(path, options: _aiPlanOptions);
    return DietPlan.fromJson(Map<String, dynamic>.from(response.data as Map));
  }

  Future<DietPlan> generateDietPlan({
    required int durationDays,
    required List<String> goals,
    required int targetCalories,
    required Map<String, int> macroTargets,
  }) async {
    try {
      // Prefer fixed Mon–Sun weekly generation for production cadence
      return await generateWeeklyPlan(nextWeek: false);
    } catch (e) {
      throw Exception('Failed to generate diet plan: $e');
    }
  }

  Future<List<MealPlan>> getMealsForDay(int day) async {
    try {
      final dietPlan = await getCurrentDietPlan();
      return dietPlan.meals.where((meal) => meal.day == day).toList();
    } catch (e) {
      throw Exception('Failed to fetch meals for day: $e');
    }
  }

  Future<Recipe> getRecipeById(int recipeId) async {
    try {
      final response = await _dioClient.dio.get(
        '${ApiConstants.apiV1}/recipes/$recipeId',
      );
      final data = response.data;
      return Recipe.fromJson(
        data is Map<String, dynamic> ? data : Map<String, dynamic>.from(data as Map),
      );
    } catch (e) {
      // Fall back to recipe embedded in the current plan (AI / professional ids).
      try {
        final plan = await getCurrentDietPlan();
        for (final meal in plan.meals) {
          if (meal.recipeId == recipeId && meal.recipe != null) {
            return meal.recipe!;
          }
        }
      } catch (_) {}
      throw Exception('Failed to fetch recipe: $e');
    }
  }

  Future<DietPlan> dislikeMeal({
    required int day,
    required String mealType,
    String? reason,
  }) async {
    try {
      final response = await _dioClient.dio.post(
        '${ApiConstants.apiV1}/diet-plans/dislike-meal',
        data: {
          'day': day,
          'meal_type': mealType,
          if (reason != null) 'reason': reason,
          'add_to_dislikes': true,
        },
      );
      return DietPlan.fromJson(response.data);
    } catch (e) {
      throw Exception('Failed to swap meal: $e');
    }
  }

  /// Log meal done / skipped → updates adherence and nutrition learning.
  Future<Map<String, dynamic>> logMealAdherence({
    required int day,
    required String mealType,
    required String status, // done | skipped
    String? recipeName,
    String? date,
  }) async {
    final response = await _dioClient.dio.post(
      ApiConstants.mealAdherence,
      data: {
        'day': day,
        'meal_type': mealType,
        'status': status,
        if (recipeName != null) 'recipe_name': recipeName,
        if (date != null) 'date': date,
      },
    );
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, String>> getMealAdherenceStatuses({String? date}) async {
    final response = await _dioClient.dio.get(
      ApiConstants.mealAdherence,
      queryParameters: {
        if (date != null) 'date': date,
      },
    );
    final data = Map<String, dynamic>.from(response.data as Map);
    final logs = (data['logs'] as List? ?? []).whereType<Map>();
    final out = <String, String>{};
    for (final e in logs) {
      final mt = (e['meal_type'] ?? '').toString().toLowerCase();
      final st = (e['status'] ?? '').toString().toLowerCase();
      if (mt.isNotEmpty && (st == 'done' || st == 'skipped')) {
        out[mt] = st;
      }
    }
    return out;
  }

  Future<Map<String, dynamic>> getPreferences() async {
    final response = await _dioClient.dio.get(
      '${ApiConstants.apiV1}/diet-plans/preferences',
    );
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> updatePreferences({
    required String dietaryPreference,
    required List<String> cuisinePreferences,
    required List<String> dislikes,
    bool regeneratePlan = true,
  }) async {
    // Progressive regen returns first day quickly — keep timeout moderate
    final response = await _dioClient.dio.put(
      '${ApiConstants.apiV1}/diet-plans/preferences',
      data: {
        'dietary_preference': dietaryPreference,
        'cuisine_preferences': cuisinePreferences,
        'dislikes': dislikes,
        'regenerate_plan': regeneratePlan,
      },
      options: Options(
        sendTimeout: const Duration(seconds: 60),
        receiveTimeout: const Duration(seconds: 60),
      ),
    );
    return Map<String, dynamic>.from(response.data as Map);
  }

  Future<Map<String, dynamic>> getRegenStatus() async {
    final response = await _dioClient.dio.get(ApiConstants.dietPlanRegenStatus);
    return Map<String, dynamic>.from(response.data as Map);
  }
}
