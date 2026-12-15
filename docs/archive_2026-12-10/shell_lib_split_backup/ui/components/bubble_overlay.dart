import 'dart:async';

import 'package:flutter/material.dart';

/// 气泡控制器：持有文本 + 自动隐藏 Timer。
///
/// 由父级创建并在 `dispose` 时调用 `dispose()`，符合「谁创建谁负责」。
/// 内部 Timer 用 `_disposed` 保护，避免 dispose 后回调触发 notifyListeners 抛错。
class BubbleController extends ChangeNotifier {
  static const Duration _displayDuration = Duration(seconds: 6);

  String? _text;
  Timer? _timer;
  bool _disposed = false;

  String? get text => _text;

  void show(String text) {
    final trimmed = text.trim();
    if (trimmed.isEmpty) return;
    _timer?.cancel();
    _text = trimmed;
    _notify();
    _timer = Timer(_displayDuration, () {
      _timer = null;
      _text = null;
      _notify();
    });
  }

  void hide() {
    _timer?.cancel();
    _timer = null;
    if (_text == null) return;
    _text = null;
    _notify();
  }

  void _notify() {
    if (_disposed) return;
    notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _timer?.cancel();
    _timer = null;
    super.dispose();
  }
}

/// 气泡浮层：作为 Stack 的直接子节点使用。
///
/// - 外层 `Positioned.fill` + `IgnorePointer`：不拦截任何鼠标事件；
/// - 内部 `AnimatedBuilder` 订阅 [controller]，**只重建气泡自身**，
///   不再触发父级 `setState`；
/// - 有内容时用 `RepaintBoundary` 隔离重绘层。
class BubbleOverlay extends StatelessWidget {
  final BubbleController controller;

  const BubbleOverlay({super.key, required this.controller});

  @override
  Widget build(BuildContext context) {
    return Positioned.fill(
      child: IgnorePointer(
        child: AnimatedBuilder(
          animation: controller,
          builder: (context, _) {
            final text = controller.text;
            if (text == null || text.isEmpty) {
              return const SizedBox.shrink();
            }
            return RepaintBoundary(
              child: Align(
                alignment: Alignment.topCenter,
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(12, 12, 12, 0),
                  child: _BubbleBox(text: text),
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}

class _BubbleBox extends StatelessWidget {
  final String text;

  const _BubbleBox({required this.text});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.92),
        borderRadius: BorderRadius.circular(14),
        boxShadow: const [
          BoxShadow(
            color: Color(0x33000000),
            blurRadius: 12,
            offset: Offset(0, 4),
          ),
        ],
      ),
      child: Text(
        text,
        textAlign: TextAlign.center,
        style: const TextStyle(fontSize: 13, color: Colors.black87),
      ),
    );
  }
}