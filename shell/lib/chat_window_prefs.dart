/// 聊天窗的折叠/展开状态与位置持久化。
library;

import 'package:flutter/widgets.dart';
import 'package:shared_preferences/shared_preferences.dart';

enum ChatWindowMode { bubble, panel }

const Size bubbleVisualSize = Size(64, 64);
// 窗口比视觉气泡大一圈，给 DPI 缩放和透明留白；用户看到的仍是 64×64。
// 144 也高于 Windows 默认的 135px 最小窗口宽度，避免 setBounds 被系统夹宽。
const Size bubbleWindowSize = Size(144, 144);
const Size panelWindowSize = Size(360, 520);

class ChatWindowPrefs {
  const ChatWindowPrefs({
    this.bubblePosition,
    this.panelPosition,
  });

  final Offset? bubblePosition;
  final Offset? panelPosition;

  static const String _prefix = 'xinxuan_pet.chat.';
  static const String _bubbleXKey = '${_prefix}bubble_x';
  static const String _bubbleYKey = '${_prefix}bubble_y';
  static const String _panelXKey = '${_prefix}panel_x';
  static const String _panelYKey = '${_prefix}panel_y';

  static Future<ChatWindowPrefs> load() async {
    final prefs = await SharedPreferences.getInstance();
    return ChatWindowPrefs(
      bubblePosition: _readOffset(prefs, _bubbleXKey, _bubbleYKey),
      panelPosition: _readOffset(prefs, _panelXKey, _panelYKey),
    );
  }

  static Offset? _readOffset(
    SharedPreferences prefs,
    String xKey,
    String yKey,
  ) {
    final x = prefs.getDouble(xKey);
    final y = prefs.getDouble(yKey);
    if (x == null || y == null) return null;
    return Offset(x, y);
  }

  static Future<void> saveBubblePosition(Offset position) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setDouble(_bubbleXKey, position.dx);
    await prefs.setDouble(_bubbleYKey, position.dy);
  }

  static Future<void> savePanelPosition(Offset position) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setDouble(_panelXKey, position.dx);
    await prefs.setDouble(_panelYKey, position.dy);
  }
}
