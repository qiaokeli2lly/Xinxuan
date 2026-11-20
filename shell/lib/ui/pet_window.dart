// window_manager 的 0.5.x 兼容 API：windowManager.startDragging 等。
// ignore_for_file: deprecated_member_use
/// 桌宠窗口：人物区域固定 360x520，点击人物后窗口拉宽到 720，
/// 按人物在屏幕左右半边决定聊天框出现在左侧还是右侧的抽屉里。
library;

import 'dart:async';
import 'dart:convert';

import 'package:desktop_drop/desktop_drop.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';
import 'package:window_manager/legacy.dart';
import 'package:webview_windows/webview_windows.dart';

import '../app_state.dart';
import '../core/live2d_controller.dart';
import 'dialogs/panels.dart';

/// 基础窗口尺寸（仅人物）
const double _baseWidth = 360;
const double _baseHeight = 520;

/// 抽屉展开后的窗口宽度（人物 360 + 聊天 360）
const double _drawerWidth = 720;

/// 聊天框浮层：高 350，距底部 30（视觉上落在人物胸口/大腿位置）
const double _panelHeight = 350;
const double _panelBottom = 30;

/// 滚轮缩放的窗口尺寸上下限
const double _minWindowWidth = 200;
const double _minWindowHeight = 300;
const double _maxWindowWidth = 600;
const double _maxWindowHeight = 800;

class PetWindow extends StatefulWidget {
  const PetWindow({super.key});

  @override
  State<PetWindow> createState() => _PetWindowState();
}

class _PetWindowState extends State<PetWindow> {
  final TextEditingController _input = TextEditingController();
  final WebviewController _webview = WebviewController();
  late final Live2DController _live2d = Live2DController(_webview);

  /// AI 回复中的表情包标记，例如 [sticker:偷偷看着你]
  static final RegExp _stickerPattern = RegExp(r'\[sticker:(.*?)\]');

  bool showChat = false;
  bool _webviewReady = false;

  /// 聊天框是否渲染在人物右侧（窗口在屏幕左半边时为 true）
  bool _chatOnRight = true;

  /// 防止滚轮连续触发时并发 setSize
  bool _resizingWindow = false;

  /// 展开聊天前人物所在位置，收起时据此还原
  Offset? _avatarOrigin;

  AppState? _appState;
  int _lastProactiveTick = 0;
  String _lastEmotion = '';
  double _lastPadP = 0.0;
  double _lastPadA = 0.0;
  bool _dragging = false;
  String? _bubble;
  Timer? _bubbleTimer;

  /// 记忆导入进度：每 5 秒轮询一次 /memory/status
  Timer? _importPollTimer;
  bool _importing = false;

  // Live2D 模型配置（从 assets/live2d/models_config.json 读取）
  final List<Map<String, String>> _models = [];
  String _activeModelPath = '';

  @override
  void initState() {
    super.initState();
    _initWebView();
    _loadLive2DConfig();
  }

  Future<void> _loadLive2DConfig() async {
    // 优先从后端拿真实可用的模型列表（后端会扫描并剔除磁盘上已删除的幽灵模型）
    final bool loaded = await _refreshModelsFromBackend();
    if (loaded) return;
    // 后端没起来时回退到本地打包的旧配置
    try {
      final raw = await rootBundle.loadString(
        'assets/live2d/models_config.json');
      final map = jsonDecode(raw) as Map<String, dynamic>;
      final models = (map['models'] as List? ?? []).map((e) {
        final m = e as Map<String, dynamic>;
        return <String, String>{
          'name': m['name'].toString(),
          'path': m['path'].toString(),
        };
      }).toList();
      if (!mounted) return;
      setState(() {
        _models
          ..clear()
          ..addAll(models);
        _activeModelPath = map['active_model']?.toString() ??
            (models.isNotEmpty ? models.first['path']! : '');
      });
    } catch (e) {
      debugPrint('加载 models_config.json 失败: $e');
    }
  }

