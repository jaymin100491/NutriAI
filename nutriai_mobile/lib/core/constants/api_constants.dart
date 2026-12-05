import '../../core/config/app_config.dart';

class ApiConstants {
  static String get baseUrl => AppConfig.apiBaseUrl;

  static const String apiV1 = '/api/v1';

  static String get oktaAuthorize => '$apiV1/auth/okta/authorize';
  static String get oktaCallback => '$apiV1/auth/okta/callback';
  static String get login => '$apiV1/auth/login';
  static String get signup => '$apiV1/auth/signup';
  static String get refresh => '$apiV1/auth/refresh';
  static String get authMe => '$apiV1/auth/me';

  static const String profile = '$apiV1/users/profile';
  static const String me = '$apiV1/users/me';

  static const String labResults = '$apiV1/lab-results';
  static const String labResultsSync = '$apiV1/lab-results/sync';
  static const String labResultsImportFromPortal = '$apiV1/lab-results/import-from-portal';
  static const String labResultsPaste = '$apiV1/lab-results/paste';
  static const String labResultsUploadPdf = '$apiV1/lab-results/upload-pdf';
  static const String labResultsPlanJobStatus = '$apiV1/lab-results/plan-job-status';
  static const String labResultsTrends = '$apiV1/lab-results/trends';
  static const String latestLabResult = '$apiV1/lab-results/latest';
  static const String sampleLabOrder = '$apiV1/lab-results/sample-lab-order';
  static const String dietPlanPreferences = '$apiV1/diet-plans/preferences';
  static const String dietProfileStatus = '$apiV1/diet-plans/profile-status';

  static const String currentDietPlan = '$apiV1/diet-plans/current';
  static const String generateDietPlan = '$apiV1/diet-plans/generate';
  static const String dietPlanSchedule = '$apiV1/diet-plans/schedule';
  static const String dietPlanWeeklyGenerate = '$apiV1/diet-plans/weekly/generate';
  static const String dietPlanWeeklyNext = '$apiV1/diet-plans/weekly/next';
  static const String dietPlanHistory = '$apiV1/diet-plans/history';
  static const String dietPlanRegenStatus = '$apiV1/diet-plans/regen-status';

  static const String activityCatalog = '$apiV1/activity/catalog';
  static const String activityTargets = '$apiV1/activity/targets';
  static const String activityLog = '$apiV1/activity/log';
  static const String activityProgress = '$apiV1/activity/progress';
  static const String trainerToday = '$apiV1/activity/trainer/today';
  static const String trainerSetup = '$apiV1/activity/trainer/setup';
  static const String trainerCheckIn = '$apiV1/activity/trainer/check-in';
  static const String trainerProgress = '$apiV1/activity/trainer/progress';
  static const String trainerNextStepAck = '$apiV1/activity/trainer/next-step/ack';
  static const String trainerOptions = '$apiV1/activity/trainer/options';

  static const String adminUsers = '$apiV1/admin/users';
  static const String adminStats = '$apiV1/admin/stats';
  static const String adminCohort = '$apiV1/admin/cohort';
  static const String adminCohortSeed = '$apiV1/admin/cohort/seed';

  static const String recipes = '$apiV1/recipes';

  static const String dailyTracking = '$apiV1/tracking/daily';
  static const String mealAdherence = '$apiV1/tracking/meal-adherence';
  static const String progress = '$apiV1/tracking/progress';

  static const String goals = '$apiV1/goals';
  static const String goalPriorities = '$apiV1/goals/priorities';
  static const String goalsDerive = '$apiV1/goals/derive';

  static const String chat = '$apiV1/chat';
  static const String chatHistory = '$apiV1/chat/history';

  /// Flutter web often ignores per-request Dio timeouts; keep the default
  /// high enough for OpenAI week generation on free Render (can be 1–3 min).
  static const int connectionTimeout = 180000;
  static const int receiveTimeout = 180000;

  /// Free Render cold starts can take 30–90s; auth uses these longer budgets.
  static const int authConnectionTimeout = 180000;
  static const int authReceiveTimeout = 180000;
  static const int authMaxAttempts = 5;
  static const int authRetryDelayMs = 6000;

  /// OpenAI week generation on free Render often exceeds 45s.
  static const int aiPlanConnectionTimeout = 180000;
  static const int aiPlanReceiveTimeout = 180000;
}
