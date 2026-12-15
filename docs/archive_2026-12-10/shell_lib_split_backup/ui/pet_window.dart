// window_manager 的 0.5.x 兼容 API：windowManager.startDragging 等。
// ignore_for_file: deprecated_member_use
/// 桌宠窗口：人物区域固定 360x520，点击人物后窗口拉宽到 720，
/// 按人物在屏幕左右半边决定聊天框出现在左侧还是右侧的抽屉里。
///
/// 瘦身后只剩「组合 + AppState 桥接 + 窗口操作」三件事，
/// 所有 UI 细节 / 业务 Controller 都在 components/ 下。
library;

import 'dart:async';

import 'package:desktop_drop/desktop_drop.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:window_manager/legacy.dart';

import '../app_state.dart';
import 'components/avatar_area.dart';
import 'components/bubble_overlay.dart';
import 'components/chat_panel.dart';
import 'components/context_menu_coordinator.dart';
import 'components/drop_highlight.dart';
import 'components/import_controller.dart';
import 'components/live2d_view.dart';
import 'components/model_registry.dart';
import 'components/pet_window_state.dart';
import 'components/window_resize_controller.dart';
import 'dialogs/panels.dart';

/// 基础窗口尺寸（仅人物）
const double _baseWidth = 360;
const double _baseHeight = 520;

/// 抽屉展开后的窗口宽度（人物 360 + 聊天 360）
const double _drawerWidth = 720;

class PetWindow extends StatefulWidget {
  const PetWindow({super.key});

  @override
  State<PetWindow> createState() => _PetWindowState();
}

class _PetWindowState extends State<PetWindow> {
  bool get _webviewReady => _live2dController.isReady;

  AppState? _appState;
  int _lastProactiveTick = 0;
  String _lastEmotion = '';
  double _lastPadP = 0.0;
  double _lastPadA = 0.0;

  // ---- Controllers ----
  final PetWindowState _petState = PetWindowState();
  final BubbleController _bubbleController = BubbleController();
  final Live2DViewController _live2dController = Live2DViewController();
  final WindowResizeController _resizeController = WindowResizeController();
  final ModelRegistry _modelRegistry = ModelRegistry();

  late final ImportController _importController = ImportController(
    getAppState: () => _appState,
    showSnack: _showSnack,
  );

  late final ContextMenuCoordinator _contextMenu = ContextMenuCoordinator(
    getAppState: () => _appState,
    live2d: _live2dController,
    modelRegistry: _modelRegistry,
    importController: _importController,
    onToggleChat: () => _toggleChat(),
    onSwitchModel: _switchModel,
    refreshModels: _refreshModelsFromBackend,
  );

  /// 自定义动作确认框是否正在显示（防止重复弹）。
  bool _customDialogShowing = false;

  @override
  void initState() {
    super.initState();
    // 直接用 setState 响应 _petState，而不是 AnimatedBuilder 包 WebView——
    // platform view（WebView）被 AnimatedBuilder 包裹会破坏透明合成导致黑底。
    _petState.addListener(_onPetStateChanged);
    unawaited(_live2dController.initialize());
    unawaited(_loadLive2DConfig());
  }

  void _onPetStateChanged() {
    if (mounted) setState(() {});
  }

  Future<void> _loadLive2DConfig() async {
    final loaded = await _refreshModelsFromBackend();
    if (loaded) return;
    // 后端没起来时回退到本地打包的旧配置
    await _modelRegistry.loadFromLocalAssets();
  }

  /// 刷新模型列表；当前模型被删时自动把 WebView 切到兜底模型。
  Future<bool> _refreshModelsFromBackend() async {
    final fallback = await _modelRegistry.loadFromBackend(_appState);
    if (fallback != null && _webviewReady) {
      await _live2dController.loadModel(fallback);
    }
    return _modelRegistry.models.isNotEmpty;
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final state = context.read<AppState>();
    if (identical(_appState, state)) return;
    _appState?.removeListener(_onStateChanged);
    _appState = state;
    _lastProactiveTick = state.proactiveTick;
    _lastEmotion = state.currentEmotion;
    _lastPadP = state.padP;
    _lastPadA = state.padA;
    // 每追加一句回复就轻微动一下 Live2D，让画面不僵。
    state.onReplyChunk = _nudgeLive2D;
    // 后端下发动作时间轴时驱动模型（与打字机并行，互不阻塞）。
    state.onActionTimeline = _playActionTimeline;
    state.addListener(_onStateChanged);
    // 拿到 AppState 后才能访问后端：用真实模型列表覆盖本地打包配置（剔除幽灵模型）
    unawaited(_refreshModelsFromBackend());
  }

