// window_manager 的 0.5.x 兼容 API：windowManager.startDragging 等。
// ignore_for_file: deprecated_member_use
/// 桌宠窗口：只负责聊天面板与胶囊气泡，角色由独立 Electron 3D 窗渲染。
/// “人物区域 360x520，点击人物后窗口拉宽到 720”的旧布局。
library;

import 'dart:async';
import 'dart:io';
import 'dart:math' as math;

import 'package:desktop_drop/desktop_drop.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';
import 'package:window_manager/legacy.dart';

import '../app_state.dart';
import '../chat_window_prefs.dart';
import '../models.dart';
import '../window_geometry.dart';
import 'dialogs/music_panel.dart';
import 'dialogs/model_panel.dart';
import 'dialogs/panels.dart';

class PetWindow extends StatefulWidget {
  const PetWindow({
    super.key,
    this.initialPanelPosition,
  });

  /// 上次展开面板时保存的位置；为空时从胶囊位置向上展开。
  final Offset? initialPanelPosition;

  @override
  State<PetWindow> createState() => _PetWindowState();
}

class _PetWindowState extends State<PetWindow>
    with TickerProviderStateMixin {
  final TextEditingController _input = TextEditingController();
  final FocusNode _inputFocus = FocusNode();

  /// AI 回复中的表情包标记，例如 [sticker:偷偷看着你]
  static final RegExp _stickerPattern = RegExp(r'\[sticker:(.*?)\]');

  /// 3D 模式：胶囊态 / 面板态。
  ChatWindowMode _chatMode = ChatWindowMode.bubble;
  Offset? _panelPosition;
  /// 展开聊天前气泡左上角；收起时回到这里，避免气泡跳到面板左上角。
  Offset? _bubbleOrigin;
  bool _switchingChatMode = false;
  bool _bubbleDragging = false;
  bool _bubbleHovered = false;
  DateTime _suppressBubbleTapUntil = DateTime.fromMillisecondsSinceEpoch(0);
  int _lastReadCount = 0;

  /// 胶囊态自主呼吸/漂浮动画；面板态不跑，省一点 GPU。
  late final AnimationController _bubbleIdle;

  /// 防止滚轮连续触发时并发 setSize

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

  /// 迷你音乐条：面板展开时低频同步 3D 窗播放状态。
  Timer? _musicPollTimer;
  bool _musicBarVisible = false;
  bool _musicPlaying = false;
  bool _musicPaused = false;
  String _musicTitle = '';
  double _musicVolume = 0.85;

  double get _devicePixelRatio => View.of(context).devicePixelRatio;

  @override
  void initState() {
    super.initState();
    _bubbleIdle = AnimationController(
      vsync: this,
      duration: const Duration(milliseconds: 4200),
    );
    _bubbleIdle.repeat();
    // 启动时只显示独立胶囊，点开才展开聊天面板。
    _chatMode = ChatWindowMode.bubble;
    _panelPosition = widget.initialPanelPosition;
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
    _lastReadCount = state.messages.length;
    state.addListener(_onStateChanged);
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

  /// 监听 AppState：主动消息弹气泡，情绪变化切换表情提示。
  void _onStateChanged() {
    final state = _appState;
    if (state == null || !mounted) return;
    if (_chatMode == ChatWindowMode.panel) {
      _lastReadCount = state.messages.length;
    }
    final bool showBubbleOverlay = _chatMode == ChatWindowMode.panel;
    // 自定义动作播完后，询问是否存进记忆
    final pending = state.pendingCustomAction;
    if (pending != null && !_customDialogShowing) {
      _showCustomMotionDialog(pending);
    }
    if (state.proactiveTick != _lastProactiveTick) {
      _lastProactiveTick = state.proactiveTick;
      if (showBubbleOverlay) _showBubble(state.lastProactiveText ?? '');
    } else if (state.currentEmotion != _lastEmotion ||
        state.padP != _lastPadP ||
        state.padA != _lastPadA) {
      _lastEmotion = state.currentEmotion;
      _lastPadP = state.padP;
      _lastPadA = state.padA;
      if (showBubbleOverlay) _showBubble(_emotionLabel(state.currentEmotion));
    }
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

  @override
  void dispose() {
    _bubbleIdle.dispose();
    _importPollTimer?.cancel();
    _bubbleTimer?.cancel();
    _musicPollTimer?.cancel();
    _appState?.removeListener(_onStateChanged);
    _input.dispose();
    _inputFocus.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final state = context.watch<AppState>();
    final Widget body = _chatMode == ChatWindowMode.panel
        ? _buildChatPanel(state)
        : _buildBubble(state);

    // 拖拽上传：外层 DropTarget 兜底，内部手势互不干扰
    return DropTarget(
      onEnter: (_) => setState(() => _dragging = true),
      onLeave: () {
        if (_dragging) setState(() => _dragging = false);
      },
      onDrop: _onFilesDropped,
      child: Material(
          color: Colors.transparent,
          child: Scaffold(
            backgroundColor: Colors.transparent,
            body: ClipRect(
              child: Stack(
                children: [
                  Positioned.fill(child: body),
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
                            '松开鼠标：txt 导入小说，图片给她看',
                            textAlign: TextAlign.center,
                            style: TextStyle(
                              fontSize: 15,
                              color: Color(0xFF1565C0),
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ),
                      ),
                    ),
                  // 主动消息 / 情绪变化气泡：胶囊态不显示，避免盖住 64px 窗口。
                  if (_bubble != null &&
                      _chatMode == ChatWindowMode.panel)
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
      _showSnack('没有识别到文件，拖 txt 或图片进来都行');
      return;
    }

    final path = files.first.localPath;
    if (path == null) {
      _showSnack('无法读取该文件的本地路径');
      return;
    }
    final lower = path.toLowerCase();
    const imageExts = ['.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif'];
    if (imageExts.any(lower.endsWith)) {
      // 图片：直接发给她看，顺手展开面板
      unawaited(_appState?.sendImage(path));
      if (_chatMode == ChatWindowMode.bubble) {
        unawaited(_toggle3DChat());
      }
      return;
    }
    if (!lower.endsWith('.txt')) {
      _showSnack('支持 .txt 文本，或 png / jpg / webp 图片');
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
    await showDialog<void>(
      context: context,
      barrierColor: Colors.black26,
      builder: (_) => materialWrap(
        SaveManagerDialog(api: _appState?.api),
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

  // ---------------- 3D 聊天窗：独立胶囊 / 展开面板 ----------------

  Rect _windowWorkArea() {
    return getWorkAreaLogical(_devicePixelRatio);
  }

  Future<void> _toggle3DChat() async {
    if (_switchingChatMode) return;
    _switchingChatMode = true;
    try {
      if (_chatMode == ChatWindowMode.panel) {
        await _collapse3DChat();
      } else {
        await _expand3DChat();
      }
    } catch (e) {
      debugPrint('debug: 切换聊天窗失败: $e');
    } finally {
      _switchingChatMode = false;
    }
  }

  Future<void> _expand3DChat() async {
    final current = await windowManager.getBounds();
    _bubbleOrigin = current.topLeft;
    final area = _windowWorkArea();
    final saved = _panelPosition;
    final target = clampRectToWorkArea(
      saved == null
          ? Rect.fromLTWH(
              current.left +
                  bubbleWindowSize.width / 2 -
                  panelWindowSize.width / 2,
              current.top + bubbleWindowSize.height - panelWindowSize.height,
              panelWindowSize.width,
              panelWindowSize.height,
            )
          : Rect.fromLTWH(
              saved.dx,
              saved.dy,
              panelWindowSize.width,
              panelWindowSize.height,
            ),
      area,
    );

    // 先保存胶囊位置，再扩窗口；窗口尺寸切换是原子的，内容在下一帧切换。
    await ChatWindowPrefs.saveBubblePosition(current.topLeft);
    await windowManager.setMinimumSize(bubbleWindowSize);
    await windowManager.setResizable(false);
    await windowManager.setBounds(target);
    await _raiseWindow();
    if (!mounted) return;
    setState(() {
      _chatMode = ChatWindowMode.panel;
      _panelPosition = target.topLeft;
      _lastReadCount = _appState?.messages.length ?? 0;
    });
    _bubbleIdle.stop();
    await ChatWindowPrefs.savePanelPosition(target.topLeft);
    await windowManager.focus();
    _focusInputSoon();
    _startMusicPolling();
  }

  Future<void> _collapse3DChat() async {
    final current = await windowManager.getBounds();
    final area = _windowWorkArea();
    final origin = _bubbleOrigin ?? current.topLeft;
    final target = clampRectToWorkArea(
      Rect.fromLTWH(
        origin.dx,
        origin.dy,
        bubbleWindowSize.width,
        bubbleWindowSize.height,
      ),
      area,
    );

    await ChatWindowPrefs.savePanelPosition(current.topLeft);
    await windowManager.setMinimumSize(bubbleWindowSize);
    await windowManager.setResizable(false);
    await windowManager.setBounds(target);
    await _raiseWindow();
    if (!mounted) return;
    setState(() {
      _chatMode = ChatWindowMode.bubble;
      _panelPosition = current.topLeft;
      _bubbleOrigin = target.topLeft;
    });
    _bubbleIdle.repeat();
    _stopMusicPolling();
    await ChatWindowPrefs.saveBubblePosition(target.topLeft);
  }

  Future<void> _raiseWindow() async {
    // 只 setAlwaysOnTop(true) 不会在已置顶的窗口上重新排序；先降再升一次。
    await windowManager.setAlwaysOnTop(false);
    await windowManager.setAlwaysOnTop(true);
  }

  Future<void> _saveBubblePosition() async {
    try {
      final pos = await windowManager.getPosition();
      await ChatWindowPrefs.saveBubblePosition(pos);
    } catch (e) {
      debugPrint('debug: 保存胶囊位置失败: $e');
    }
  }

  Future<void> _savePanelPosition() async {
    // startDragging 是原生拖动，松手后再读位置，给系统窗口移动留一点时间。
    await Future<void>.delayed(const Duration(milliseconds: 250));
    try {
      final pos = await windowManager.getPosition();
      _panelPosition = pos;
      await ChatWindowPrefs.savePanelPosition(pos);
    } catch (e) {
      debugPrint('debug: 保存面板位置失败: $e');
    }
  }

  void _focusInputSoon() {
    Future<void>.delayed(const Duration(milliseconds: 80), () {
      if (mounted && _chatMode == ChatWindowMode.panel) {
        _inputFocus.requestFocus();
      }
    });
  }


  // ---------------- 右键菜单（多级分类）----------------

  Future<void> _openRootMenu(RelativeRect position) async {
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
      PopupMenuItem<Object>(value: ('panel', ''), child: const Text('📊 状态面板')),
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
      const PopupMenuDivider(),
      PopupMenuItem<Object>(
        value: ('model', ''),
        child: const Text('🧍 形象选择'),
      ),
      PopupMenuItem<Object>(
        value: ('voice_studio', ''),
        child: const Text('🎙 音色工坊'),
      ),
      PopupMenuItem<Object>(
        value: ('collapse_chat', ''),
        child: const Text('💬 收起聊天'),
      ),
      PopupMenuItem<Object>(
        value: ('quit_all', ''),
        child: const Text('❌ 退出整个桌宠',
            style: TextStyle(color: Colors.grey)),
      ),
    ];

    final Object? result = await showMenu<Object>(
      context: context, position: position, items: entries);
    if (!mounted || result is! (String, String)) return;
    final (kind, _) = result;

    switch (kind) {
      case 'panel':
        await _showPanelDialog();
        break;
      case 'memory_root':
        await _openMemoryRootMenu(position, isBlank: isBlank);
        break;
      case 'voice_studio':
        await _openVoiceStudio();
        break;
      case 'model':
        await _openModelPanel();
        break;
      case 'collapse_chat':
        await _collapse3DChat();
        break;
      case 'quit_all':
        await _confirmQuitAll();
        break;
    }
  }

  /// 用系统默认浏览器打开音色工坊（后端托管页面）。
  Future<void> _openVoiceStudio() async {
    const url = 'http://127.0.0.1:8010/studio/voice_studio.html';
    try {
      if (Platform.isWindows) {
        await Process.run('rundll32.exe', ['url.dll,FileProtocolHandler', url]);
      } else if (Platform.isMacOS) {
        await Process.run('open', [url]);
      } else {
        await Process.run('xdg-open', [url]);
      }
    } catch (e) {
      if (!mounted) return;
      _showSnack('打开浏览器失败：$e\n$url');
    }
  }

  /// 二次确认后调用后端关闭全部桌宠进程；后端未生效时兜底关本窗。
  Future<void> _confirmQuitAll() async {
    final bool? yes = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('退出整个桌宠？'),
        content: const Text('会同时关闭聊天窗、3D 角色和本地后端。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('再陪我一会'),
          ),
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('全部退出'),
          ),
        ],
      ),
    );
    if (yes != true) return;

    try {
      await _appState?.api.quitPet();
    } catch (_) {
      // 进程可能在响应前就被结束。
    }
    await Future<void>.delayed(const Duration(milliseconds: 1500));
    try {
      await windowManager.close();
    } catch (_) {}
  }

  // -------- 二级菜单：音乐 --------
  Future<void> _openMusicPanel() async {
    final bridge = _appState?.petChar;
    if (bridge == null) {
      _showSnack('3D 角色窗没开，音乐功能不可用');
      return;
    }
    await showDialog<void>(
      context: context,
      builder: (_) => MusicPanelDialog(bridge: bridge),
    );
    if (mounted) unawaited(_refreshMusicState());
  }

  Future<void> _openModelPanel() async {
    final bridge = _appState?.petChar;
    if (bridge == null) {
      _showSnack('3D 角色窗没开，形象选择不可用');
      return;
    }
    await showDialog<void>(
      context: context,
      builder: (_) => ModelPanelDialog(bridge: bridge),
    );
  }

  // -------- 迷你音乐条 --------

  void _startMusicPolling() {
    _musicPollTimer?.cancel();
    unawaited(_refreshMusicState());
    _musicPollTimer = Timer.periodic(const Duration(seconds: 2), (_) {
      unawaited(_refreshMusicState());
    });
  }

  void _stopMusicPolling() {
    _musicPollTimer?.cancel();
    _musicPollTimer = null;
  }

  Future<void> _refreshMusicState() async {
    final bridge = _appState?.petChar;
    if (bridge == null) return;
    final data = await bridge.musicState();
    if (!mounted || data == null) return; // 瞬时超时不隐藏，避免抖动。

    final renderer = data['renderer'];
    final current = data['current'];
    final r = renderer is Map ? renderer : null;
    final c = current is Map ? current : null;

    final playing = r?['playing'] == true;
    final paused = r?['paused'] == true;
    final title = (r?['title'] ?? c?['title'] ?? '').toString();
    final volume = r?['volume'] is num
        ? (r!['volume'] as num).toDouble().clamp(0.0, 1.0)
        : _musicVolume;
    final visible = title.isNotEmpty || c != null || playing;

    setState(() {
      _musicPlaying = playing;
      _musicPaused = paused;
      _musicTitle = title;
      _musicVolume = volume;
      _musicBarVisible = visible;
    });
  }

  Future<void> _runMusicAction(Future<bool> Function() action) async {
    final ok = await action();
    if (!ok && mounted) _showSnack('3D 角色窗没开，音乐控制未生效');
    await _refreshMusicState();
  }

  Widget _buildMusicBar() {
    final bridge = _appState?.petChar;
    return Container(
      margin: const EdgeInsets.fromLTRB(10, 0, 10, 6),
      padding: const EdgeInsets.only(left: 2, right: 8),
      height: 46,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.78),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: const Color(0xFFFFD6E6)),
      ),
      child: Row(
        children: [
          IconButton(
            visualDensity: VisualDensity.compact,
            tooltip: _musicPaused ? '播放' : '暂停',
            icon: Icon(
              _musicPaused
                  ? Icons.play_arrow_rounded
                  : Icons.pause_rounded,
              color: const Color(0xFFE0608E),
            ),
            onPressed: bridge == null
                ? null
                : () => unawaited(_runMusicAction(
                      () => _musicPaused
                          ? bridge.resumeMusic()
                          : bridge.pauseMusic(),
                    )),
          ),
          IconButton(
            visualDensity: VisualDensity.compact,
            tooltip: '下一首',
            icon: const Icon(Icons.skip_next_rounded,
                color: Color(0xFFB06A86)),
            onPressed: bridge == null
                ? null
                : () => unawaited(_runMusicAction(bridge.nextMusic)),
          ),
          IconButton(
            visualDensity: VisualDensity.compact,
            tooltip: '停止',
            icon: const Icon(Icons.stop_rounded, color: Color(0xFFB06A86)),
            onPressed: bridge == null
                ? null
                : () => unawaited(_runMusicAction(bridge.stopMusic)),
          ),
          Expanded(
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => unawaited(_openMusicPanel()),
              child: Text(
                _musicTitle.isEmpty ? '正在播放' : _musicTitle,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(
                  fontSize: 12,
                  color: Color(0xFF6F5060),
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ),
          const Icon(Icons.volume_up_rounded,
              size: 16, color: Color(0xFFB06A86)),
          SizedBox(
            width: 64,
            child: SliderTheme(
              data: SliderTheme.of(context).copyWith(
                trackHeight: 3,
                thumbShape:
                    const RoundSliderThumbShape(enabledThumbRadius: 7),
                overlayShape:
                    const RoundSliderOverlayShape(overlayRadius: 14),
              ),
              child: Slider(
                value: _musicVolume.clamp(0.0, 1.0),
                activeColor: const Color(0xFFFF8FB8),
                inactiveColor: const Color(0xFFFFE0EC),
                onChanged: (v) => setState(() => _musicVolume = v),
                onChangeEnd: (v) {
                  if (bridge != null) {
                    unawaited(_runMusicAction(() => bridge.setMusicVolume(v)));
                  }
                },
              ),
            ),
          ),
        ],
      ),
    );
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

  /// 三级菜单：选定类型后，选常用导入方式；低频批量/帮助收进“高级”。
  Future<void> _openMemorySourceMenu(
      RelativeRect position, String importType) async {
    const fromFile = 'from_file';
    const fromClipboard = 'from_clipboard';
    const fromFileSummary = 'from_file_summary';
    const advanced = 'advanced';

    final Object? choice = await showMenu<Object>(
      context: context,
      position: position,
      items: const [
        PopupMenuItem<Object>(
          value: fromFile,
          child: Text('📄 从文件导入'),
        ),
        PopupMenuItem<Object>(
          value: fromClipboard,
          child: Text('📋 从剪贴板导入'),
        ),
        PopupMenuItem<Object>(
          value: fromFileSummary,
          child: Text('🔒 仅导入脱敏摘要'),
        ),
        PopupMenuDivider(),
        PopupMenuItem<Object>(
          value: advanced,
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text('🧰 高级导入'),
              SizedBox(width: 4),
              Icon(Icons.chevron_right, size: 16, color: Colors.grey),
            ],
          ),
        ),
      ],
    );
    if (!mounted || choice is! String) return;

    switch (choice) {
      case fromFile:
        await _pickFileAndImport(summary: false, importType: importType);
        break;
      case fromClipboard:
        await _importFromClipboard(importType: importType);
        break;
      case fromFileSummary:
        await _pickFileAndImport(summary: true, importType: importType);
        break;
      case advanced:
        await _openAdvancedImportMenu(position, importType);
        break;
    }
  }

  /// 高级导入：批量文件夹 + 网页记录导入帮助。
  Future<void> _openAdvancedImportMenu(
      RelativeRect position, String importType) async {
    const fromFolder = 'from_folder';
    const fromWebpage = 'from_webpage';

    final Object? choice = await showMenu<Object>(
      context: context,
      position: position,
      items: const [
        PopupMenuItem<Object>(
          value: fromFolder,
          child: Text('📁 从文件夹批量导入（跳过 user 目录）'),
        ),
        PopupMenuItem<Object>(
          value: fromWebpage,
          child: Text('🌐 网页聊天导入帮助'),
        ),
      ],
    );
    if (!mounted || choice is! String) return;

    switch (choice) {
      case fromFolder:
        await _pickFolderAndImport(importType: importType);
        break;
      case fromWebpage:
        await _showWebpageHint();
        break;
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
        initialHint: '【系统提示】${_appState?.roleName ?? '她'}正在努力阅读你的历史记录，她现在可能有点晕...',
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

  /// 网页聊天导入帮助：不做直接抓取，只给可行的导出/复制指引。
  Future<void> _showWebpageHint() async {
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('网页聊天怎么导入？'),
        content: const Text(
          '目前不会直接读取网页。\n\n'
          '1. 用浏览器插件把聊天记录导出为 txt/json/md，再用「从文件导入」；\n'
          '2. 或直接复制网页里的对话文字，用「从剪贴板导入」。',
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

  // ---------------- 3D 聊天窗：胶囊态 + 面板顶部栏 ----------------

  int _unreadCount(AppState state) {
    final count = state.messages.length - _lastReadCount;
    return count > 0 ? count : 0;
  }

  Widget _buildBubble(AppState state) {
    final unread = _unreadCount(state);
    return Center(
      child: Semantics(
        button: true,
        label: '点击展开和${state.roleName}的聊天，按住可以拖动',
        child: MouseRegion(
          cursor: SystemMouseCursors.grab,
          onEnter: (_) {
            if (mounted) setState(() => _bubbleHovered = true);
          },
          onExit: (_) {
            if (mounted) setState(() => _bubbleHovered = false);
          },
          child: GestureDetector(
            behavior: HitTestBehavior.opaque,
            onTap: () {
              if (_bubbleDragging ||
                  DateTime.now().isBefore(_suppressBubbleTapUntil)) {
                return;
              }
              unawaited(_toggle3DChat());
            },
            // 折叠态窗口只有 144x144，Flutter 菜单会被裁切；
            // 右键直接展开面板，完整菜单放在面板右上角 ☰。
            onSecondaryTap: () => unawaited(_expand3DChat()),
            onPanStart: (_) {
              _bubbleDragging = true;
              _suppressBubbleTapUntil =
                  DateTime.now().add(const Duration(milliseconds: 350));
              unawaited(windowManager.startDragging());
            },
            onPanEnd: (_) {
              _bubbleDragging = false;
              _suppressBubbleTapUntil =
                  DateTime.now().add(const Duration(milliseconds: 350));
              unawaited(_saveBubblePosition());
            },
            onPanCancel: () {
              _bubbleDragging = false;
            },
            child: AnimatedBuilder(
              animation: _bubbleIdle,
              builder: (context, _) {
                final double phase = _bubbleIdle.value * 2 * math.pi;
                final double wave = math.sin(phase);
                final double beat = 0.5 + 0.5 * math.sin(phase * 2);
                final double hover = _bubbleHovered ? 1 : 0;
                // 每个循环开头来一次很短的“啵”弹跳，其余时间只做呼吸漂浮；
                // 这样桌面常驻时偶尔有活气，又不会一直晃。
                final double bounceWindow =
                    (_bubbleIdle.value / 0.16).clamp(0.0, 1.0);
                final double bounce = _bubbleIdle.value < 0.16
                    ? math.sin(bounceWindow * math.pi)
                    : 0.0;
                final double bob =
                    -4.0 * wave - 2.0 * hover - 6.0 * bounce;
                final double breath =
                    1 + 0.050 * wave + 0.035 * hover + 0.090 * bounce;
                final double haloScale =
                    1.06 + 0.12 * beat + 0.05 * hover + 0.08 * bounce;
                return Transform.translate(
                  offset: Offset(0, bob),
                  child: Transform.rotate(
                    angle: 0.035 * wave,
                    child: Transform.scale(
                      scale: breath,
                      child: SizedBox(
                      width: 76,
                      height: 76,
                      child: Stack(
                        clipBehavior: Clip.none,
                        alignment: Alignment.center,
                        children: [
                          // 呼吸光晕：没有系统方框阴影，只是一圈透明粉光。
                          Transform.scale(
                            scale: haloScale,
                            child: Container(
                              width: 68,
                              height: 68,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                gradient: RadialGradient(
                                  stops: const [0.52, 1.0],
                                  colors: [
                                    const Color(0xFFFFB7D2).withValues(
                                      alpha: 0.16 +
                                          0.12 * beat +
                                          0.08 * hover +
                                          0.08 * bounce,
                                    ),
                                    Colors.transparent,
                                  ],
                                ),
                              ),
                            ),
                          ),
                          Container(
                            width: bubbleVisualSize.width,
                            height: bubbleVisualSize.height,
                            decoration: BoxDecoration(
                              shape: BoxShape.circle,
                              gradient: LinearGradient(
                                begin: Alignment(-1 + 0.18 * wave, -1),
                                end: Alignment(1 - 0.18 * wave, 1),
                                transform: GradientRotation(phase * 0.12),
                                colors: const [
                                  Color(0xFFFFAECD),
                                  Color(0xFFD6B8FF),
                                ],
                              ),
                            ),
                            child: Stack(
                              children: [
                                // 左上高光，让圆球有轻微体积感，不靠白边描边。
                                Positioned(
                                  left: 13,
                                  top: 9,
                                  child: Container(
                                    width: 15,
                                    height: 9,
                                    decoration: BoxDecoration(
                                      color: Colors.white.withValues(
                                        alpha: 0.26,
                                      ),
                                      borderRadius: BorderRadius.circular(8),
                                    ),
                                  ),
                                ),
                                Center(
                                  child: Transform.rotate(
                                    angle: 0.10 * wave + 0.04 * bounce,
                                    child: Transform.scale(
                                      scale: 1 +
                                          0.08 * wave +
                                          0.02 * hover +
                                          0.05 * bounce,
                                      child: const Icon(
                                        Icons.chat_bubble_rounded,
                                        color: Colors.white,
                                        size: 27,
                                      ),
                                    ),
                                  ),
                                ),
                                if (unread > 0)
                                  Positioned(
                                    top: 3,
                                    right: 3,
                                    child: Transform.scale(
                                      scale: 1 + 0.10 * beat,
                                      child: Container(
                                        constraints: const BoxConstraints(
                                          minWidth: 18,
                                        ),
                                        padding: const EdgeInsets.symmetric(
                                          horizontal: 5,
                                          vertical: 2,
                                        ),
                                        decoration: BoxDecoration(
                                          color: const Color(0xFFE94C77),
                                          borderRadius:
                                              BorderRadius.circular(10),
                                        ),
                                        child: Text(
                                          unread > 9 ? '9+' : '$unread',
                                          textAlign: TextAlign.center,
                                          style: const TextStyle(
                                            color: Colors.white,
                                            fontSize: 9,
                                            height: 1.1,
                                            fontWeight: FontWeight.w700,
                                          ),
                                        ),
                                      ),
                                    ),
                                  ),
                              ],
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              );
              },
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildPanelHeader(AppState state) {
    return Container(
      height: 46,
      padding: const EdgeInsets.only(left: 12, right: 4),
      decoration: const BoxDecoration(
        gradient: LinearGradient(
          colors: [Color(0xFFFFF1F6), Color(0xFFF0EFFF)],
        ),
        borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
      ),
      child: Row(
        children: [
          Expanded(
            child: MouseRegion(
              cursor: SystemMouseCursors.grab,
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onPanStart: (_) => unawaited(windowManager.startDragging()),
                onPanEnd: (_) => unawaited(_savePanelPosition()),
                onPanCancel: () => unawaited(_savePanelPosition()),
                child: Row(
                  children: [
                    Container(
                      width: 28,
                      height: 28,
                      decoration: BoxDecoration(
                        color: const Color(0xFFFFC7DD),
                        shape: BoxShape.circle,
                        border: Border.all(
                          color: Colors.white.withValues(alpha: 0.85),
                        ),
                      ),
                      child: const Icon(
                        Icons.auto_awesome,
                        size: 15,
                        color: Colors.white,
                      ),
                    ),
                    const SizedBox(width: 9),
                    Expanded(
                      child: Text(
                        state.roleName,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          color: Color(0xFF6F5060),
                          fontSize: 13,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ),
                    const Text(
                      '拖动顶部可移动',
                      style: TextStyle(
                        color: Color(0xFFA78B9B),
                        fontSize: 10,
                      ),
                    ),
                    const SizedBox(width: 6),
                  ],
                ),
              ),
            ),
          ),
          IconButton(
            visualDensity: VisualDensity.compact,
            tooltip: '音乐',
            icon: Icon(
              (_musicPlaying && !_musicPaused)
                  ? Icons.music_note_rounded
                  : Icons.music_note_outlined,
              color: _musicPlaying
                  ? const Color(0xFFFF5C97)
                  : const Color(0xFF8A6B7B),
            ),
            onPressed: () => unawaited(_openMusicPanel()),
          ),
          Builder(builder: (buttonContext) {
            return IconButton(
              visualDensity: VisualDensity.compact,
              tooltip: '功能菜单',
              icon: const Icon(
                Icons.menu_rounded,
                color: Color(0xFF8A6B7B),
              ),
              onPressed: () {
                final rb = buttonContext.findRenderObject() as RenderBox?;
                final overlay = Overlay.of(context)
                    .context
                    .findRenderObject() as RenderBox?;
                if (rb == null || overlay == null) return;
                final position = RelativeRect.fromRect(
                  Rect.fromPoints(
                    rb.localToGlobal(Offset.zero, ancestor: overlay),
                    rb.localToGlobal(
                      rb.size.bottomRight(Offset.zero),
                      ancestor: overlay,
                    ),
                  ),
                  Offset.zero & overlay.size,
                );
                unawaited(_openRootMenu(position));
              },
            );
          }),
          IconButton(
            visualDensity: VisualDensity.compact,
            tooltip: '收起聊天',
            icon: const Icon(
              Icons.keyboard_arrow_down_rounded,
              color: Color(0xFF8A6B7B),
            ),
            onPressed: () => unawaited(_toggle3DChat()),
          ),
        ],
      ),
    );
  }

  // ---------------- 聊天面板（悬浮在人物所在区域的胸口位置） ----------------

  Widget _buildChatPanel(AppState state) {
    return LayoutBuilder(
      builder: (context, constraints) {
        // 聊天窗自身没有人物区，面板铺满窗口。
        const double bottom = 10;
        final double available = constraints.maxHeight - bottom - 10;
        final double panelHeight =
            available.clamp(100.0, double.infinity).toDouble();
        return Align(
          alignment: Alignment.bottomCenter,
          child: Padding(
            padding: EdgeInsets.fromLTRB(10, 0, 10, bottom),
            child: SizedBox(
              height: panelHeight,
              width: double.infinity,
              child: Container(
                clipBehavior: Clip.antiAlias,
                decoration: BoxDecoration(
                  color: const Color(0xFFFFF0F5), // 浅粉
                  borderRadius: BorderRadius.circular(24),
                ),
                child: Column(
                  children: [
                    _buildPanelHeader(state),
                    if (_importing) _buildImportBanner(),
                    Expanded(child: _buildMessageList(state)),
                    if (_musicBarVisible) _buildMusicBar(),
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
      child: Row(children: [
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
            '🧠 ${_appState?.roleName ?? '她'}正在努力阅读记忆，请稍候...',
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
            constraints: const BoxConstraints(maxWidth: 240),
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
                if (msg.mediaKind == 'sticker' && msg.mediaUrl != null)
                  Padding(
                    padding: EdgeInsets.only(
                      bottom: displayText.isNotEmpty ? 6 : 0,
                    ),
                    child: _buildStickerUrl(msg.mediaUrl!, msg.mediaName),
                  ),
                if (msg.mediaKind != 'sticker' &&
                    (msg.mediaUrl != null || msg.imagePath != null))
                  Padding(
                    padding: EdgeInsets.only(
                      bottom: displayText.isNotEmpty ? 6 : 0,
                    ),
                    child: _buildImageMessage(msg),
                  ),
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

  /// 聊天里的图片：优先加载素材库 URL，失败时回退到本地文件。
  Widget _buildImageMessage(ChatMessage msg) {
    final fallback = msg.imagePath != null
        ? Image.file(
            File(msg.imagePath!),
            width: 180,
            fit: BoxFit.cover,
            errorBuilder: (context, error, stack) => _imagePlaceholder(),
          )
        : _imagePlaceholder();
    final url = msg.mediaUrl;
    if (url == null || url.isEmpty) {
      return ClipRRect(
        borderRadius: BorderRadius.circular(10),
        child: fallback,
      );
    }
    return ClipRRect(
      borderRadius: BorderRadius.circular(10),
      child: Image.network(
        url,
        width: 180,
        fit: BoxFit.cover,
        errorBuilder: (context, error, stack) => fallback,
      ),
    );
  }

  Widget _imagePlaceholder() {
    return Container(
      width: 180,
      height: 90,
      color: Colors.black12,
      alignment: Alignment.center,
      child: const Icon(Icons.broken_image_outlined, color: Colors.grey),
    );
  }

  /// 表情包：优先用素材库里的 URL（内置/自定义都能显示）。
  Widget _buildSticker(String name) {
    final items = _appState?.stickerLibrary ?? const <MediaItem>[];
    for (final item in items) {
      if (item.name == name) return _buildStickerUrl(item.url, item.name);
    }
    final url = 'http://127.0.0.1:8010/static/stickers/'
        '${Uri.encodeComponent(name)}.png';
    return _buildStickerUrl(url, name);
  }

  Widget _buildStickerUrl(String url, String? name) {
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
          IconButton(
            visualDensity: VisualDensity.compact,
            tooltip: '表情包 / 图片',
            icon: Icon(
              Icons.add_circle_outline_rounded,
              color: Colors.pink.shade300,
            ),
            onPressed: () => unawaited(_openMediaPicker(state)),
          ),
          Expanded(
            child: TextField(
              controller: _input,
              focusNode: _inputFocus,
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

  Future<void> _openMediaPicker(AppState state) async {
    await state.loadMediaLibrary();
    if (!mounted) return;
    await showModalBottomSheet<void>(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (ctx) {
        return StatefulBuilder(
          builder: (ctx, setSheetState) {
            final stickers = state.stickerLibrary;
            final images = state.imageLibrary;
            return Container(
              constraints: BoxConstraints(
                maxHeight: MediaQuery.of(ctx).size.height * 0.62,
              ),
              decoration: const BoxDecoration(
                color: Color(0xFFFFF7FA),
                borderRadius: BorderRadius.vertical(top: Radius.circular(24)),
              ),
              child: SafeArea(
                top: false,
                child: SingleChildScrollView(
                  padding: const EdgeInsets.fromLTRB(16, 10, 16, 14),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Center(
                        child: Container(
                          width: 36,
                          height: 4,
                          decoration: BoxDecoration(
                            color: Colors.pink.shade100,
                            borderRadius: BorderRadius.circular(4),
                          ),
                        ),
                      ),
                      const SizedBox(height: 12),
                      Row(
                        children: [
                          const Expanded(
                            child: Text(
                              '素材库',
                              style: TextStyle(
                                fontSize: 15,
                                fontWeight: FontWeight.w600,
                                color: Colors.black87,
                              ),
                            ),
                          ),
                          IconButton(
                            visualDensity: VisualDensity.compact,
                            tooltip: '刷新',
                            icon: Icon(Icons.refresh_rounded,
                                color: Colors.pink.shade300, size: 20),
                            onPressed: () async {
                              await state.loadMediaLibrary();
                              if (ctx.mounted) setSheetState(() {});
                            },
                          ),
                          IconButton(
                            visualDensity: VisualDensity.compact,
                            tooltip: '关闭',
                            icon: const Icon(Icons.close_rounded, size: 20),
                            onPressed: () => Navigator.of(ctx).pop(),
                          ),
                        ],
                      ),
                      const Text(
                        '发出的图片会自动存进素材库；表情包可以反复使用。',
                        style: TextStyle(fontSize: 10.5, color: Color(0xFF8A6B7B)),
                      ),
                      const SizedBox(height: 10),
                      Row(
                        children: [
                          Expanded(
                            child: OutlinedButton.icon(
                              onPressed: () {
                                Navigator.of(ctx).pop();
                                unawaited(_pickImageForChat(state));
                              },
                              icon: const Icon(Icons.image_outlined, size: 18),
                              label: const Text('发送图片'),
                            ),
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: OutlinedButton.icon(
                              onPressed: () {
                                Navigator.of(ctx).pop();
                                unawaited(_pickStickerForChat(state));
                              },
                              icon: const Icon(Icons.add_reaction_outlined,
                                  size: 18),
                              label: const Text('上传表情包'),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 14),
                      const Text(
                        '表情包',
                        style: TextStyle(
                          fontSize: 12,
                          fontWeight: FontWeight.w600,
                          color: Colors.black87,
                        ),
                      ),
                      const SizedBox(height: 6),
                      if (stickers.isEmpty)
                        const Padding(
                          padding: EdgeInsets.symmetric(vertical: 12),
                          child: Text(
                            '素材库还没有表情包，点“上传表情包”加一个。',
                            style: TextStyle(fontSize: 11, color: Colors.grey),
                          ),
                        )
                      else
                        SizedBox(
                          height: 150,
                          child: GridView.builder(
                            padding: EdgeInsets.zero,
                            primary: false,
                            gridDelegate:
                                const SliverGridDelegateWithFixedCrossAxisCount(
                              crossAxisCount: 4,
                              crossAxisSpacing: 8,
                              mainAxisSpacing: 8,
                            ),
                            itemCount: stickers.length,
                            itemBuilder: (context, index) {
                              final item = stickers[index];
                              return InkWell(
                                borderRadius: BorderRadius.circular(12),
                                onTap: () {
                                  Navigator.of(ctx).pop();
                                  unawaited(state.sendSticker(item));
                                },
                                child: Container(
                                  padding: const EdgeInsets.all(4),
                                  decoration: BoxDecoration(
                                    color: Colors.white,
                                    borderRadius: BorderRadius.circular(12),
                                    border: Border.all(
                                      color: Colors.pink.shade50,
                                    ),
                                  ),
                                  child: Image.network(
                                    item.url,
                                    fit: BoxFit.contain,
                                    errorBuilder: (context, error, stack) =>
                                        const Icon(
                                      Icons.emoji_emotions_outlined,
                                      color: Colors.grey,
                                    ),
                                  ),
                                ),
                              );
                            },
                          ),
                        ),
                      if (images.isNotEmpty) ...[
                        const SizedBox(height: 14),
                        const Text(
                          '最近保存的图片',
                          style: TextStyle(
                            fontSize: 12,
                            fontWeight: FontWeight.w600,
                            color: Colors.black87,
                          ),
                        ),
                        const SizedBox(height: 6),
                        SizedBox(
                          height: 78,
                          child: ListView.separated(
                            scrollDirection: Axis.horizontal,
                            itemCount: images.length,
                            separatorBuilder: (_, _) =>
                                const SizedBox(width: 8),
                            itemBuilder: (context, index) {
                              final item = images[index];
                              return GestureDetector(
                                onTap: () {
                                  Navigator.of(ctx).pop();
                                  unawaited(state.sendSavedImage(item));
                                },
                                child: ClipRRect(
                                  borderRadius: BorderRadius.circular(10),
                                  child: Image.network(
                                    item.url,
                                    width: 76,
                                    height: 76,
                                    fit: BoxFit.cover,
                                    errorBuilder:
                                        (context, error, stack) => Container(
                                      width: 76,
                                      height: 76,
                                      color: Colors.black12,
                                      child: const Icon(
                                          Icons.broken_image_outlined,
                                          color: Colors.grey),
                                    ),
                                  ),
                                ),
                              );
                            },
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            );
          },
        );
      },
    );
  }

  Future<void> _pickImageForChat(AppState state) async {
    FilePickerResult? picked;
    try {
      picked = await FilePicker.platform.pickFiles(
        type: FileType.image,
        allowMultiple: false,
      );
    } catch (e) {
      state.addSystemNotice('【系统】打开文件选择器失败：$e');
      return;
    }
    final path = picked?.files.single.path;
    if (path == null || path.isEmpty) return;
    await state.sendImage(path);
  }

  Future<void> _pickStickerForChat(AppState state) async {
    FilePickerResult? picked;
    try {
      picked = await FilePicker.platform.pickFiles(
        type: FileType.image,
        allowMultiple: false,
      );
    } catch (e) {
      state.addSystemNotice('【系统】打开文件选择器失败：$e');
      return;
    }
    final path = picked?.files.single.path;
    if (path == null || path.isEmpty) return;
    final item = await state.uploadLocalMedia(path, kind: 'sticker');
    if (item != null) await state.sendSticker(item);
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
