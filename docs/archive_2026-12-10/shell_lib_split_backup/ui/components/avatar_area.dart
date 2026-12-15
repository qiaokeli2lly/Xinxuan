import 'package:flutter/material.dart';
import 'package:window_manager/legacy.dart';

import 'live2d_view.dart';

/// 人物区域：Live2D 视图 + 交互手势（点击切换聊天 / 拖拽整窗 / 右键菜单）。
///
/// `onPanStart` 内部直调 `windowManager.startDragging()`，不需要回调上抛；
/// 整窗拖拽走 `startDragging`（不是 `DragToResizeArea`，后者是边缘缩放，
/// 无边框窗口下加边缘热区反而会抢走抓取区域）。
class AvatarArea extends StatelessWidget {
  final Live2DViewController controller;
  final VoidCallback onTap;
  final GestureTapDownCallback onSecondaryTapDown;

  const AvatarArea({
    super.key,
    required this.controller,
    required this.onTap,
    required this.onSecondaryTapDown,
  });

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: onTap,
      onPanStart: (_) => windowManager.startDragging(),
      onSecondaryTapDown: onSecondaryTapDown,
      child: Live2DView(controller: controller),
    );
  }
}