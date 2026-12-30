/// 性格微调弹窗（快捷版）：直接拖滑杆改人格维度。
library;
import 'dart:ui';

import 'package:flutter/material.dart';

import '../../api_client.dart';

class PersonalityTweakDialog extends StatefulWidget {
  final ApiClient? api;
  const PersonalityTweakDialog({this.api, super.key});

  @override
  State<PersonalityTweakDialog> createState() => PersonalityTweakDialogState();
}

class PersonalityTweakDialogState extends State<PersonalityTweakDialog> {
  bool _loading = true;
  String? _activeId;
  double _o = 0.5, _c = 0.5, _e = 0.5, _a = 0.5, _n = 0.5;

  @override
  void initState() { super.initState(); _load(); }

  Future<void> _load() async {
    try {
      final data = await widget.api!.listSaves();
      final saves = data['saves'] as List? ?? [];
      final active = saves.cast<Map<String, dynamic>>().firstWhere(
          (s) => s['is_active'] == true, orElse: () => const {});
      _activeId = active['save_id'] as String?;
      final p = (active['personality'] as Map<String, dynamic>?) ?? const {};
      _o = (p['openness'] as num?)?.toDouble() ?? 0.5;
      _c = (p['conscientiousness'] as num?)?.toDouble() ?? 0.5;
      _e = (p['extraversion'] as num?)?.toDouble() ?? 0.5;
      _a = (p['agreeableness'] as num?)?.toDouble() ?? 0.5;
      _n = (p['neuroticism'] as num?)?.toDouble() ?? 0.5;
      if (mounted) setState(() { _loading = false; });
    } catch (_) {}
  }

  Future<void> _save() async {
    if (_activeId == null) return;
    try {
      await widget.api!.updateSavePersonality(
          saveId: _activeId!,
          openness: _o, conscientiousness: _c, extraversion: _e,
          agreeableness: _a, neuroticism: _n);
      if (mounted) Navigator.of(context).pop();
    } catch (_) {}
  }

  @override
  Widget build(BuildContext context) {
    return BackdropFilter(
      filter: ImageFilter.blur(sigmaX: 12, sigmaY: 12),
      child: Container(
        color: Colors.black.withValues(alpha: 0.25),
        child: Center(
          child: ClipRRect(
            borderRadius: BorderRadius.circular(24),
            child: Container(
              width: 400, height: 340,
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topLeft, end: Alignment.bottomRight,
                  colors: [Colors.pink.shade50, Colors.purple.shade50, Colors.blue.shade50]),
                borderRadius: BorderRadius.circular(24),
                border: Border.all(color: Colors.white.withValues(alpha: 0.7)),
              ),
              child: Column(children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(18, 12, 8, 4),
                  child: Row(children: [
                    const Text('⚖️ 性格微调',
                        style: TextStyle(fontSize: 14, fontWeight: FontWeight.bold)),
                    const Spacer(),
                    IconButton(icon: const Icon(Icons.close, size: 18),
                        onPressed: () => Navigator.of(context).pop()),
                  ]),
                ),
                const Divider(height: 1),
                _loading
                    ? const Expanded(child: Center(child: CircularProgressIndicator()))
                    : Expanded(child: Padding(
                        padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                        child: Column(children: [
                          _tweakRow('开放性', _o, (v) => setState(() => _o = v)),
                          _tweakRow('尽责性', _c, (v) => setState(() => _c = v)),
                          _tweakRow('外向性', _e, (v) => setState(() => _e = v)),
                          _tweakRow('宜人性', _a, (v) => setState(() => _a = v)),
                          _tweakRow('神经质', _n, (v) => setState(() => _n = v)),
                          const Spacer(),
                          Row(children: [
                            const Spacer(),
                            FilledButton(
                              style: FilledButton.styleFrom(
                                  backgroundColor: Colors.pink.shade300),
                              onPressed: _save,
                              child: const Text('💾 保存'),
                            ),
                          ]),
                        ]),
                      )),
              ]),
            ),
          ),
        ),
      ),
    );
  }

  Widget _tweakRow(String label, double value, void Function(double) onChanged) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 0),
      child: Row(children: [
        SizedBox(width: 70, child: Text(label, style: const TextStyle(fontSize: 12))),
        Expanded(child: Slider(
            value: value, min: 0.0, max: 1.0, divisions: 99,
            onChanged: onChanged, activeColor: Colors.indigo.shade300)),
        SizedBox(width: 36,
            child: Text(value.toStringAsFixed(2),
                textAlign: TextAlign.right,
                style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600))),
      ]),
    );
  }
}