  /// 调后端 /models/list 刷新模型列表；当前模型被删时自动回退到第一个可用模型。
  /// 返回 true 表示刷新成功（列表非空）。
  Future<bool> _refreshModelsFromBackend() async {
    final api = _appState?.api;
    if (api == null) return false;
    try {
      final data = await api.listModels();
      final models = (data['models'] as List? ?? []).map((e) {
        final m = e as Map<String, dynamic>;
        return <String, String>{
          'name': m['name'].toString(),
          'path': m['path'].toString(),
        };
      }).toList();
      if (models.isEmpty) return false;
      final backendActive = data['active_model']?.toString() ?? '';
      String? fallback;
      if (!mounted) return true;
      setState(() {
        _models
          ..clear()
          ..addAll(models);
        final bool currentValid =
            _models.any((m) => m['path'] == _activeModelPath);
        if (!currentValid) {
          final bool backendValid = _models
              .any((m) => m['path'] == backendActive);
          _activeModelPath = backendValid
              ? backendActive
              : _models.first['path']!;
          fallback = _activeModelPath;
        }
      });
      // 当前皮囊已被删除：立即把 WebView 切到兜底模型
      if (fallback != null && _webviewReady) {
        await _live2d.loadModel(fallback!);
      }
      return true;
    } catch (e) {
      debugPrint('debug: 刷新模型列表失败: $e');
      return false;
    }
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
    _live2d.nudge();
  }

  /// 播放后端合成的动作时间轴（WebView 未就绪时静默忽略）。
  void _playActionTimeline(Map<String, dynamic> timeline) {
    if (!_webviewReady) return;
    _live2d.playTimeline(timeline);
  }

  /// 自定义动作确认框是否正在显示（防止重复弹）。
  bool _customDialogShowing = false;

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
  ///
  /// - P > 0.3 且 A > 0.3 → 开心
  /// - P < -0.3 且 A > 0.3 → 生气/惊吓
  /// - P < -0.3 且 A < -0.3 → 难过
  /// 数值全为 0（如指令类回复）时退回 emotion 字符串兜底。
  Future<void> _applyMoodToLive2D(
      double p, double a, String emotion) async {
    if (!_webviewReady) return;
    await _live2d.applyMood(p, a, emotion);
  }

