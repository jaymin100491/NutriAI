import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:google_fonts/google_fonts.dart';
import '../../../core/constants/api_constants.dart';
import '../../../core/network/dio_client.dart';
import '../../../core/theme/app_theme.dart';
import '../main_navigation_screen.dart';

/// Mandatory coaching diet profile after demographics — unlocks meal plans.
class DietProfileSetupScreen extends ConsumerStatefulWidget {
  final bool allowSkipToHome;

  const DietProfileSetupScreen({super.key, this.allowSkipToHome = false});

  @override
  ConsumerState<DietProfileSetupScreen> createState() =>
      _DietProfileSetupScreenState();
}

class _DietProfileSetupScreenState extends ConsumerState<DietProfileSetupScreen> {
  static const _dietOptions = [
    ('omnivore', 'Omnivore', 'Meat, fish, dairy, plants'),
    ('pescatarian', 'Pescatarian', 'Fish + plants'),
    ('vegetarian', 'Vegetarian', 'No meat or fish'),
    ('vegan', 'Vegan', 'Plant-based only'),
    ('other', 'Other', 'Type your own (Jain, Halal, keto…)'),
  ];

  static const _cuisineOptions = [
    'Indian',
    'Mediterranean',
    'Mexican',
    'Thai',
    'Japanese',
    'Italian',
    'Middle Eastern',
    'Asian',
    'American',
  ];

  String _dietary = 'omnivore';
  final _customDiet = TextEditingController();
  final Set<String> _cuisines = {};
  final _cuisineController = TextEditingController();
  final List<String> _dislikes = [];
  final _dislikeController = TextEditingController();
  bool _saving = false;
  String? _error;

  @override
  void dispose() {
    _customDiet.dispose();
    _cuisineController.dispose();
    _dislikeController.dispose();
    super.dispose();
  }

  void _addCuisine() {
    final c = _cuisineController.text.trim();
    if (c.isEmpty) return;
    setState(() {
      _cuisines.add(c);
      _cuisineController.clear();
    });
  }

  void _addDislike() {
    final d = _dislikeController.text.trim().toLowerCase();
    if (d.isEmpty) return;
    setState(() {
      if (!_dislikes.contains(d)) _dislikes.add(d);
      _dislikeController.clear();
    });
  }

  String get _resolvedDietary {
    if (_dietary != 'other') return _dietary;
    final custom = _customDiet.text.trim().toLowerCase().replaceAll(' ', '_');
    return custom.isEmpty ? 'omnivore' : custom;
  }

