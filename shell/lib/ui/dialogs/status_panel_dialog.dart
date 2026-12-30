/// 角色状态面板弹窗：情绪 PAD、精力、亲密度、人格基线、用户标签。
library;
import 'dart:ui';

import 'package:flutter/material.dart';

import '../../api_client.dart';

class StatusPanelDialog extends StatefulWidget {
  final ApiClient? api;
  const StatusPanelDialog({this.api, super.key});

  @override
  State<StatusPanelDialog> createState() => StatusPanelDialogState();
}

class StatusPanelDialogState extends State<StatusPanelDialog> {
  bool _loading = true;
  String? _error;
  Map<String, dynamic>? _panel;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final api = widget.api;
    if (api == null) {
      if (mounted) {
        setState(() {
          _error = '后端未连接';
          _loading = false;
        });
      }
      return;
    }
    try {
      final data = await api.fetchPanel();
      if (mounted) setState(() { _panel = data; _loading = false; });
    } catch (e) {
      if (mounted) setState(() { _error = e.toString(); _loading = false; });
    }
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
              width: 420, height: 400,
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topLeft, end: Alignment.bottomRight,
                  colors: [
                    Colors.pink.shade50.withValues(alpha: 0.95),
                    Colors.purple.shade50.withValues(alpha: 0.95),
                    Colors.blue.shade50.withValues(alpha: 0.95),
                  ],
                ),
                border: Border.all(color: Colors.white.withValues(alpha: 0.7)),
                borderRadius: BorderRadius.circular(24),
              ),
              child: Column(children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(20, 14, 8, 4),
                  child: Row(children: [
                    const Text('📊 状态面板',
                        style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold)),
                    const Spacer(),
                    IconButton(
                        icon: const Icon(Icons.close, size: 18),
                        onPressed: () => Navigator.of(context).pop()),
                  ]),
                ),
                const Divider(height: 1),
                Expanded(child: _loading
                    ? const Center(child: CircularProgressIndicator())
                    : _error != null
                        ? Center(child: Text('加载失败：$_error'))
                        : _buildContent()),
              ]),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildContent() {
    final role = _panel!['role'] as Map<String, dynamic>;
    final ocean = Map<String, double>.from(role['ocean'] as Map);
    final pad = Map<String, double>.from(role['pad'] as Map);
    final aff = role['affinity'] as double;
    const labels = {
      'openness': '开放性', 'conscientiousness': '尽责性',
      'extraversion': '外向性', 'agreeableness': '宜人性',
      'neuroticism': '神经质',
    };

    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 12, 20, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('🧠 人格基线',
              style: TextStyle(fontWeight: FontWeight.w600, fontSize: 12)),
          const SizedBox(height: 6),
          for (final key in ocean.keys)
            _oceanRow(labels[key] ?? key, ocean[key]!),
          const SizedBox(height: 14),
          Row(mainAxisAlignment: MainAxisAlignment.spaceEvenly, children: [
            _iconMetric('😊', '愉悦度(P)', pad['P']!),
            _iconMetric('⚡', '唤醒度(A)', pad['A']!),
            _iconMetric('❤️', '亲密度', aff, signed: false),
          ]),
          const Spacer(),
          SizedBox(
            width: double.infinity,
            child: FilledButton(
              style: FilledButton.styleFrom(
                  backgroundColor: Colors.pink.shade300),
              onPressed: () => Navigator.of(context).pop(),
              child: const Text('关闭'),
            ),
          ),
        ],
      ),
    );
  }

  Widget _oceanRow(String label, double value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(children: [
        SizedBox(width: 56, child: Text(label, style: const TextStyle(fontSize: 11))),
        Expanded(child: ClipRRect(
            borderRadius: BorderRadius.circular(3),
            child: LinearProgressIndicator(
                value: value.clamp(0.0, 1.0),
                minHeight: 8,
                backgroundColor: Colors.white54,
                valueColor: AlwaysStoppedAnimation(Colors.indigo.shade300)))),
        const SizedBox(width: 6),
        SizedBox(width: 30,
            child: Text(value.toStringAsFixed(2),
                textAlign: TextAlign.right,
                style: const TextStyle(fontSize: 11))),
      ]),
    );
  }

  Widget _iconMetric(String icon, String label, double value,
      {bool signed = true}) {
    final double norm = signed
        ? ((value.clamp(-1.0, 1.0) + 1.0) / 2.0)
        : value.clamp(0.0, 1.0);
    final color = signed
        ? (value >= 0 ? Colors.pinkAccent : Colors.blueGrey)
        : Colors.pink.shade300;
    return SizedBox(
      width: 96,
      child: Column(children: [
        Text(icon, style: const TextStyle(fontSize: 22)),
        const SizedBox(height: 2),
        Text(label,
            style: const TextStyle(fontSize: 11, color: Colors.black54)),
        Text(value.toStringAsFixed(2),
            style: TextStyle(
                fontSize: 13, fontWeight: FontWeight.bold, color: color)),
        const SizedBox(height: 4),
        ClipRRect(
          borderRadius: BorderRadius.circular(5),
          child: LinearProgressIndicator(
            value: norm,
            minHeight: 7,
            backgroundColor: Colors.white54,
            valueColor: AlwaysStoppedAnimation<Color>(color),
          ),
        ),
      ]),
    );
  }
}
