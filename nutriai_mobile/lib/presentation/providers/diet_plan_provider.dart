import 'package:flutter_riverpod/flutter_riverpod.dart';
import '../../core/network/dio_client.dart';
import '../../data/models/diet_plan_model.dart';
import '../../data/repositories/diet_plan_repository.dart';

final dietPlanRepositoryProvider = Provider<DietPlanRepository>((ref) {
  final dioClient = ref.watch(dioClientProvider);
  return DietPlanRepository(dioClient);
});

final currentDietPlanProvider = FutureProvider<DietPlan?>((ref) async {
  final repository = ref.watch(dietPlanRepositoryProvider);
  try {
    return await repository.getCurrentDietPlan();
  } catch (e) {
    return null;
  }
});

final dietPlanHistoryProvider = FutureProvider<DietPlanHistoryResponse?>((ref) async {
  final repository = ref.watch(dietPlanRepositoryProvider);
  try {
    return await repository.getDietPlanHistory();
  } catch (e) {
    return null;
  }
});

final dietPlanScheduleProvider = FutureProvider<Map<String, dynamic>?>((ref) async {
  final repository = ref.watch(dietPlanRepositoryProvider);
  try {
    return await repository.getSchedule();
  } catch (e) {
    return null;
  }
});

final dailyMealsProvider = FutureProvider.family<List<MealPlan>, int>((ref, day) async {
  final repository = ref.watch(dietPlanRepositoryProvider);
  try {
    return await repository.getMealsForDay(day);
  } catch (e) {
    return [];
  }
});

final recipeDetailProvider = FutureProvider.family<Recipe?, int>((ref, recipeId) async {
  final repository = ref.watch(dietPlanRepositoryProvider);
  try {
    return await repository.getRecipeById(recipeId);
  } catch (e) {
    return null;
  }
});

class DietPlanState {
  final DietPlan? currentPlan;
  final DietPlanHistoryResponse? history;
  final Map<String, dynamic>? schedule;
  final bool isLoading;
  final String? error;
  final int selectedDay;
  final String? regenStatus; // idle | running | done | error
  final String? regenMessage;
  final List<String> pendingDates;
  final List<String> readyDates;

  DietPlanState({
    this.currentPlan,
    this.history,
    this.schedule,
    this.isLoading = false,
    this.error,
    this.selectedDay = 1,
    this.regenStatus,
    this.regenMessage,
    this.pendingDates = const [],
    this.readyDates = const [],
  });

  bool get isRegenerating => regenStatus == 'running';

  DietPlanState copyWith({
    DietPlan? currentPlan,
    DietPlanHistoryResponse? history,
    Map<String, dynamic>? schedule,
    bool? isLoading,
    Object? error = _unset,
    int? selectedDay,
    bool clearPlan = false,
    Object? regenStatus = _unset,
    Object? regenMessage = _unset,
    List<String>? pendingDates,
    List<String>? readyDates,
  }) {
    return DietPlanState(
      currentPlan: clearPlan ? null : (currentPlan ?? this.currentPlan),
      history: history ?? this.history,
      schedule: schedule ?? this.schedule,
      isLoading: isLoading ?? this.isLoading,
      error: identical(error, _unset) ? this.error : error as String?,
      selectedDay: selectedDay ?? this.selectedDay,
      regenStatus: identical(regenStatus, _unset)
          ? this.regenStatus
          : regenStatus as String?,
      regenMessage: identical(regenMessage, _unset)
          ? this.regenMessage
          : regenMessage as String?,
      pendingDates: pendingDates ?? this.pendingDates,
      readyDates: readyDates ?? this.readyDates,
    );
  }
}

const Object _unset = Object();

class DietPlanNotifier extends StateNotifier<DietPlanState> {
  final DietPlanRepository _repository;

  DietPlanNotifier(this._repository) : super(DietPlanState());

  Future<void> loadCurrentDietPlan() async {
    state = state.copyWith(isLoading: true, error: null);
    try {
      final plan = await _repository.getCurrentDietPlan();
      state = state.copyWith(currentPlan: plan, isLoading: false, error: null);
    } catch (e) {
      state = state.copyWith(
        error: 'Failed to load diet plan',
        isLoading: false,
      );
    }
  }

  Future<void> loadHistory() async {
    try {
      final history = await _repository.getDietPlanHistory();
      state = state.copyWith(history: history);
    } catch (e) {
      state = state.copyWith(error: 'Failed to load history');
    }
  }

  Future<void> loadSchedule() async {
    try {
      final schedule = await _repository.getSchedule();
      state = state.copyWith(schedule: schedule);
    } catch (_) {}
  }