  Future<void> _save() async {
    if (_dietary == 'other' && _customDiet.text.trim().isEmpty) {
      setState(() => _error = 'Tell us your diet pattern, or pick a preset.');
      return;
    }
    if (_cuisines.isEmpty) {
      setState(() => _error = 'Add at least one cuisine you actually eat.');
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final dio = ref.read(dioClientProvider).dio;
      await dio.put(
        ApiConstants.dietPlanPreferences,
        data: {
          'dietary_preference': _resolvedDietary,
          'cuisine_preferences': _cuisines.toList(),
          'dislikes': _dislikes,
          'diet_profile_complete': true,
          'regenerate_plan': false,
        },
      );
      if (!mounted) return;
      Navigator.of(context).pushReplacement(
        MaterialPageRoute(builder: (_) => const MainNavigationScreen()),
      );
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _error = e.toString();
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppTheme.backgroundColor,
      body: SafeArea(
        child: ListView(
          padding: const EdgeInsets.fromLTRB(20, 12, 20, 32),
          children: [
            Text(
              'How you eat',
              style: GoogleFonts.plusJakartaSans(
                fontSize: 30,
                fontWeight: FontWeight.w800,
                letterSpacing: -0.7,
              ),
            ),
            const SizedBox(height: 8),
            Text(
              'We lock meal plans until this is set — so your first week is authentic, not generic.',
              style: GoogleFonts.plusJakartaSans(
                fontSize: 14.5,
                height: 1.4,
                color: AppTheme.textSecondaryColor,
              ),
            ),
            const SizedBox(height: 22),
            Text(
              'Diet pattern',
              style: GoogleFonts.plusJakartaSans(
                fontSize: 16,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 10),
            ..._dietOptions.map((opt) {
              final (value, label, subtitle) = opt;
              final selected = _dietary == value;
              return Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: InkWell(
                  borderRadius: BorderRadius.circular(14),
                  onTap: () => setState(() => _dietary = value),
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
                    decoration: BoxDecoration(
                      color: selected ? AppTheme.chipBg : Colors.white,
                      borderRadius: BorderRadius.circular(14),
                      border: Border.all(
                        color: selected ? AppTheme.primaryColor.withValues(alpha: 0.35) : AppTheme.borderSubtle,
                      ),
                    ),
                    child: Row(
                      children: [
                        Icon(
                          selected ? Icons.radio_button_checked : Icons.radio_button_off,
                          size: 20,
                          color: selected ? AppTheme.primaryColor : AppTheme.textSecondaryColor,
                        ),
                        const SizedBox(width: 12),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                label,
                                style: GoogleFonts.plusJakartaSans(fontWeight: FontWeight.w700),
                              ),
                              Text(
                                subtitle,
                                style: GoogleFonts.plusJakartaSans(
                                  fontSize: 12.5,
                                  color: AppTheme.textSecondaryColor,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
              );
            }),
            if (_dietary == 'other') ...[
              const SizedBox(height: 8),
              TextField(
                controller: _customDiet,
                decoration: const InputDecoration(
                  hintText: 'e.g. Jain, Halal, keto, gluten-free',
                  border: OutlineInputBorder(),
                ),
              ),
            ],
            const SizedBox(height: 24),
            Text(
              'Cuisines you want',
              style: GoogleFonts.plusJakartaSans(
                fontSize: 16,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 4),
            Text(
              'Presets or type your own. Exclusive cuisine authenticity starts here.',
              style: GoogleFonts.plusJakartaSans(
                fontSize: 12.5,
                color: AppTheme.textSecondaryColor,
                height: 1.35,
              ),
            ),
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                ..._cuisineOptions.map((c) {
                  final on = _cuisines.contains(c);
                  return FilterChip(
                    label: Text(c),
                    selected: on,
                    onSelected: (v) {
                      setState(() {
                        if (v) {
                          _cuisines.add(c);
                        } else {
                          _cuisines.remove(c);
                        }
                      });
                    },
                  );
                }),
                ..._cuisines
                    .where((c) => !_cuisineOptions.contains(c))
                    .map(
                      (c) => InputChip(
                        label: Text(c),
                        onDeleted: () => setState(() => _cuisines.remove(c)),
                      ),
                    ),
              ],
            ),
            const SizedBox(height: 8),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _cuisineController,
                    decoration: const InputDecoration(
                      hintText: 'Add any cuisine',
                      border: OutlineInputBorder(),
                    ),
                    onSubmitted: (_) => _addCuisine(),
                  ),
                ),
                const SizedBox(width: 8),
                ElevatedButton(onPressed: _addCuisine, child: const Text('Add')),
              ],
            ),
            const SizedBox(height: 24),
            Text(
              'Foods to avoid (optional)',
              style: GoogleFonts.plusJakartaSans(
                fontSize: 16,
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 8),
            Row(
              children: [
                Expanded(
                  child: TextField(
                    controller: _dislikeController,
                    decoration: const InputDecoration(
                      hintText: 'e.g. cilantro, mushrooms',
                      border: OutlineInputBorder(),
                    ),
                    onSubmitted: (_) => _addDislike(),
                  ),
                ),
                const SizedBox(width: 8),
                ElevatedButton(onPressed: _addDislike, child: const Text('Add')),
              ],
            ),
            if (_dislikes.isNotEmpty) ...[
              const SizedBox(height: 10),
              Wrap(
                spacing: 8,
                children: _dislikes
                    .map(
                      (d) => Chip(
                        label: Text(d),
                        onDeleted: () => setState(() => _dislikes.remove(d)),
                      ),
                    )
                    .toList(),
              ),
            ],
            if (_error != null) ...[
              const SizedBox(height: 16),
              Text(
                _error!,
                style: GoogleFonts.plusJakartaSans(
                  color: AppTheme.textSecondaryColor,
                  height: 1.35,
                ),
              ),
            ],
            const SizedBox(height: 28),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton(
                onPressed: _saving ? null : _save,
                style: ElevatedButton.styleFrom(
                  padding: const EdgeInsets.symmetric(vertical: 16),
                  backgroundColor: AppTheme.primaryColor,
                  foregroundColor: Colors.white,
                ),
                child: _saving
                    ? const SizedBox(
                        width: 22,
                        height: 22,
                        child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white),
                      )
                    : Text(
                        'Unlock my meal plans',
                        style: GoogleFonts.plusJakartaSans(fontWeight: FontWeight.w700),
                      ),
              ),
            ),
            if (widget.allowSkipToHome) ...[
              const SizedBox(height: 8),
              TextButton(
                onPressed: () {
                  Navigator.of(context).pushReplacement(
                    MaterialPageRoute(builder: (_) => const MainNavigationScreen()),
                  );
                },
                child: const Text('Finish later from Home'),
              ),
            ],
          ],
        ),
      ),
    );
  }
}
