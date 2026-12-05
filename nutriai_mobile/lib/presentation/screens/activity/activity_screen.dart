import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:google_fonts/google_fonts.dart';
import '../../../core/constants/api_constants.dart';
import '../../../core/network/dio_client.dart';
import '../../../core/theme/app_theme.dart';
import '../../widgets/craft/craft.dart';
import '../../widgets/profile_incomplete_banner.dart';

/// Production Trainer surface — daily high-density session + check-in + progression.
class ActivityScreen extends ConsumerStatefulWidget {
  const ActivityScreen({super.key});

  @override
  ConsumerState<ActivityScreen> createState() => _ActivityScreenState();
}

class _ActivityScreenState extends ConsumerState<ActivityScreen> {
  Map<String, dynamic>? _today;
  Map<String, dynamic>? _progress;
  Map<String, dynamic>? _options;
  bool _loading = true;
  String? _error;
  bool _saving = false;

  // Setup draft
  String _equipment = 'none';
  int _minutes = 20;
  String _experience = 'beginner';
  final Set<String> _limitations = {'none'};

  @override
  void initState() {
    super.initState();
    Future.microtask(_load);
  }

  Future<void> _load() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final dio = ref.read(dioClientProvider).dio;
      final today = await dio.get(ApiConstants.trainerToday);
      final progress = await dio.get(ApiConstants.trainerProgress);
      final options = await dio.get(ApiConstants.trainerOptions);
      if (!mounted) return;
      final todayMap = Map<String, dynamic>.from(today.data as Map);
      final profile = Map<String, dynamic>.from((todayMap['profile'] as Map?) ?? {});
      setState(() {
        _today = todayMap;
        _progress = Map<String, dynamic>.from(progress.data as Map);
        _options = Map<String, dynamic>.from(options.data as Map);
        _equipment = (profile['equipment'] ?? 'none').toString();
        _minutes = (profile['minutes_available'] as num?)?.toInt() ?? 20;
        _experience = (profile['experience'] ?? 'beginner').toString();
        final lim = ((profile['limitations'] as List?) ?? const [])
            .map((e) => e.toString())
            .toSet();
        _limitations
          ..clear()
          ..addAll(lim.isEmpty ? {'none'} : lim);
        _loading = false;
      });
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = 'Could not load your trainer. Pull to retry.';
      });
    }
  }

  Future<void> _saveSetup() async {
    setState(() => _saving = true);
    try {
      final dio = ref.read(dioClientProvider).dio;
      final lim = _limitations.contains('none')
          ? <String>[]
          : _limitations.where((e) => e != 'none').toList();
      final res = await dio.put(
        ApiConstants.trainerSetup,
        data: {
          'equipment': _equipment,
          'minutes_available': _minutes,
          'experience': _experience,
          'limitations': lim,
        },
      );
      if (!mounted) return;
      setState(() {
        _today = Map<String, dynamic>.from(res.data as Map);
        _saving = false;
      });
      await _load();
    } catch (_) {
      if (!mounted) return;
      setState(() => _saving = false);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Could not save training setup')),
      );
    }
  }

  Future<void> _checkIn(String status) async {
    setState(() => _saving = true);
    try {
      final dio = ref.read(dioClientProvider).dio;
      final res = await dio.post(
        ApiConstants.trainerCheckIn,
        data: {'status': status},
      );
      if (!mounted) return;
      final data = Map<String, dynamic>.from(res.data as Map);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(data['message']?.toString() ?? 'Logged')),
      );
      setState(() => _saving = false);
      await _load();
    } catch (_) {
      if (!mounted) return;
      setState(() => _saving = false);
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Could not save check-in')),
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final setupComplete = _today?['setup_complete'] == true;
    final session = _today?['session'] is Map
        ? Map<String, dynamic>.from(_today!['session'] as Map)
        : null;
    final profile = _today?['profile'] is Map
        ? Map<String, dynamic>.from(_today!['profile'] as Map)
        : <String, dynamic>{};
    final stats = _progress?['stats'] is Map
        ? Map<String, dynamic>.from(_progress!['stats'] as Map)
        : <String, dynamic>{};
    final chart = (_progress?['chart'] as List? ?? []).whereType<Map>().toList();
    final story = _progress?['story']?.toString() ?? '';
    final nextStep = (_today?['next_step'] is Map
            ? Map<String, dynamic>.from(_today!['next_step'] as Map)
            : null) ??
        (_progress?['next_step'] is Map
            ? Map<String, dynamic>.from(_progress!['next_step'] as Map)
            : null);

    return Scaffold(
      backgroundColor: AppTheme.backgroundColor,
      appBar: AppBar(
        title: Text(
          'Trainer',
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
                    padding: const EdgeInsets.fromLTRB(16, 8, 16, 36),
                    children: [
                      TrustBanner(
                        verified: true,
                        title: 'Your NutriAI Trainer',
                        subtitle:
                            'High-density sessions — few moves, progressive overload, daily check-ins. '
                            'Nutrition goals stay on Profile; here we only need equipment, time, and limits.',
                        sources: const [
                          'lab-aware intensity',
                          'starts easy · adapts from check-ins',
                        ],
                      ).craftIn(),
                      const SizedBox(height: 14),
                      _buildStatsRow(profile, stats).craftIn(delayMs: 30),
                      if (nextStep != null && setupComplete) ...[
                        const SizedBox(height: 14),
                        TrainerNextStepBanner(
                          nextStep: nextStep,
                          onOpen: () {
                            // Scroll attention to setup edit when reviewing
                            if (nextStep['kind'] == 'review_setup') {
                              setState(() {
                                _today = {...?_today, 'setup_complete': false};
                              });
                            }
                          },
                          onDismiss: () async {
                            try {
                              await ref
                                  .read(dioClientProvider)
                                  .dio
                                  .post(ApiConstants.trainerNextStepAck);
                            } catch (_) {}
                            if (!mounted) return;
                            setState(() {
                              _today = {...?_today, 'next_step': null};
                              if (_progress != null) {
                                _progress = {..._progress!, 'next_step': null};
                              }
                            });
                          },
                        ).craftIn(delayMs: 40),
                      ],
                      const SizedBox(height: 18),
                      if (!setupComplete) ...[
                        _buildSetupCard().craftIn(delayMs: 50),
                      ] else if (session != null) ...[
                        _buildSessionCard(session).craftIn(delayMs: 50),
                        const SizedBox(height: 14),
                        _buildCheckIn(session).craftIn(delayMs: 80),
                        const SizedBox(height: 8),
                        TextButton(
                          onPressed: _saving ? null : () => setState(() {
                            // Allow editing setup without leaving tab
                            _today = {
                              ...?_today,
                              'setup_complete': false,
                            };
                          }),
                          child: const Text('Edit training setup'),
                        ),
                      ],
                      const SizedBox(height: 18),
                      CraftSectionHeader(
                        title: 'Adherence',
                        subtitle: story,
                      ).craftIn(delayMs: 110),
                      const SizedBox(height: 12),
                      _buildChart(chart).craftIn(delayMs: 130),
                    ],
                  ),
                ),
    );
  }

  Widget _buildStatsRow(Map<String, dynamic> profile, Map<String, dynamic> stats) {
    final items = [
      ('Phase', '${profile['phase'] ?? stats['phase'] ?? 1}'),
      ('Streak', '${stats['streak'] ?? profile['adherence_streak'] ?? 0}d'),
      ('Adherence', '${(stats['adherence_percent'] as num?)?.toStringAsFixed(0) ?? '—'}%'),
    ];
    return Row(
      children: items.map((e) {
        return Expanded(
          child: Container(
            margin: const EdgeInsets.only(right: 8),
            padding: const EdgeInsets.symmetric(vertical: 12, horizontal: 10),
            decoration: BoxDecoration(
              color: Colors.white,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: AppTheme.borderSubtle),
            ),
            child: Column(
              children: [
                Text(
                  e.$1,
                  style: GoogleFonts.plusJakartaSans(
                    fontSize: 11,
                    color: AppTheme.textSecondaryColor,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  e.$2,
                  style: GoogleFonts.plusJakartaSans(
                    fontWeight: FontWeight.w800,
                    fontSize: 16,
                    color: AppTheme.primaryColor,
                  ),
                ),
              ],
            ),
          ),
        );
      }).toList(),
    );
  }

  Widget _buildSetupCard() {
    final equipment = (_options?['equipment'] as List? ?? []).whereType<Map>().toList();
    final minutes = (_options?['minutes'] as List? ?? [10, 15, 20, 30, 45]);
    final experience = (_options?['experience'] as List? ?? []).whereType<Map>().toList();
    final limitations = (_options?['limitations'] as List? ?? []).whereType<Map>().toList();
    final note = _options?['note']?.toString() ?? '';

    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: AppTheme.borderSubtle),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Training setup',
            style: GoogleFonts.plusJakartaSans(fontWeight: FontWeight.w800, fontSize: 17),
          ),
          const SizedBox(height: 6),
          Text(
            note,
            style: GoogleFonts.plusJakartaSans(
              fontSize: 12.5,
              height: 1.35,
              color: AppTheme.textSecondaryColor,
            ),
          ),
          const SizedBox(height: 14),
          Text('Equipment', style: _labelStyle()),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: equipment.map((e) {
              final id = e['id']?.toString() ?? '';
              return ChoiceChip(
                label: Text(e['label']?.toString() ?? id),
                selected: _equipment == id,
                onSelected: (_) => setState(() => _equipment = id),
              );
            }).toList(),
          ),
          const SizedBox(height: 14),
          Text('Minutes available', style: _labelStyle()),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            children: minutes.map((m) {
              final v = (m as num).toInt();
              return ChoiceChip(
                label: Text('$v min'),
                selected: _minutes == v,
                onSelected: (_) => setState(() => _minutes = v),
              );
            }).toList(),
          ),
          const SizedBox(height: 14),
          Text('Experience', style: _labelStyle()),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: experience.map((e) {
              final id = e['id']?.toString() ?? '';
              return ChoiceChip(
                label: Text(e['label']?.toString() ?? id),
                selected: _experience == id,
                onSelected: (_) => setState(() => _experience = id),
              );
            }).toList(),
          ),
          const SizedBox(height: 14),
          Text('Limitations', style: _labelStyle()),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: limitations.map((e) {
              final id = e['id']?.toString() ?? '';
              final selected = _limitations.contains(id);
              return FilterChip(
                label: Text(e['label']?.toString() ?? id),
                selected: selected,
                onSelected: (on) {
                  setState(() {
                    if (id == 'none') {
                      _limitations
                        ..clear()
                        ..add('none');
                    } else {
                      _limitations.remove('none');
                      if (on) {
                        _limitations.add(id);
                      } else {
                        _limitations.remove(id);
                      }
                      if (_limitations.isEmpty) _limitations.add('none');
                    }
                  });
                },
              );
            }).toList(),
          ),
          const SizedBox(height: 16),
          SizedBox(
            width: double.infinity,
            child: FilledButton(
              onPressed: _saving ? null : _saveSetup,
              child: _saving
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                    )
                  : const Text('Build today’s session'),
            ),
          ),
        ],
      ),
    );
  }

  TextStyle _labelStyle() => GoogleFonts.plusJakartaSans(
        fontWeight: FontWeight.w700,
        fontSize: 13,
      );

  Widget _buildSessionCard(Map<String, dynamic> session) {
    final blocks = (session['blocks'] as List? ?? []).whereType<Map>().toList();
    final safety = (session['safety_notes'] as List? ?? []).map((e) => e.toString()).toList();
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: AppTheme.borderSubtle),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            session['title']?.toString() ?? 'Today’s session',
            style: GoogleFonts.plusJakartaSans(fontWeight: FontWeight.w800, fontSize: 18),
          ),
          const SizedBox(height: 6),
          Text(
            session['intent']?.toString() ?? '',
            style: GoogleFonts.plusJakartaSans(
              fontSize: 12.5,
              color: AppTheme.textSecondaryColor,
              height: 1.35,
            ),
          ),
          if ((session['coach_note']?.toString() ?? '').isNotEmpty) ...[
            const SizedBox(height: 10),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: AppTheme.chipBg,
                borderRadius: BorderRadius.circular(12),
              ),
              child: Text(
                session['coach_note'].toString(),
                style: GoogleFonts.plusJakartaSans(
                  fontSize: 13,
                  height: 1.4,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ],
          if (safety.isNotEmpty) ...[
            const SizedBox(height: 8),
            ...safety.map(
              (n) => Padding(
                padding: const EdgeInsets.only(bottom: 4),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Icon(Icons.health_and_safety_outlined, size: 16, color: AppTheme.primaryColor),
                    const SizedBox(width: 6),
                    Expanded(
                      child: Text(
                        n,
                        style: GoogleFonts.plusJakartaSans(fontSize: 12.5, height: 1.35),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
          const SizedBox(height: 14),
          ...blocks.asMap().entries.map((e) {
            final b = e.value;
            final cues = (b['cues'] as List? ?? []).map((c) => c.toString()).toList();
            return Container(
              width: double.infinity,
              margin: const EdgeInsets.only(bottom: 10),
              padding: const EdgeInsets.all(14),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(14),
                border: Border.all(color: AppTheme.borderSubtle),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Container(
                        width: 26,
                        height: 26,
                        alignment: Alignment.center,
                        decoration: BoxDecoration(
                          color: AppTheme.chipBg,
                          borderRadius: BorderRadius.circular(8),
                        ),
                        child: Text(
                          '${e.key + 1}',
                          style: GoogleFonts.plusJakartaSans(
                            fontWeight: FontWeight.w800,
                            color: AppTheme.primaryColor,
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          b['name']?.toString() ?? 'Movement',
                          style: GoogleFonts.plusJakartaSans(
                            fontWeight: FontWeight.w800,
                            fontSize: 15,
                          ),
                        ),
                      ),
                      ProvenanceChip(label: b['focus']?.toString() ?? 'work'),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(
                    '${b['prescription']} · tempo ${b['tempo']} · rest ${b['rest_sec']}s',
                    style: GoogleFonts.plusJakartaSans(
                      fontWeight: FontWeight.w700,
                      fontSize: 13,
                      color: AppTheme.primaryColor,
                    ),
                  ),
                  if ((b['why_for_you']?.toString() ?? '').isNotEmpty) ...[
                    const SizedBox(height: 6),
                    Text(
                      'Why for you: ${b['why_for_you']}',
                      style: GoogleFonts.plusJakartaSans(
                        fontSize: 12.5,
                        height: 1.35,
                        color: AppTheme.textSecondaryColor,
                      ),
                    ),
                  ],
                  if (cues.isNotEmpty) ...[
                    const SizedBox(height: 8),
                    ...cues.map(
                      (c) => Padding(
                        padding: const EdgeInsets.only(bottom: 2),
                        child: Text(
                          '• $c',
                          style: GoogleFonts.plusJakartaSans(fontSize: 12.5, height: 1.35),
                        ),
                      ),
                    ),
                  ],
                ],
              ),
            );
          }),
        ],
      ),
    );
  }

  Widget _buildCheckIn(Map<String, dynamic> session) {
    final existing = session['check_in'] is Map
        ? Map<String, dynamic>.from(session['check_in'] as Map)
        : null;
    if (existing != null) {
      final status = existing['status']?.toString() ?? '';
      return Container(
        padding: const EdgeInsets.all(14),
        decoration: BoxDecoration(
          color: AppTheme.successColor.withValues(alpha: 0.08),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: AppTheme.borderSubtle),
        ),
        child: Row(
          children: [
            const Icon(Icons.check_circle, color: AppTheme.successColor),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                'Today checked in as ${status[0].toUpperCase()}${status.substring(1)}. Tomorrow already adapts from this.',
                style: GoogleFonts.plusJakartaSans(fontWeight: FontWeight.w600, height: 1.35),
              ),
            ),
          ],
        ),
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        CraftSectionHeader(
          title: 'Daily check-in',
          subtitle: 'This is how the trainer progresses you — honestly.',
        ),
        const SizedBox(height: 10),
        Row(
          children: [
            Expanded(
              child: FilledButton(
                onPressed: _saving ? null : () => _checkIn('done'),
                child: const Text('Done'),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: OutlinedButton(
                onPressed: _saving ? null : () => _checkIn('partial'),
                child: const Text('Partial'),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: OutlinedButton(
                onPressed: _saving ? null : () => _checkIn('skipped'),
                child: const Text('Skipped'),
              ),
            ),
          ],
        ),
      ],
    );
  }

  Widget _buildChart(List<Map> chart) {
    return Container(
      height: 200,
      padding: const EdgeInsets.fromLTRB(12, 16, 16, 8),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: AppTheme.borderSubtle),
      ),
      child: chart.length < 2
          ? Center(
              child: Text(
                'Complete a few check-ins to unlock your adherence graph.',
                textAlign: TextAlign.center,
                style: GoogleFonts.plusJakartaSans(color: AppTheme.textSecondaryColor),
              ),
            )
          : LineChart(
              LineChartData(
                minY: 0,
                maxY: 1.05,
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
    );
  }
}
