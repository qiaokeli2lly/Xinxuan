import 'package:flutter/foundation.dart';

/// 桌宠窗口的「根布局级」状态。
///
/// 只装三个字段：
/// - [showChat]      抽屉是否展开
/// - [chatOnRight]   聊天框是否在人物右侧
/// - [dragging]      是否有文件拖入（高亮反馈）
///
/// **不装** `webviewReady` / `bubble` / `importing` / `models`，
/// 那些属于各自的 Controller（Live2DViewController / BubbleController /
/// ImportController / ModelRegistry），符合「谁创建谁负责」原则。
class PetWindowState extends ChangeNotifier {
  bool _showChat = false;
  bool _chatOnRight = true;
  bool _dragging = false;

  bool get showChat => _showChat;
  bool get chatOnRight => _chatOnRight;
  bool get dragging => _dragging;

  void setDragging(bool value) {
    if (_dragging == value) return;
    _dragging = value;
    notifyListeners();
  }

  void setShowChat(bool value) {
    if (_showChat == value) return;
    _showChat = value;
    notifyListeners();
  }

  void setChatOnRight(bool value) {
    if (_chatOnRight == value) return;
    _chatOnRight = value;
    notifyListeners();
  }

  /// 展开聊天时一次性设置方向和可见性，只通知一次，避免两次重建。
  void openChat({required bool onRight}) {
    if (_showChat && _chatOnRight == onRight) return;
    _showChat = true;
    _chatOnRight = onRight;
    notifyListeners();
  }

  void closeChat() {
    if (!_showChat) return;
    _showChat = false;
    notifyListeners();
  }
}