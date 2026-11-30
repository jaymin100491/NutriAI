import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:google_fonts/google_fonts.dart';
import '../../../core/constants/api_constants.dart';
import '../../../core/network/dio_client.dart';
import '../../../core/theme/app_theme.dart';
import '../../widgets/craft/craft.dart';

class ActivityScreen extends ConsumerStatefulWidget {
  const ActivityScreen({super.key});

  @override
  ConsumerState<ActivityScreen> createState() => _ActivityScreenState();
}

class _ActivityScreenState extends ConsumerState<ActivityScreen> {
  Map<String, dynamic>? _targets;
  Map<String, dynamic>? _progress;
  bool _loading = true;
  String? _error;
  final _logControllers = <String, TextEditingController>{};

  @override
  void initState() {
    super.initState();
    Future.microtask(_load);
  }

  @override
  void dispose() {
    for (final c in _logControllers.values) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final dio = ref.read(dioClientProvider).dio;
      final targets = await dio.get(ApiConstants.activityTargets);
      final progress = await dio.get(ApiConstants.activityProgress);
      if (!mounted) return;
      setState(() {
        _targets = Map<String, dynamic>.from(targets.data as Map);
        _progress = Map<String, dynamic>.from(progress.data as Map);
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = 'Could not load activity. Pull to retry.';
      });
    }
  }

  Future<void> _toggleActivity(String id, bool selected) async {
    final current = List<String>.from((_targets?['selected_ids'] as List?) ?? []);
    if (selected) {
      if (!current.contains(id) && current.length < 4) current.add(id);
    } else {
      current.remove(id);
    }
    try {
      final dio = ref.read(dioClientProvider).dio;
      final res = await dio.put(
        ApiConstants.activityTargets,
        data: {'selected_ids': current},
      );
      if (!mounted) return;
      setState(() => _targets = Map<String, dynamic>.from(res.data as Map));
      await _load();
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Could not update activity targets')),
      );
    }
  }

  Future<void> _log(String activityId, String unit) async {
    final controller = _logControllers.putIfAbsent(activityId, TextEditingController.new);
    final raw = controller.text.trim();
    final value = double.tryParse(raw);
    if (value == null || value <= 0) {
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Enter $unit to log')),
      );
      return;
    }
    try {
      final dio = ref.read(dioClientProvider).dio;
      await dio.post(
        ApiConstants.activityLog,
        data: {'activity_id': activityId, 'value': value},
      );
      controller.clear();
      await _load();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Logged — graph updated')),
      );
    } catch (_) {
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Could not log activity')),
      );
    }
  }

  IconData _iconFor(String? name) {
    switch (name) {
      case 'fitness_center':
        return Icons.fitness_center_rounded;
      case 'favorite':
        return Icons.favorite_outline_rounded;
      case 'self_improvement':
        return Icons.self_improvement_rounded;
      default:
        return Icons.directions_walk_rounded;
    }
  }

  @override
  Widget build(BuildContext context) {
    final catalog = (_targets?['catalog'] as List? ?? []).whereType<Map>().toList();
    final selected = List<String>.from((_targets?['selected_ids'] as List?) ?? []);
    final cards = (_progress?['cards'] as List? ?? []).whereType<Map>().toList();
    final chart = (_progress?['chart'] as List? ?? []).whereType<Map>().toList();
    final story = _progress?['story']?.toString() ?? '';

    return Scaffold(
      backgroundColor: AppTheme.backgroundColor,
      appBar: AppBar(
        title: Text(
          'Activity',
          style: GoogleFonts.plusJakartaSans(fontWeight: FontWeight.w800, fontSize: 22),
        ),
        actions: [
          IconButton(icon: const Icon(Icons.refresh_rounded), onPressed: _load),
        ],
      ),
      body: _loading
          ? const Center(child: CircularProgressIndicator(strokeWidth: 2))
          : _error != null
              ? CraftErrorState(message: _error!, onRetry: _load)
              : RefreshIndicator(
                  onRefresh: _load,
                  child: ListView(
                    padding: const EdgeInsets.fromLTRB(16, 8, 16, 32),
                    children: [
                      TrustBanner(
                        verified: true,
                        title: 'Move with your nutrition plan',
                        subtitle:
                            'Pick what you’ll track. Log sessions. See target vs result — a clear story for engagement and outcomes.',
                        sources: const ['you decide targets', 'graphs use only what you log'],
                      ).craftIn(),
                      const SizedBox(height: 18),
                      CraftSectionHeader(
                        title: 'Choose activities',
                        subtitle: 'Select up to 4 focuses for this week',
                      ).craftIn(delayMs: 40),
                      const SizedBox(height: 10),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: catalog.map((a) {
                          final id = a['id']?.toString() ?? '';
                          final on = selected.contains(id);
                          return FilterChip(
                            selected: on,
                            label: Text(a['label']?.toString() ?? id),
                            avatar: Icon(_iconFor(a['icon']?.toString()), size: 16),
                            onSelected: (v) => _toggleActivity(id, v),
                          );
                        }).toList(),
                      ).craftIn(delayMs: 60),
                      const SizedBox(height: 22),
                      CraftSectionHeader(
                        title: 'This week vs target',
                        subtitle: story,
                      ).craftIn(delayMs: 80),
                      const SizedBox(height: 12),
                      ...cards.asMap().entries.map((e) {
                        final c = e.value;
                        final id = c['id']?.toString() ?? '';
                        final pct = (c['percent'] as num?)?.toDouble() ?? 0;
                        final controller =
                            _logControllers.putIfAbsent(id, TextEditingController.new);
                        return Container(
                          margin: const EdgeInsets.only(bottom: 12),
                          padding: const EdgeInsets.all(16),
                          decoration: BoxDecoration(
                            color: Colors.white,
                            borderRadius: BorderRadius.circular(18),
                            border: Border.all(color: AppTheme.borderSubtle),
                          ),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Row(
                                children: [
                                  Icon(_iconFor(c['icon']?.toString()), color: AppTheme.primaryColor),
                                  const SizedBox(width: 8),
                                  Expanded(
                                    child: Text(
                                      c['label']?.toString() ?? id,
                                      style: GoogleFonts.plusJakartaSans(
                                        fontWeight: FontWeight.w800,
                                        fontSize: 16,
                                      ),
                                    ),
                                  ),
                                  Text(
                                    '${c['this_week']} / ${c['weekly_target']} ${c['unit']}',
                                    style: GoogleFonts.plusJakartaSans(
                                      fontWeight: FontWeight.w700,
                                      color: AppTheme.primaryColor,
                                      fontSize: 13,
                                    ),
                                  ),
                                ],
                              ),
                              const SizedBox(height: 8),
                              Text(
                                c['why']?.toString() ?? '',
                                style: GoogleFonts.plusJakartaSans(
                                  fontSize: 12.5,
                                  color: AppTheme.textSecondaryColor,
                                  height: 1.35,
                                ),
                              ),
                              const SizedBox(height: 10),
                              ClipRRect(
                                borderRadius: BorderRadius.circular(8),
                                child: LinearProgressIndicator(
                                  value: (pct / 100).clamp(0.0, 1.0),
                                  minHeight: 8,
                                  backgroundColor: AppTheme.chipBg,
                                  color: (c['on_track'] == true)
                                      ? AppTheme.successColor
                                      : AppTheme.primaryColor,
                                ),
                              ),
                              const SizedBox(height: 12),
                              Row(
                                children: [
                                  Expanded(
                                    child: TextField(
                                      controller: controller,
                                      keyboardType: TextInputType.number,
                                      decoration: InputDecoration(
                                        hintText: 'Log ${c['unit']}',
                                        isDense: true,
                                        border: OutlineInputBorder(
                                          borderRadius: BorderRadius.circular(12),
                                        ),
                                      ),
                                    ),
                                  ),
                                  const SizedBox(width: 8),
                                  FilledButton(
                                    onPressed: () => _log(id, c['unit']?.toString() ?? 'value'),
                                    child: const Text('Log'),
                                  ),
                                ],
                              ),
                            ],
                          ),
                        ).craftIn(delayMs: 100 + e.key * 40);
                      }),
                      const SizedBox(height: 8),
                      CraftSectionHeader(
                        title: 'Activity trend',
                        subtitle: 'What you logged over recent days',
                      ).craftIn(delayMs: 160),
                      const SizedBox(height: 12),
                      Container(
                        height: 220,
                        padding: const EdgeInsets.fromLTRB(12, 16, 16, 8),
                        decoration: BoxDecoration(
                          color: Colors.white,
                          borderRadius: BorderRadius.circular(18),
                          border: Border.all(color: AppTheme.borderSubtle),
                        ),
                        child: chart.length < 2
                            ? Center(
                                child: Text(
                                  'Log a few sessions to unlock your graph.',
                                  style: GoogleFonts.plusJakartaSans(
                                    color: AppTheme.textSecondaryColor,
                                  ),
                                ),
                              )
                            : LineChart(
                                LineChartData(
                                  gridData: const FlGridData(show: false),
                                  titlesData: const FlTitlesData(show: false),
                                  borderData: FlBorderData(show: false),
                                  lineBarsData: [
                                    LineChartBarData(
                                      spots: [
                                        for (var i = 0; i < chart.length; i++)
                                          FlSpot(
                                            i.toDouble(),
                                            (chart[i]['value'] as num?)?.toDouble() ?? 0,
                                          ),
                                      ],
                                      isCurved: true,
                                      color: AppTheme.primaryColor,
                                      barWidth: 3,
                                      dotData: const FlDotData(show: true),
                                      belowBarData: BarAreaData(
                                        show: true,
                                        color: AppTheme.primaryColor.withValues(alpha: 0.12),
                                      ),
                                    ),
                                  ],
                                ),
                              ),
                      ).craftIn(delayMs: 180),
                    ],
                  ),
                ),
    );
  }
}