  void _showBubble(String text) {
    if (text.trim().isEmpty) return;
    _bubbleTimer?.cancel();
    setState(() => _bubble = text);
    _bubbleTimer = Timer(const Duration(seconds: 6), () {
      if (mounted) setState(() => _bubble = null);
    });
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

  Future<void> _initWebView() async {
    try {
      // 启动参数必须在 initialize() 之前注入；WebView 环境全进程只初始化一次
      try {
        await WebviewController.initializeEnvironment(
          additionalArguments: '--enable-transparent-visuals --disable-gpu',
        );
      } catch (e) {
        debugPrint('debug: WebView 环境已初始化，跳过参数注入: $e');
      }
      await _webview.initialize();
      await _webview.setBackgroundColor(Colors.transparent);
      await _webview.loadUrl(
        'http://127.0.0.1:8080/index.html',
      );
      if (!mounted) return;
      setState(() => _webviewReady = true);
    } catch (e) {
      debugPrint('debug: WebView 初始化失败: $e');
    }
  }

  @override
  void dispose() {
    _importPollTimer?.cancel();
    _bubbleTimer?.cancel();
    _appState?.removeListener(_onStateChanged);
    _live2d.dispose();
    _webview.dispose();
    _input.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();

    // 拖拽上传：外层 DropTarget + 内层 Listener（滚轮缩放）互不干扰
    return DropTarget(
      onEnter: (_) => setState(() => _dragging = true),
      onLeave: () {
        if (_dragging) setState(() => _dragging = false);
      },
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
                  child:
                      showChat ? _buildDrawerLayout(state) : _buildAvatarArea(),
                ),
                // 拖入高亮反馈
                if (_dragging)
                  Positioned.fill(
                    child: IgnorePointer(
                      child: Container(
                        decoration: BoxDecoration(
                          color: const Color(0x332196F3),
                          border: Border.all(
                            color: const Color(0xFF2196F3),
                            width: 3,
                          ),
                        ),
                        alignment: Alignment.center,
                        child: const Text(
                          '松开鼠标，导入 txt 小说',
                          style: TextStyle(
                            fontSize: 16,
                            color: Color(0xFF1565C0),
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ),
                  ),
            // 主动消息 / 情绪变化气泡
            if (_bubble != null)
              Positioned(
                top: 12,
                left: 12,
                right: 12,
                child: IgnorePointer(
                  child: Container(
                    padding: const EdgeInsets.symmetric(
                        horizontal: 14, vertical: 10),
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
                      _bubble!,
                      textAlign: TextAlign.center,
                      style: const TextStyle(
                        fontSize: 13,
                        color: Colors.black87,
                      ),
                    ),
                  ),
                ),
              ),
          ],
            ),
          ),
        ),
      ),
    );
  }

  // ---------------- 拖拽上传 ----------------

  Future<void> _onFilesDropped(DropDetails details) async {
    setState(() => _dragging = false);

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
    final defaultName =
        fileName.toLowerCase().endsWith('.txt')
            ? fileName.substring(0, fileName.length - 4)
            : fileName;

    final result = await _askBookInfo(defaultName);
    if (result == null) return;

    final book = result.$1.trim().isEmpty ? defaultName : result.$1.trim();
    final character =
        result.$2.trim().isEmpty ? book : result.$2.trim();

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

  /// 📊 状态面板：毛玻璃 Dialog，简化版。
  Future<void> _showPanelDialog() async {
    showDialog<void>(
      context: context,
      barrierColor: Colors.black26,
      builder: (_) => materialWrap(
        StatusPanelDialog(api: _appState?.api),
      ),
    );
  }

  /// 📂 角色与存档管理大弹窗。
  Future<void> _showSaveManagerDialog() async {
    await _refreshModelsFromBackend();
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      barrierColor: Colors.black26,
      builder: (_) => materialWrap(
        SaveManagerDialog(
          api: _appState?.api,
          models: List<Map<String, String>>.from(_models),
          activeModelPath: _activeModelPath,
          onSwitchModel: _switchModel,
        ),
      ),
    );
  }

  /// ⚖️ 性格微调快捷弹窗。
  Future<void> _showPersonalityTweakDialog() async {
    showDialog<void>(
      context: context,
      barrierColor: Colors.black26,
      builder: (_) => materialWrap(
        PersonalityTweakDialog(api: _appState?.api),
      ),
    );
  }

  /// 📚 记忆档案馆：展示历史导入记录与影响。
  Future<void> _showMemoryArchiveDialog() async {
    await showDialog<void>(
      context: context,
      barrierColor: Colors.black26,
      builder: (_) => materialWrap(
        MemoryArchiveDialog(api: _appState?.api),
      ),
    );
  }

  /// 抽屉布局：两个 360 宽区域，人物与聊天框各占一侧。
  Widget _buildDrawerLayout(AppState state) {
    final Widget avatar = _buildAvatarArea();
    final Widget chat = _buildChatPanel(state);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: _chatOnRight
          ? [Expanded(child: avatar), Expanded(child: chat)]
          : [Expanded(child: chat), Expanded(child: avatar)],
    );
  }

  // ---------------- 交互：点击 / 拖拽 / 滚轮缩放 ----------------

  Future<void> _toggleChat() async {
    if (showChat) {
      await _closeChat();
    } else {
      await _openChat();
    }
  }

  /// 展开聊天：窗口拉宽到 720，人物在半屏左侧时向右扩，否则整体左移再扩
  Future<void> _openChat() async {
    // 屏幕宽度（逻辑像素）：Display.size 是物理像素，需除以缩放比才能与
    // windowManager 的逻辑坐标比较，否则缩放屏上左右侧判断会出错。
    final view = View.of(context);
    final double dpr = view.devicePixelRatio;
    final double screenWidth = view.display.size.width / dpr;
    final double screenHeight = view.display.size.height / dpr;
    // getPosition 单独 try-catch：失败时默认判定为「在左半边」，聊天框放右边，
    // 绝不因取不到窗口位置而打不开聊天框。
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
      // 夹紧到屏幕内，保证拉宽后聊天框完整可见
      final double maxX = (screenWidth - _drawerWidth).clamp(0.0, double.infinity);
      final double maxY = (screenHeight - _baseHeight).clamp(0.0, double.infinity);
      final double clampedX = x.clamp(0.0, maxX);
      final double clampedY = pos.dy.clamp(0.0, maxY);
      if (!mounted) return;
      setState(() {
        _chatOnRight = chatOnRight;
        _avatarOrigin = Offset(pos.dx, pos.dy);
        showChat = true;
      });
      await windowManager.setBounds(
        Rect.fromLTWH(clampedX, clampedY, _drawerWidth, _baseHeight),
      );
    } catch (e) {
      debugPrint('展开聊天失败: $e');
    }
  }

  /// 收起聊天：恢复 360x520，回到展开前人物所在位置
  Future<void> _closeChat() async {
    final Offset? origin = _avatarOrigin;
    setState(() => showChat = false);
    try {
      if (origin != null) {
        await windowManager.setBounds(
          Rect.fromLTWH(origin.dx, origin.dy, _baseWidth, _baseHeight),
        );
      } else {
        final pos = await windowManager.getPosition();
        final double x = _chatOnRight ? pos.dx : pos.dx + _baseWidth;
        await windowManager.setBounds(
          Rect.fromLTWH(x, pos.dy, _baseWidth, _baseHeight),
        );
      }
    } catch (e) {
      debugPrint('收起聊天失败: $e');
    }
  }

  void _onPointerSignal(PointerSignalEvent event) {
    if (event is! PointerScrollEvent) return;
    final double dy = event.scrollDelta.dy;
    if (dy == 0) return;
    // 向上滚 → 放大，向下滚 → 缩小，每次 10%
    _resizeByScroll(dy < 0 ? 1.1 : 0.9);
  }

  Future<void> _resizeByScroll(double factor) async {
    if (_resizingWindow) return;
    _resizingWindow = true;
    try {
      final size = await windowManager.getSize();
      // 抽屉展开时窗口本身已有 720 宽，上限相应放宽
      final double maxWidth = showChat ? 960 : _maxWindowWidth;
      final width = (size.width * factor).clamp(_minWindowWidth, maxWidth);
      final height =
          (size.height * factor).clamp(_minWindowHeight, _maxWindowHeight);
      // WebView 的 resizeTo: window 会自动适配模型大小
      await windowManager.setSize(Size(width, height));
    } catch (e) {
      debugPrint('窗口缩放失败: $e');
    } finally {
      _resizingWindow = false;
    }
  }

  // ---------------- 右键菜单（多级分类）----------------

  Future<void> _openModelMenu(TapDownDetails details) async {
    if (!_webviewReady) return;
    final RenderBox overlayBox =
        Overlay.of(context).context.findRenderObject() as RenderBox;
    final RelativeRect position = RelativeRect.fromRect(
      Rect.fromPoints(
        details.globalPosition,
        details.globalPosition,
      ),
      Offset.zero & overlayBox.size,
    );

    // 从 JS 取当前模型的动作/表情列表（复用原有逻辑）
    final lists = await _live2d.availableLists();
    List<String> motions = lists.motions;
    List<String> expressions = lists.expressions;
    if (!mounted) return;

    // 检查人格是否为默认值（红点）
    bool isBlank = true;
    try {
      final api = _appState?.api;
      if (api != null) {
        final data = await api.listSaves();
        isBlank = (data['personality_is_blank'] as bool?) ?? true;
      }
    } catch (_) {}
    if (!mounted) return;

    // ========== 一级菜单 ==========
    final List<PopupMenuEntry<Object>> entries = [
      PopupMenuItem<Object>(value: ('panel', ''), child: Text('📊 状态面板')),
      PopupMenuItem<Object>(value: ('toggle_chat', ''), child: Text('💬 展开/收起聊天')),
      const PopupMenuDivider(),
      PopupMenuItem<Object>(
        value: ('memory_root', ''),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text('🧠 记忆与灵魂'),
            if (isBlank) ...[
              const SizedBox(width: 6),
              const Text('🔴(未完善)',
                  style: TextStyle(fontSize: 10, color: Colors.redAccent)),
            ],
            const SizedBox(width: 4),
            const Icon(Icons.chevron_right, size: 16, color: Colors.grey),
          ],
        ),
      ),
      PopupMenuItem<Object>(
        value: ('avatar_root', ''),
        child: const Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text('🎭 形象与动作'),
            SizedBox(width: 4),
            Icon(Icons.chevron_right, size: 16, color: Colors.grey),
          ],
        ),
      ),
      const PopupMenuDivider(),
      PopupMenuItem<Object>(
        value: ('quit', ''),
        child: const Text('❌ 退出', style: TextStyle(color: Colors.grey)),
      ),
    ];

    final Object? result = await showMenu<Object>(
      context: context, position: position, items: entries);
    if (!mounted || result is! (String, String)) return;
    final (kind, name) = result;

    switch (kind) {
      case 'panel':
        await _showPanelDialog();
      case 'toggle_chat':
        _toggleChat();
      case 'memory_root':
        await _openMemoryRootMenu(position, isBlank: isBlank);
      case 'avatar_root':
        await _openAvatarRootMenu(position, motions, expressions);
      case 'quit':
        // 关闭窗口（桌面端）
        try {
          await windowManager.close();
        } catch (_) {}
    }
  }

  // -------- 二级菜单：记忆与灵魂 --------
  Future<void> _openMemoryRootMenu(RelativeRect position,
      {required bool isBlank}) async {
    final entries = <PopupMenuEntry<Object>>[];
    if (isBlank) {
      entries.add(const PopupMenuItem<Object>(
        enabled: false,
        value: 'memory_warning',
        child: Text('⚠️ 角色还未塑造，请点击下方"导入设定"！',
            style: TextStyle(color: Colors.orangeAccent, fontSize: 11)),
      ));
      entries.add(const PopupMenuDivider());
    }
    entries.addAll(const [
      PopupMenuItem<Object>(value: 'memory_import',
          child: ListTile(leading: Icon(Icons.download, size: 20),
              title: Text('📥 导入记忆'), dense: true, contentPadding: EdgeInsets.zero)),
      PopupMenuItem<Object>(value: 'memory_archive',
          child: ListTile(leading: Icon(Icons.auto_stories, size: 20),
              title: Text('📚 记忆档案馆'), dense: true, contentPadding: EdgeInsets.zero)),
      PopupMenuItem<Object>(value: 'save_manage',
          child: ListTile(leading: Icon(Icons.save_alt, size: 20),
              title: Text('📂 角色与存档管理'), dense: true, contentPadding: EdgeInsets.zero)),
      PopupMenuItem<Object>(value: 'personality_tweak',
          child: ListTile(leading: Icon(Icons.tune, size: 20),
              title: Text('⚖️ 性格微调'), dense: true, contentPadding: EdgeInsets.zero)),
    ]);

    final Object? choice = await showMenu<Object>(
      context: context, position: position, items: entries);
    if (!mounted || choice is! String) return;

    switch (choice) {
      case 'memory_import':
        await _openMemoryImportMenu(position);
      case 'memory_archive':
        await _showMemoryArchiveDialog();
      case 'save_manage':
        await _showSaveManagerDialog();
      case 'personality_tweak':
        await _showPersonalityTweakDialog();
    }
  }

  // -------- 二级菜单：形象与动作（复用原有 Live2D 逻辑） --------
  Future<void> _openAvatarRootMenu(
      RelativeRect position, List<String> motions, List<String> expressions) async {
    // 打开“切换模型”菜单前，强制刷新一次后端模型列表，确保不显示已被删除的模型
    await _refreshModelsFromBackend();
    if (!mounted) return;

    final entries = <PopupMenuEntry<Object>>[];

    // 切换模型（复用原有模型列表逻辑）
    entries.add(const PopupMenuItem<Object>(
        enabled: false, value: 'avatar_section_model',
        child: Text('🔄 切换模型',
            style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13))));
    for (final m in _models) {
      final bool isActive = m['path'] == _activeModelPath;
      entries.add(PopupMenuItem<Object>(
        value: ('model', m['path']!),
        child: Row(children: [
          if (isActive)
            const Icon(Icons.check, size: 16, color: Colors.pinkAccent)
          else
            const SizedBox(width: 16),
          const SizedBox(width: 4),
          Expanded(child: Text(m['name']!)),
        ]),
      ));
    }

    // 播放动作
    entries.add(const PopupMenuDivider());
    entries.add(const PopupMenuItem<Object>(
        enabled: false, value: 'avatar_section_motion',
        child: Text('🎬 播放动作',
            style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13))));
    if (motions.isEmpty) {
      entries.add(const PopupMenuItem<Object>(
          enabled: false, value: 'avatar_no_motion',
          child: Text('该模型无动作', style: TextStyle(fontSize: 12, color: Colors.grey))));
    } else {
      for (final motion in motions) {
        entries.add(PopupMenuItem<Object>(
            value: ('motion', motion), child: Text(motion)));
      }
    }

    // 切换表情
    entries.add(const PopupMenuDivider());
    entries.add(const PopupMenuItem<Object>(
        enabled: false, value: 'avatar_section_expr',
        child: Text('😊 切换表情',
            style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13))));
    if (expressions.isEmpty) {
      entries.add(const PopupMenuItem<Object>(
          enabled: false, value: 'avatar_no_expr',
          child: Text('该模型无表情', style: TextStyle(fontSize: 12, color: Colors.grey))));
    } else {
      for (final exp in expressions) {
        entries.add(PopupMenuItem<Object>(
            value: ('expression', exp), child: Text(exp)));
      }
    }

    final Object? result = await showMenu<Object>(
      context: context, position: position, items: entries);
    if (!mounted || result is! (String, String)) return;
    final (kind, name) = result;
    switch (kind) {
      case 'model':
        await _switchModel(name);
      case 'motion':
        await _live2d.playMotion(name);
      case 'expression':
        await _live2d.setExpression(name);
    }
  }

  /// 二级菜单：先选记忆来源类型。
  Future<void> _openMemoryImportMenu(RelativeRect position) async {
    const userHistory = 'type:user_history';
    const agentLore = 'type:agent_lore';
    const knowledge = 'type:knowledge';

    final Object? choice = await showMenu<Object>(
      context: context,
      position: position,
      items: const [
        PopupMenuDivider(),
        PopupMenuItem<Object>(
          enabled: false,
          value: 'section:memory-type',
          child: Text('选择导入来源',
              style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
        ),
        PopupMenuItem<Object>(
          value: userHistory,
          child: ListTile(
            leading: Icon(Icons.person, size: 20, color: Colors.blueAccent),
            title: Text('👤 导入历史聊天'),
            subtitle: Text('认识我', style: TextStyle(fontSize: 11)),
            contentPadding: EdgeInsets.zero,
            dense: true,
          ),
        ),
        PopupMenuItem<Object>(
          value: agentLore,
          child: ListTile(
            leading: Icon(Icons.theaters, size: 20, color: Colors.pinkAccent),
            title: Text('🎭 导入小说设定'),
            subtitle: Text('塑造角色', style: TextStyle(fontSize: 11)),
            contentPadding: EdgeInsets.zero,
            dense: true,
          ),
        ),
        PopupMenuItem<Object>(
          value: knowledge,
          child: ListTile(
            leading: Icon(Icons.menu_book, size: 20, color: Colors.tealAccent),
            title: Text('📚 导入知识库'),
            subtitle: Text('纯资料', style: TextStyle(fontSize: 11)),
            contentPadding: EdgeInsets.zero,
            dense: true,
          ),
        ),
        PopupMenuDivider(),
      ],
    );
    if (!mounted || choice is! String) return;

    final importType = choice.split(':').last;
    await _openMemorySourceMenu(position, importType);
  }

  /// 三级菜单：选定类型后，选具体的导入方式。
  Future<void> _openMemorySourceMenu(
      RelativeRect position, String importType) async {
    const fromFile = 'from_file';
    const fromFolder = 'from_folder';
    const fromClipboard = 'from_clipboard';
    const fromWebpage = 'from_webpage';
    const fromFileSummary = 'from_file_summary';

    final Object? choice = await showMenu<Object>(
      context: context,
      position: position,
      items: const [
        PopupMenuItem<Object>(
          value: fromFile,
          child: Text('📄 从文件导入'),
        ),
        PopupMenuItem<Object>(
          value: fromFolder,
          child: Text('📁 从文件夹导入（跳过 user 目录）'),
        ),
        PopupMenuItem<Object>(
          value: fromClipboard,
          child: Text('📋 从剪贴板导入'),
        ),
        PopupMenuItem<Object>(
          value: fromFileSummary,
          child: Text('🔒 仅导入脱敏摘要'),
        ),
        PopupMenuItem<Object>(
          value: fromWebpage,
          child: Text('🌐 一键读取网页 (实验性)'),
        ),
      ],
    );
    if (!mounted || choice is! String) return;

    switch (choice) {
      case fromFile:
        await _pickFileAndImport(summary: false, importType: importType);
      case fromFolder:
        await _pickFolderAndImport(importType: importType);
      case fromClipboard:
        await _importFromClipboard(importType: importType);
      case fromFileSummary:
        await _pickFileAndImport(summary: true, importType: importType);
      case fromWebpage:
        await _showWebpageHint();
    }
  }

  /// 导入触发后开始轮询后台状态，直到 is_importing 变回 false。
  void _watchImportProgress() {
    _importPollTimer?.cancel();
    if (mounted) setState(() => _importing = true);
    _importPollTimer = Timer.periodic(const Duration(seconds: 5), (_) {
      _pollImportStatus();
    });
    _pollImportStatus();
  }

  Future<void> _pollImportStatus() async {
    final api = _appState?.api;
    if (api == null) return;
    try {
      final data = await api.memoryStatus();
      if (!mounted) return;
      final bool importing = data['is_importing'] as bool? ?? false;
      if (importing) {
        if (!_importing) setState(() => _importing = true);
        return;
      }
      _importPollTimer?.cancel();
      _importPollTimer = null;
      final bool wasImporting = _importing;
      setState(() => _importing = false);
      if (wasImporting) {
        _appState?.addSystemNotice('【系统】记忆消化完毕！');
      }
    } catch (e) {
      debugPrint('debug: 查询导入状态失败: $e');
    }
  }

  /// 选择文件夹并调用 /memory/import（后端跳过 user 目录，只解析 conversation 子目录）。
  Future<void> _pickFolderAndImport({required String importType}) async {
    try {
      final folderPath = await FilePicker.platform.getDirectoryPath();
      if (folderPath == null || folderPath.isEmpty) return; // 用户取消
      final error = await _appState?.importMemory(
        type: 'folder',
        content: folderPath,
        mode: 'full',
        importType: importType,
        initialHint: '【系统提示】薇薇安正在努力阅读你的历史记录，她现在可能有点晕...',
      );
      if (error != null) {
        _showSnack('文件夹解析失败：$error');
      } else {
        _watchImportProgress();
      }
    } catch (e) {
      debugPrint('debug: 选择文件夹失败: $e');
      _showSnack('文件夹选择失败：$e');
    }
  }

  /// 选择 txt/json 文件并调用 /memory/import。
  Future<void> _pickFileAndImport(
      {required bool summary, required String importType}) async {
    try {
      final picked = await FilePicker.platform.pickFiles(
        type: FileType.custom,
        allowedExtensions: const ['txt', 'json', 'md'],
      );
      final path = picked?.files.single.path;
      if (path == null) return; // 用户取消
      final error = await _appState?.importMemory(
        type: 'file',
        content: path,
        mode: summary ? 'summary' : 'full',
        importType: importType,
      );
      if (error != null) {
        _showSnack('导入失败：$error');
      } else {
        _watchImportProgress();
      }
    } catch (e) {
      debugPrint('debug: 选择文件失败: $e');
      _showSnack('导入失败：$e');
    }
  }

  /// 读取剪贴板文本并导入。
  Future<void> _importFromClipboard({required String importType}) async {
    try {
      final data = await Clipboard.getData(Clipboard.kTextPlain);
      final text = data?.text;
      if (text == null || text.trim().isEmpty) {
        _showSnack('剪贴板里没有可导入的文本');
        return;
      }
      final error = await _appState?.importMemory(
        type: 'clipboard',
        content: text,
        mode: 'full',
        importType: importType,
      );
      if (error != null) {
        _showSnack('导入失败：$error');
      } else {
        _watchImportProgress();
      }
    } catch (e) {
      debugPrint('debug: 读取剪贴板失败: $e');
      _showSnack('导入失败：$e');
    }
  }

  /// 实验性网页读取：只给指引，不做网络抓取。
  Future<void> _showWebpageHint() async {
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('一键读取网页 (实验性)'),
        content: const Text(
          '请使用浏览器插件导出聊天记录，然后用「从文件导入」。',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('知道了'),
          ),
        ],
      ),
    );
  }

  Future<void> _switchModel(String path) async {
    setState(() => _activeModelPath = path);
    await _live2d.loadModel(path);
  }

  // ---------------- Live2D WebView（铺满整窗） ----------------

  Widget _buildAvatarArea() {
    return GestureDetector(
      behavior: HitTestBehavior.opaque,
      onTap: _toggleChat,
      onPanStart: (_) => windowManager.startDragging(),
      onSecondaryTapDown: _openModelMenu,
      child: _webviewReady
          ? Container(
              // 透明容器，避免任何底色形成方框
              color: Colors.transparent,
              child: Webview(
                _webview,
                permissionRequested: (url, kind, isUserInitiated) async =>
                    WebviewPermissionDecision.deny,
              ),
            )
          : const Center(
              child: SizedBox(
                width: 30,
                height: 30,
                child: CircularProgressIndicator(
                  strokeWidth: 2,
                  color: Colors.white54,
                ),
              ),
            ),
    );
  }

  // ---------------- 聊天面板（悬浮在人物所在区域的胸口位置） ----------------

  Widget _buildChatPanel(AppState state) {
    return LayoutBuilder(
      builder: (context, constraints) {
        // 固定 350 高、距底 30；窗口被滚轮缩小时自动收窄，避免溢出
        final double available = constraints.maxHeight - _panelBottom - 10;
        final double panelHeight = available >= _panelHeight
            ? _panelHeight
            : (available > 100 ? available : 100);
        return Align(
          alignment: Alignment.bottomCenter,
          child: Padding(
            padding: const EdgeInsets.fromLTRB(10, 0, 10, _panelBottom),
            child: SizedBox(
              height: panelHeight,
              width: double.infinity,
              child: Container(
                decoration: BoxDecoration(
                  color: const Color(0xFFFFF0F5), // 浅粉
                  borderRadius: BorderRadius.circular(24),
                ),
                child: Column(
                  children: [
                    if (_importing) _buildImportBanner(),
                    Expanded(child: _buildMessageList(state)),
                    _buildInputRow(state),
                  ],
                ),
              ),
            ),
          ),
        );
      },
    );
  }

  /// 后台导入时的可爱进度横幅（聊天框顶部）。
  Widget _buildImportBanner() {
    return Container(
      margin: const EdgeInsets.fromLTRB(10, 8, 10, 0),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [Color(0xFFFFE4F0), Color(0xFFE8E4FF)],
        ),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: Colors.white.withValues(alpha: 0.85)),
      ),
      child: const Row(children: [
        SizedBox(
          width: 14,
          height: 14,
          child: CircularProgressIndicator(
            strokeWidth: 2,
            color: Colors.pinkAccent,
          ),
        ),
        SizedBox(width: 8),
        Expanded(
          child: Text(
            '🧠 薇薇安正在努力阅读记忆，请稍候...',
            style: TextStyle(fontSize: 11, color: Colors.black87),
          ),
        ),
      ]),
    );
  }

  Widget _buildMessageList(AppState state) {
    final messages = state.messages;
    if (messages.isEmpty) {
      return Center(
        child: Text(
          '点我聊聊天吧~',
          style: TextStyle(color: Colors.grey.shade500),
        ),
      );
    }
    return ListView.builder(
      padding: const EdgeInsets.all(10),
      itemCount: messages.length,
      itemBuilder: (context, index) {
        final ChatMessage msg = messages[index];
        final bool isUser = msg.isUser;
        final String? stickerName = isUser
            ? null
            : _stickerPattern.firstMatch(msg.text)?.group(1)?.trim();
        final String displayText = isUser
            ? msg.text
            : msg.text.replaceAll(_stickerPattern, '').trim();
        final TextStyle textStyle = TextStyle(
          color: isUser ? Colors.blue[800] : Colors.grey[800],
        );

        return Align(
          alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
          child: Container(
            margin: const EdgeInsets.symmetric(vertical: 4),
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
            constraints: const BoxConstraints(maxWidth: 120),
            decoration: BoxDecoration(
              color: isUser
                  ? Colors.blue.shade50
                  : Colors.white.withValues(alpha: 0.9),
              borderRadius: BorderRadius.circular(14),
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (displayText.isNotEmpty) Text(displayText, style: textStyle),
                if (stickerName != null && stickerName.isNotEmpty)
                  Padding(
                    padding: EdgeInsets.only(
                      top: displayText.isNotEmpty ? 6 : 0,
                    ),
                    child: _buildSticker(stickerName),
                  ),
              ],
            ),
          ),
        );
      },
    );
  }

  /// 表情包：后端静态目录 /static/stickers/<表情名>.png，加载失败降级为小图标。
  Widget _buildSticker(String name) {
    final String url = 'http://127.0.0.1:8010/static/stickers/'
        '${Uri.encodeComponent(name)}.png';
    return Image.network(
      url,
      width: 96,
      height: 96,
      fit: BoxFit.contain,
      errorBuilder: (context, error, stack) => Icon(
        Icons.emoji_emotions_outlined,
        size: 32,
        color: Colors.grey.shade400,
      ),
    );
  }

  Widget _buildInputRow(AppState state) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(8, 4, 8, 8),
      child: Row(
        children: [
          Expanded(
            child: TextField(
              controller: _input,
              style: const TextStyle(color: Colors.black87),
              decoration: InputDecoration(
                hintText: '和我说说话吧...',
                hintStyle: TextStyle(color: Colors.grey.shade400),
                filled: true,
                fillColor: Colors.white,
                isDense: true,
                contentPadding:
                    const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                enabledBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide.none,
                ),
                focusedBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide.none,
                ),
              ),
              onSubmitted: (_) => _send(state),
            ),
          ),
          const SizedBox(width: 6),
          IconButton(
            icon: Icon(Icons.send, color: Colors.pink.shade300),
            onPressed: () => _send(state),
          ),
        ],
      ),
    );
  }

  void _send(AppState state) {
    final text = _input.text;
    if (text.trim().isEmpty) return;
    _input.clear();
    state.sendMessage(text);
  }
}

// ---------------- 📚 记忆档案馆 Dialog ----------------

// --- 子组件 ---
