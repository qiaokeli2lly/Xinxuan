import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:window_manager/legacy.dart';

/// 滚轮缩放的「最新意图 + 单飞 + 收敛」控制器。
///
/// 与直接 `await windowManager.setSize()` 的区别：
/// 1. **最新意图**：每次滚轮累积到 `_target`（基于上一次意图而非当前实际，
///    避免"后发先至"导致最终尺寸不符最后一次意图）；
/// 2. **单飞**：`_inFlight` 保证同一时刻最多一个 `setSize` 在途，
///    避免平台层 MethodChannel 任务堆积；
/// 3. **收敛**：`setSize` 完成后检查 `_target` 是否又被更新，有则继续，
///    直到意图消费完毕。
///
/// 注意：`windowManager.setSize()` 底层是 MethodChannel，**Dart 侧无法取消
/// 已发出的原生调用**，所以这里不引入 `CancelableOperation`，用"意图 + 单飞
/// + 收敛"更贴合窗口 resize 的真实语义。
class WindowResizeController {
  static const double minWidth = 200;
  static const double minHeight = 300;
  static const double maxWidth = 600;
  static const double maxHeight = 800;

  Size? _target;
  bool _inFlight = false;
  bool _disposed = false;

  /// 滚轮触发的缩放意图。`factor > 1` 放大，`< 1` 缩小。
  ///
  /// [maxWidthOverride]：抽屉展开时窗口本身已有 720 宽，上限放宽到 960，
  /// 由调用方根据当前 `showChat` 传入。
  Future<void> resizeByScroll(double factor, {double? maxWidthOverride}) async {
    if (_disposed) return;
    // 以"上一次意图"为基准累积；首次调用才读真实尺寸
    Size base;
    if (_target != null) {
      base = _target!;
    } else {
      try {
        base = await windowManager.getSize();
      } catch (e) {
        debugPrint('获取窗口尺寸失败，忽略本次缩放: $e');
        return;
      }
    }
    final double maxW = maxWidthOverride ?? maxWidth;
    _target = Size(
      (base.width * factor).clamp(minWidth, maxW),
      (base.height * factor).clamp(minHeight, maxHeight),
    );
    await _flush();
  }

  Future<void> _flush() async {
    if (_inFlight || _disposed) return;
    _inFlight = true;
    try {
      while (!_disposed) {
        final Size? target = _target;
        if (target == null) break;
        _target = null; // 先清空意图，setSize 期间新滚轮会重新写入 _target
        try {
          await windowManager.setSize(target);
        } catch (e) {
          debugPrint('窗口缩放失败: $e');
          break;
        }
      }
    } finally {
      _inFlight = false;
    }
  }

  void dispose() {
    _disposed = true;
    _target = null;
  }
}