  Future<void> generateWeekly({bool nextWeek = false}) async {
    state = state.copyWith(isLoading: true, error: null);
    try {
      final plan = await _repository.generateWeeklyPlan(nextWeek: nextWeek);
      final schedule = await _repository.getSchedule();
      state = state.copyWith(
        currentPlan: plan,
        schedule: schedule,
        isLoading: false,
        error: null,
      );
    } catch (e) {
      final msg = e.toString();
      final soft = msg.contains('coaching profile') || msg.contains('unlock meal');
      state = state.copyWith(
        error: soft
            ? 'Finish your coaching profile to unlock meal plans.'
            : 'Failed to generate weekly plan',
        isLoading: false,
      );
    }
  }

  Future<void> generateNewPlan({
    required int durationDays,
    required List<String> goals,
    required int targetCalories,
    required Map<String, int> macroTargets,
  }) async {
    await generateWeekly(nextWeek: false);
  }

  void selectDay(int day) {
    state = state.copyWith(selectedDay: day);
  }

  Future<void> dislikeMeal({
    required int day,
    required String mealType,
    String? reason,
  }) async {
    state = state.copyWith(isLoading: true, error: null);
    try {
      final plan = await _repository.dislikeMeal(
        day: day,
        mealType: mealType,
        reason: reason,
      );
      state = state.copyWith(currentPlan: plan, isLoading: false);
    } catch (e) {
      state = state.copyWith(
        error: 'Failed to swap meal',
        isLoading: false,
      );
      rethrow;
    }
  }

  Future<Map<String, dynamic>> logMealAdherence({
    required int day,
    required String mealType,
    required String status,
    String? recipeName,
    String? date,
  }) {
    return _repository.logMealAdherence(
      day: day,
      mealType: mealType,
      status: status,
      recipeName: recipeName,
      date: date,
    );
  }

  Future<Map<String, String>> getMealAdherenceStatuses({String? date}) {
    return _repository.getMealAdherenceStatuses(date: date);
  }

  Future<void> updatePreferences({
    required String dietaryPreference,
    required List<String> cuisinePreferences,
    required List<String> dislikes,
    bool regeneratePlan = true,
  }) async {
    state = state.copyWith(isLoading: true, error: null);
    try {
      final data = await _repository.updatePreferences(
        dietaryPreference: dietaryPreference,
        cuisinePreferences: cuisinePreferences,
        dislikes: dislikes,
        regeneratePlan: regeneratePlan,
      );
      final planJson = data['plan'];
      final job = data['regen_job'] is Map
          ? Map<String, dynamic>.from(data['regen_job'] as Map)
          : <String, dynamic>{};
      if (planJson is Map) {
        state = state.copyWith(
          currentPlan: DietPlan.fromJson(Map<String, dynamic>.from(planJson)),
          isLoading: false,
          regenStatus: job['status']?.toString() ?? 'done',
          regenMessage: job['message']?.toString() ??
              'First day ready — updating the rest in the background…',
          pendingDates: (job['pending_dates'] as List? ?? [])
              .map((e) => e.toString())
              .toList(),
          readyDates: (job['ready_dates'] as List? ?? [])
              .map((e) => e.toString())
              .toList(),
        );
      } else {
        await loadCurrentDietPlan();
      }
      if (state.regenStatus == 'running') {
        // Fire-and-forget poll so Plan updates day-by-day
        // ignore: unawaited_futures
        pollRegenUntilDone();
      }
    } catch (e) {
      state = state.copyWith(
        error: 'Failed to update preferences',
        isLoading: false,
      );
      rethrow;
    }
  }

  Future<void> pollRegenUntilDone({int maxAttempts = 40}) async {
    for (var i = 0; i < maxAttempts; i++) {
      await Future<void>.delayed(const Duration(seconds: 2));
      try {
        final data = await _repository.getRegenStatus();
        final status = data['status']?.toString() ?? 'idle';
        final planJson = data['plan'];
        state = state.copyWith(
          currentPlan: planJson is Map
              ? DietPlan.fromJson(Map<String, dynamic>.from(planJson))
              : state.currentPlan,
          regenStatus: status,
          regenMessage: data['message']?.toString(),
          pendingDates: (data['pending_dates'] as List? ?? [])
              .map((e) => e.toString())
              .toList(),
          readyDates: (data['ready_dates'] as List? ?? [])
              .map((e) => e.toString())
              .toList(),
        );
        if (status != 'running') return;
      } catch (_) {
        // Keep trying briefly
      }
    }
  }

  bool isDatePending(String date) {
    final d = date.length >= 10 ? date.substring(0, 10) : date;
    return state.pendingDates.contains(d);
  }
}

final dietPlanNotifierProvider =
    StateNotifierProvider<DietPlanNotifier, DietPlanState>((ref) {
  final repository = ref.watch(dietPlanRepositoryProvider);
  return DietPlanNotifier(repository);
});