  /// 轻触发一次随机的 Live2D 微动作（没有动作列表时退回 idle，失败静默）。
  void _nudgeLive2D() {
    if (!_webviewReady) return;
    _live2dController.nudge();
  }

  /// 播放后端合成的动作时间轴（WebView 未就绪时静默忽略）。
  void _playActionTimeline(Map<String, dynamic> timeline) {
    if (!_webviewReady) return;
    _live2dController.playTimeline(timeline);
  }

  /// 询问是否把现场生成的动作存进记忆。
  Future<void> _showCustomMotionDialog(Map<String, dynamic> pending) async {
    _customDialogShowing = true;
    final name = (pending['name'] as String?) ?? '这个动作';
    final remember = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      barrierColor: Colors.black26,
      builder: (_) => CustomMotionDialog(name: name),
    );
    _customDialogShowing = false;
    final state = _appState;
    if (state == null || !mounted) return;
    if (remember == true) {
      await state.savePendingCustomMotion();
    } else {
      state.dismissPendingCustomAction();
    }
  }

  /// 监听 AppState：主动消息弹气泡，情绪变化切换表情提示，并联动 Live2D 表情。
  void _onStateChanged() {
    final state = _appState;
    if (state == null || !mounted) return;
    // 自定义动作播完后，询问是否存进记忆
    final pending = state.pendingCustomAction;
    if (pending != null && !_customDialogShowing) {
      _showCustomMotionDialog(pending);
    }
    if (state.proactiveTick != _lastProactiveTick) {
      _lastProactiveTick = state.proactiveTick;
      _showBubble(state.lastProactiveText ?? '');
    } else if (state.currentEmotion != _lastEmotion ||
        state.padP != _lastPadP ||
        state.padA != _lastPadA) {
      _lastEmotion = state.currentEmotion;
      _lastPadP = state.padP;
      _lastPadA = state.padA;
      _showBubble(_emotionLabel(state.currentEmotion));
      _applyMoodToLive2D(state.padP, state.padA, state.currentEmotion);
    }
  }

  /// 基于后端 PAD 数值的数学区间表情映射。
  Future<void> _applyMoodToLive2D(double p, double a, String emotion) async {
    if (!_webviewReady) return;
    await _live2dController.applyMood(p, a, emotion);
  }

  void _showBubble(String text) {
    _bubbleController.show(text);
  }

  String _emotionLabel(String emotion) {
    switch (emotion) {
      case 'happy':
        return '开心';
      case 'sad':
        return '难过';
      case 'excited':
        return '兴奋';
      case 'tired':
        return '困了';
      case 'caring':
        return '担心你';
      case 'confused':
        return '疑惑';
      case 'focused':
        return '认真';
      default:
        return '平静';
    }
  }

  @override
  void dispose() {
    _appState?.removeListener(_onStateChanged);
    _petState.dispose();
    _bubbleController.dispose();
    _live2dController.dispose();
    _resizeController.dispose();
    _modelRegistry.dispose();
    _importController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();

    // 拖拽上传：外层 DropTarget + 内层 Listener（滚轮缩放）互不干扰
    return DropTarget(
      onEnter: (_) => _petState.setDragging(true),
      onLeave: () => _petState.setDragging(false),
      onDrop: _onFilesDropped,
      child: Listener(
        onPointerSignal: _onPointerSignal,
        child: Material(
          color: Colors.transparent,
          child: Scaffold(
            backgroundColor: Colors.transparent,
            body: Stack(
              children: [
                Positioned.fill(
                  child: _petState.showChat
                      ? _buildDrawerLayout(state)
                      : AvatarArea(
                          controller: _live2dController,
                          onTap: _toggleChat,
                          onSecondaryTapDown: (details) =>
                              _contextMenu.openRootMenu(context, details),
                        ),
                ),
                // 拖入高亮：只订阅 _petState，重建范围收敛到这一层
                AnimatedBuilder(
                  animation: _petState,
                  builder: (context, _) => _petState.dragging
                      ? const DropHighlight()
                      : const SizedBox.shrink(),
                ),
                // 气泡：只订阅 BubbleController，不影响父级
                BubbleOverlay(controller: _bubbleController),
              ],
            ),
          ),
        ),
      ),
    );
  }

  // ---------------- 拖拽上传 ----------------

  Future<void> _onFilesDropped(DropDetails details) async {
    _petState.setDragging(false);

    final files = details.items.whereType<DropFileItem>().toList();
    if (files.isEmpty) {
      _showSnack('没有识别到文件，请拖入 txt 文件');
      return;
    }

    final path = files.first.localPath;
    if (path == null) {
      _showSnack('无法读取该文件的本地路径');
      return;
    }
    if (!path.toLowerCase().endsWith('.txt')) {
      _showSnack('只支持 .txt 文本文件');
      return;
    }

    final fileName = path.split(RegExp(r'[\\/]')).last;
    final defaultName = fileName.toLowerCase().endsWith('.txt')
        ? fileName.substring(0, fileName.length - 4)
        : fileName;

    final result = await _askBookInfo(defaultName);
    if (result == null) return;

    final book = result.$1.trim().isEmpty ? defaultName : result.$1.trim();
    final character = result.$2.trim().isEmpty ? book : result.$2.trim();

    await _appState?.injectNovel(path, book, character);
  }

  /// 弹出对话框填写书名与主角名，取消返回 null。
  Future<(String, String)?> _askBookInfo(String defaultName) async {
    final bookController = TextEditingController(text: defaultName);
    final charController = TextEditingController(text: defaultName);
    try {
      return await showDialog<(String, String)>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: const Text('导入小说记忆'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(
                controller: bookController,
                decoration: const InputDecoration(labelText: '书名 / 传记名'),
              ),
              const SizedBox(height: 10),
              TextField(
                controller: charController,
                decoration: const InputDecoration(labelText: '主角名'),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(ctx).pop(),
              child: const Text('取消'),
            ),
            FilledButton(
              onPressed: () => Navigator.of(ctx)
                  .pop((bookController.text, charController.text)),
              child: const Text('开始注入'),
            ),
          ],
        ),
      );
    } finally {
      bookController.dispose();
      charController.dispose();
    }
  }

  void _showSnack(String message) {
    final messenger = ScaffoldMessenger.maybeOf(context);
    messenger?.showSnackBar(SnackBar(
      content: Text(message),
      duration: const Duration(seconds: 3),
    ));
  }

  /// 抽屉布局：两个 360 宽区域，人物与聊天框各占一侧。
  Widget _buildDrawerLayout(AppState state) {
    final avatar = AvatarArea(
      controller: _live2dController,
      onTap: _toggleChat,
      onSecondaryTapDown: (details) =>
          _contextMenu.openRootMenu(context, details),
    );
    final chat = AnimatedBuilder(
      animation: _importController,
      builder: (context, _) => ChatPanel(
        messages: state.messages,
        isImporting: _importController.isImporting,
        onSend: state.sendMessage,
      ),
    );
    final bool chatOnRight = _petState.chatOnRight;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: chatOnRight
          ? [Expanded(child: avatar), Expanded(child: chat)]
          : [Expanded(child: chat), Expanded(child: avatar)],
    );
  }

  // ---------------- 交互：点击 / 拖拽 / 滚轮缩放 ----------------

  Future<void> _toggleChat() async {
    if (_petState.showChat) {
      await _closeChat();
    } else {
      await _openChat();
    }
  }

  /// 展开聊天：窗口拉宽到 720，人物在半屏左侧时向右扩，否则整体左移再扩
  Future<void> _openChat() async {
    final view = View.of(context);
    final screenWidth = view.display.size.width;
    Offset pos;
    try {
      pos = await windowManager.getPosition();
    } catch (e) {
      debugPrint('获取窗口位置失败，默认按左半边处理: $e');
      pos = Offset.zero;
    }
    try {
      final bool chatOnRight = pos.dx < screenWidth / 2;
      final double x = chatOnRight ? pos.dx : pos.dx - _baseWidth;
      if (!mounted) return;
      _petState.openChat(onRight: chatOnRight);
      await windowManager.setBounds(
        Rect.fromLTWH(x, pos.dy, _drawerWidth, _baseHeight),
      );
    } catch (e) {
      debugPrint('展开聊天失败: $e');
    }
  }

  /// 收起聊天：恢复 360x520，若之前整体左移过则把 X 移回原位
  Future<void> _closeChat() async {
    final bool chatOnRight = _petState.chatOnRight;
    _petState.closeChat();
    try {
      final pos = await windowManager.getPosition();
      final double x = chatOnRight ? pos.dx : pos.dx + _baseWidth;
      await windowManager.setBounds(
        Rect.fromLTWH(x, pos.dy, _baseWidth, _baseHeight),
      );
    } catch (e) {
      debugPrint('收起聊天失败: $e');
    }
  }

  void _onPointerSignal(PointerSignalEvent event) {
    if (event is! PointerScrollEvent) return;
    final double dy = event.scrollDelta.dy;
    if (dy == 0) return;
    // 向上滚 → 放大，向下滚 → 缩小，每次 10%
    unawaited(_resizeController.resizeByScroll(
      dy < 0 ? 1.1 : 0.9,
      maxWidthOverride: _petState.showChat ? 960 : null,
    ));
  }

  /// 切换模型：更新数据 + 通知 WebView。
  Future<void> _switchModel(String path) async {
    _modelRegistry.setActiveModel(path);
    await _live2dController.loadModel(path);
  }
}