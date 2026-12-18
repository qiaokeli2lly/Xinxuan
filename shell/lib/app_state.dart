/// 应用状态：ChangeNotifier，维护会话、表情、点击穿透和消息列表。
library;

import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:math';

import 'package:flutter/foundation.dart';

import 'api_client.dart';
import 'core/character_bridge.dart';
import 'models.dart';
import 'session_store.dart';

/// 单条聊天消息。
class ChatMessage {
  final String text;
  final bool isUser;

  /// 为 true 时这是“正在思考...”占位符（用户发消息后立刻出现），
  /// 流式第一帧到达后会被替换为真实回复的第一句。
  final bool isThinking;

  /// 用户随消息附带的本地图片路径（聊天里显示缩略图）。
  final String? imagePath;

  /// 已经保存到后端素材库的图片/表情 URL。
  final String? mediaUrl;

  /// sticker / image；为空表示普通文字消息。
  final String? mediaKind;

  /// 素材显示名，例如“偷偷看着你”。
  final String? mediaName;

  const ChatMessage({
    required this.text,
    required this.isUser,
    this.isThinking = false,
    this.imagePath,
    this.mediaUrl,
    this.mediaKind,
    this.mediaName,
  });
}

class AppState extends ChangeNotifier {
  final ApiClient api;
  final SessionStore store;
  final PetCharBridge petChar;

  AppState({
    ApiClient? api,
    SessionStore? store,
    PetCharBridge? petChar,
  })  : api = api ?? ApiClient(),
        store = store ?? SessionStore(),
        petChar = petChar ?? PetCharBridge();

  String? _sessionId;
  String _currentEmotion = 'calm';
  bool _clickThrough = false;
  final List<ChatMessage> _messages = [];
  final List<MediaItem> _stickerLibrary = [];
  final List<MediaItem> _imageLibrary = [];

  /// 角色名：唯一来源是后端存档名（/state/panel 的 role.name）。
  String _roleName = '她';

  /// 后端心理引擎算出的精确 PAD，UI 用它做数学区间表情映射。
  double _padP = 0.0;
  double _padA = 0.0;

  /// 句间随机停顿用（1.0~1.5 秒）。
  final Random _random = Random();


  /// 主动消息轮询
  Timer? _pollTimer;
  bool _polling = false;

  /// 后端离线静默标志：SocketException 时设为 true，
  /// 轮询间隔从 15s 拉长到 60s，请求成功一次后恢复。
  bool _isBackendOffline = false;

  /// 每次收到主动消息自增，UI 靠它感知并弹出气泡。
  int _proactiveTick = 0;
  String? _lastProactiveText;

  /// 回复流式追加的会话代次：用户每发一次新消息就自增，用于中断旧的追加。
  int _replyGeneration = 0;

  /// 每追加一句回复时触发的回调（由 UI 注入）。
  void Function()? onReplyChunk;

  /// 待确认保存的自定义动作（动作播完后弹出确认框）。
  Map<String, dynamic>? _pendingCustomAction;

  Map<String, dynamic>? get pendingCustomAction => _pendingCustomAction;

  /// 关掉"要不要记住这个动作"的确认框（不保存）。
  void dismissPendingCustomAction() {
    _pendingCustomAction = null;
    notifyListeners();
  }

  /// 确认保存：把大模型画的图纸落到后端，后端会热重载动作库。
  Future<bool> savePendingCustomMotion() async {
    final pending = _pendingCustomAction;
    if (pending == null) return false;
    final name = (pending['name'] as String?) ?? '';
    final motionId = (pending['id'] as String?) ?? '';
    final config = pending['config'];
    try {
      await api.saveCustomMotion(
        name: name,
        config: config is Map<String, dynamic> ? config : <String, dynamic>{},
        motionId: motionId,
      );
      addSystemNotice('【系统】好的，我把「$name」记进身体里了～下次直接做给你看。');
      _pendingCustomAction = null;
      notifyListeners();
      return true;
    } catch (e) {
      addSystemNotice('保存动作失败：$e');
      return false;
    }
  }


  /// 防止 3D 窗未启动时每次动作都重复提醒。
  bool _actionBridgeWarned = false;

  /// 只把语义动作交给独立 3D 角色窗。
  Future<void> _dispatchActionTimeline(Map<String, dynamic> timeline) async {
    final actionId =
        (timeline['action_id'] ?? timeline['motion_id'] ?? '').toString();

    if (actionId.isEmpty) {
      debugPrint('[action] 3D 模式收到无 action_id 的时间轴，已忽略');
      return;
    }
    final accepted = await petChar.playAction(actionId);
    if (accepted) {
      _actionBridgeWarned = false;
      return;
    }
    debugPrint('[action] 3D 角色窗未接收动作: $actionId');
    if (!_actionBridgeWarned) {
      _actionBridgeWarned = true;
      addSystemNotice('【系统】3D 角色窗未连接，动作没有播放。');
    }
  }

  String? get sessionId => _sessionId;
  String get roleName => _roleName;
  String get currentEmotion => _currentEmotion;
  double get padP => _padP;
  double get padA => _padA;
  bool get clickThrough => _clickThrough;
  List<ChatMessage> get messages => List.unmodifiable(_messages);
  List<MediaItem> get stickerLibrary => List.unmodifiable(_stickerLibrary);
  List<MediaItem> get imageLibrary => List.unmodifiable(_imageLibrary);
  int get proactiveTick => _proactiveTick;
  String? get lastProactiveText => _lastProactiveText;


  /// 初始化：苏醒日志 + 加载本地状态 + 预取表情。
  ///
  /// 三步苏醒日志让用户立刻看到反馈，后端 ping 失败也不阻塞。
  Future<void> init() async {
    // ---------- 苏醒第一步 ----------
    _messages.add(const ChatMessage(
      text: '【系统】正在连接核心网络...',
      isUser: false,
    ));
    notifyListeners();

    try {
      _sessionId = await store.loadSessionId();
      _clickThrough = await store.loadClickThrough();
    } catch (e) {
      debugPrint('debug: 读取本地状态失败: $e');
    }

    // ---------- 苏醒第二步：尝试 ping 后端 ----------
    bool backendOk = false;
    try {
      // 用 /state/panel 当 ping：轻量，能返回就说明后端活了；
      // 同时取回当前存档名，UI 里的“她”统一用这个名字。
      final panel = await api.fetchPanel();
      final role = panel['role'];
      if (role is Map && role['name'] is String) {
        final n = (role['name'] as String).trim();
        if (n.isNotEmpty) _roleName = n;
      }
      backendOk = true;
    } catch (e) {
      debugPrint('debug: 后端 ping 失败（将以离线模式继续）: $e');
    }

    if (backendOk) {
      _messages.add(ChatMessage(
        text: '【系统】正在加载$_roleName的心智与记忆库...',
        isUser: false,
      ));
      notifyListeners();
      unawaited(loadMediaLibrary());
    }

    _currentEmotion = 'calm';
    // 启动轮询不阻塞苏醒日志
    _startProactivePolling();

    // ---------- 苏醒第三步 ----------
    await Future.delayed(const Duration(milliseconds: 300));
    _messages.add(ChatMessage(
      text: backendOk
          ? '【系统】加载完成，$_roleName已苏醒！'
          : '【系统】后端暂未就绪，先离线陪你吧～',
      isUser: false,
    ));
    notifyListeners();
  }

  /// 轮询间隔：在线 15s，离线 60s。
  static const _pollIntervalOnline = Duration(seconds: 15);
  static const _pollIntervalOffline = Duration(seconds: 60);

  /// 启动主动消息轮询；[_reschedule] 为 true 表示仅重新设置间隔。
  void _startProactivePolling({bool reschedule = false}) {
    _pollTimer?.cancel();
    final interval =
        _isBackendOffline ? _pollIntervalOffline : _pollIntervalOnline;
    _pollTimer = Timer.periodic(interval, (_) => _pollProactive());
    if (reschedule) {
      debugPrint('debug: 主动轮询间隔切换为 ${interval.inSeconds}s'
          '（offline=$_isBackendOffline）');
    }
  }

  Future<void> _pollProactive() async {
    if (_polling) return;
    _polling = true;
    try {
      final msg = await api.proactive();
      // 请求成功：如果之前是离线状态，恢复并弹出一次系统提示
      if (_isBackendOffline) {
        _isBackendOffline = false;
        _startProactivePolling(reschedule: true);
        unawaited(loadMediaLibrary());
        addSystemNotice('【系统】后端已重新连接，$_roleName回来了～');
      }
      if (!msg.hasMessage || msg.reply.trim().isEmpty) return;
      final generation = _replyGeneration;
      _lastProactiveText = msg.reply;
      _proactiveTick++;
      final emotion =
          msg.emotion.isNotEmpty ? msg.emotion : _emotionForText(msg.reply);
      _currentEmotion = emotion;
      _padP = msg.padP;
      _padA = msg.padA;
      notifyListeners();
      if (msg.action.isNotEmpty) {
        unawaited(_dispatchActionTimeline({'action_id': msg.action}));
      }
      await _streamSentences(
        msg.reply,
        generation,
        speechTurnId: msg.speechTurnId,
      );
    } catch (e) {
      // 连接被拒 / Socket 错误：切换离线状态，静默重连
      final isSocket = e.toString().contains('SocketException') ||
          e.toString().contains('Connection refused') ||
          e.toString().contains('OS Error');
      if (isSocket) {
        if (!_isBackendOffline) {
          _isBackendOffline = true;
          _startProactivePolling(reschedule: true);
          addSystemNotice('【系统】后端服务已断开...将保持静默重连。');
        }
        // 离线期间绝不刷屏（debugPrint 也不打）
      } else {
        // 其他网络/解析错误：只 debugPrint 一次，不疯狂刷屏
        debugPrint('debug: 主动消息轮询失败（非离线类）: ${e.runtimeType}');
      }
    } finally {
      _polling = false;
    }
  }

  /// 发送消息：点击即反馈 + POST /chat + ||| 拆句逐句打字机。
  ///
  /// 彻底移除 SSE：后端接口如果是 404 或协议不匹配，走降级更麻烦，
  /// 直接用最稳的 POST /chat 拿完整 reply，前端逐句渲染一样有打字机效果。
  Future<void> sendMessage(
    String text, {
    String? imagePath,
    String? imageBase64Override,
    ChatMessage? displayMessage,
    String? backendText,
  }) async {
    final trimmed = text.trim();
    final sendText = (backendText ?? trimmed).trim();
    if (trimmed.isEmpty &&
        imagePath == null &&
        imageBase64Override == null &&
        displayMessage == null) {
      return;
    }

    final int generation = ++_replyGeneration;

    // 图片：读成 base64 交给后端识图；读失败就走纯文字。
    String? imageBase64 = imageBase64Override;
    if (imageBase64 == null && imagePath != null) {
      try {
        final bytes = await File(imagePath).readAsBytes();
        imageBase64 = base64Encode(bytes);
      } catch (e) {
        debugPrint('[image] 读取图片失败: $e');
        imageBase64 = null;
      }
    }

    // --- 点击即反馈：立刻插入用户消息 + thinking 占位符 ---
    _messages.add(displayMessage ??
        ChatMessage(
          text: trimmed,
          isUser: true,
          imagePath: imagePath,
        ));
    final int thinkingIndex = _messages.length;
    _messages.add(ChatMessage(
      text: (imagePath != null || imageBase64 != null)
          ? '正在看看这张图...'
          : '正在思考...',
      isUser: false,
      isThinking: true,
    ));
    notifyListeners();

    try {
      final resp = await api.chat(
        sendText,
        sessionId: _sessionId,
        characterBackend: '3d',
        imageBase64: imageBase64,
      );

      // 请求成功：如果之前是离线状态，恢复
      if (_isBackendOffline) {
        _isBackendOffline = false;
        _startProactivePolling(reschedule: true);
        unawaited(loadMediaLibrary());
        addSystemNotice('【系统】后端已重新连接，$_roleName回来了～');
      }

      _sessionId = resp.sessionId;
      await store.saveSessionId(resp.sessionId);

      final emotion = resp.emotion.isNotEmpty
          ? resp.emotion
          : _emotionForText(sendText);
      _currentEmotion = emotion;
      _padP = resp.padP;
      _padA = resp.padA;

      // 动作时间轴：立刻播放，和下面的打字机互不干扰
      final timeline = resp.actionTimeline;
      // ignore: avoid_print
      print('[前端收到 action_timeline]: $timeline');
      if (timeline != null && timeline.isNotEmpty) {
        // 语义动作 ID 走本地 8011；3D 不在线只提示，不回退 2D。
        unawaited(_dispatchActionTimeline(timeline));
      }

      // 音乐指令：交给 3D 角色窗播放/停止。
      if (resp.music == 'play') {
        unawaited(petChar.playMusic(
            track: resp.musicTrack.isEmpty ? null : resp.musicTrack));
      } else if (resp.music == 'stop') {
        unawaited(petChar.stopMusic());
      }

      // 删除 thinking 占位符，然后逐句追加真实回复
      if (generation != _replyGeneration) return;
      if (_messages.length > thinkingIndex &&
          _messages[thinkingIndex].isThinking) {
        _messages.removeAt(thinkingIndex);
      }
      await _streamSentences(
        resp.reply,
        generation,
        speechTurnId: resp.speechTurnId,
      );
    } catch (e) {
      if (generation != _replyGeneration) return;
      // 删除 thinking 占位符
      if (_messages.length > thinkingIndex &&
          _messages[thinkingIndex].isThinking) {
        _messages.removeAt(thinkingIndex);
      }
      final isSocket = e.toString().contains('SocketException') ||
          e.toString().contains('Connection refused') ||
          e.toString().contains('OS Error');
      if (isSocket) {
        if (!_isBackendOffline) {
          _isBackendOffline = true;
          _startProactivePolling(reschedule: true);
          addSystemNotice('【系统】后端服务已断开...稍后重试');
        }
      } else {
        _messages.add(ChatMessage(
          text: '请求失败：$e',
          isUser: false,
        ));
      }
      notifyListeners();
    }
  }

  /// 把 `|||` 分隔的回复逐句追加到消息列表。
  ///
  /// 有语音队列 ID 时，下一句优先等 3D 端播完当前句；角色窗不可用、
  /// 超时或旧后端没有进度时，回退到 1.0~1.5 秒随机停顿。
  ///
  /// 通过 [_replyGeneration] 实现安全中断：用户发新消息时代次自增，
  /// 旧的追加循环会在下一次检查时直接返回，不会把过期回复塞进列表。
  Future<void> _streamSentences(
    String reply,
    int generation, {
    String speechTurnId = '',
  }) async {
    final sentences = reply
        .split('|||')
        .map((s) => s.trim())
        .where((s) => s.isNotEmpty)
        .toList();

    for (var i = 0; i < sentences.length; i++) {
      if (generation != _replyGeneration) return;
      _messages.add(ChatMessage(text: sentences[i], isUser: false));
      notifyListeners();
      // 每加一句触发一次 UI 回调（打字机节奏）。
      onReplyChunk?.call();

      if (i == sentences.length - 1) continue;

      final aligned = await _waitForSpeechSentence(
        speechTurnId: speechTurnId,
        completedSeq: i,
        generation: generation,
      );
      if (generation != _replyGeneration) return;

      if (!aligned) {
        final delayMs = 1000 + _random.nextInt(500);
        await Future.delayed(Duration(milliseconds: delayMs));
      }
    }
  }

  /// 轮询 8011 语音队列，直到 [completedSeq] 对应句子播放/跳过完成。
  ///
  /// 返回 false 表示无法对齐，调用方应使用时间兜底；不把网络异常抛进聊天主链路。
  Future<bool> _waitForSpeechSentence({
    required String speechTurnId,
    required int completedSeq,
    required int generation,
  }) async {
    if (speechTurnId.isEmpty) return false;

    const pollInterval = Duration(milliseconds: 160);
    final matchDeadline = DateTime.now().add(const Duration(seconds: 5));
    Map<String, dynamic>? state;
    bool matched = false;

    while (DateTime.now().isBefore(matchDeadline)) {
      if (generation != _replyGeneration) return false;
      state = await petChar.speechState();
      if (state == null) return false;
      if (state['turnId'] == speechTurnId) {
        matched = true;
        break;
      }
      await Future.delayed(pollInterval);
    }
    if (!matched) return false;

    final completionDeadline = DateTime.now().add(const Duration(seconds: 20));
    while (DateTime.now().isBefore(completionDeadline)) {
      if (generation != _replyGeneration) return false;

      final current = state ?? await petChar.speechState();
      if (current == null) return false;
      if (current['turnId'] != speechTurnId) return false;

      final done = (current['completedSeq'] as num?)?.toInt() ?? -1;
      if (done >= completedSeq) return true;

      // 队列空闲但序号未推进，通常是 skipped 事件丢失；不要无限等待。
      if (current['status'] == 'idle' && current['seq'] == null) {
        return false;
      }

      await Future.delayed(pollInterval);
      state = null;
    }
    return false;
  }

  void toggleClickThrough() {
    _clickThrough = !_clickThrough;
    store.saveClickThrough(_clickThrough);
    notifyListeners();
  }

  /// 追加一条本地系统提示（不经过后端，例如拖拽上传的即时反馈）。
  void addSystemNotice(String text) {
    _messages.add(ChatMessage(text: text, isUser: false));
    notifyListeners();
  }

  /// 拖入一张图片：先存入素材库，再走识图聊天。
  Future<void> sendImage(String path) async {
    final uploaded = await uploadLocalMedia(path, kind: 'image');
    final fileName = path.split(RegExp(r'[\\/]')).last;
    await sendMessage(
      '',
      imagePath: path,
      displayMessage: ChatMessage(
        text: '',
        isUser: true,
        imagePath: path,
        mediaUrl: uploaded?.url,
        mediaKind: 'image',
        mediaName: uploaded?.name ?? fileName,
      ),
    );
  }

  /// 发送一个表情包：表情本身已经存在素材库，不需要再上传。
  Future<void> sendSticker(MediaItem item) async {
    await sendMessage(
      '',
      displayMessage: ChatMessage(
        text: '',
        isUser: true,
        mediaUrl: item.url,
        mediaKind: 'sticker',
        mediaName: item.name,
      ),
      backendText: '（用户发来一个表情包：${item.name}）',
    );
  }

  /// 发送素材库里已经保存的图片。
  Future<void> sendSavedImage(MediaItem item) async {
    try {
      final bytes = await api.downloadMedia(item.url);
      await sendMessage(
        '',
        imageBase64Override: base64Encode(bytes),
        displayMessage: ChatMessage(
          text: '',
          isUser: true,
          mediaUrl: item.url,
          mediaKind: 'image',
          mediaName: item.name,
        ),
      );
    } catch (e) {
      addSystemNotice('【系统】这张图片没能发出去：$e');
    }
  }

  /// 读取后端素材库：内置表情、用户保存的表情、用户保存的图片。
  Future<void> loadMediaLibrary() async {
    try {
      final items = await api.listMedia();
      _stickerLibrary
        ..clear()
        ..addAll(items.where((e) => e.kind == 'sticker'));
      _imageLibrary
        ..clear()
        ..addAll(items.where((e) => e.kind == 'image'));
      notifyListeners();
    } catch (e) {
      debugPrint('[media] 素材库加载失败: $e');
    }
  }

  /// 把本地图片上传到素材库；kind=sticker 时保存为表情包。
  Future<MediaItem?> uploadLocalMedia(
    String path, {
    required String kind,
    String? name,
  }) async {
    try {
      final bytes = await File(path).readAsBytes();
      final fileName = path.split(RegExp(r'[\\/]')).last;
      final item = await api.uploadMedia(
        kind: kind,
        name: name ?? fileName,
        dataBase64: base64Encode(bytes),
      );
      _addMediaItem(item);
      return item;
    } catch (e) {
      debugPrint('[media] 保存素材失败: $e');
      addSystemNotice('【系统】这张${kind == 'sticker' ? '表情包' : '图片'}没存进素材库：$e');
      return null;
    }
  }

  void _addMediaItem(MediaItem item) {
    final target = item.kind == 'sticker' ? _stickerLibrary : _imageLibrary;
    target.removeWhere((e) => e.id == item.id || e.url == item.url);
    target.insert(0, item);
    notifyListeners();
  }

  /// 拖拽上传后直接走 /注入 指令，交给后端后台跑 LangGraph 管线。
  Future<void> injectNovel(String path, String book, String character) async {
    addSystemNotice('收到文件，正在提炼灵魂记忆，请稍候...');
    try {
      final resp = await api.chat(
        '/注入 $path | $book | $character',
        sessionId: _sessionId,
      );
      _sessionId = resp.sessionId;
      await store.saveSessionId(resp.sessionId);
      _messages.add(ChatMessage(text: resp.reply, isUser: false));
      notifyListeners();
    } catch (e) {
      addSystemNotice('注入指令发送失败：$e');
    }
  }

  /// 导入外部聊天记录/记忆文本。
  ///
  /// [importType] 决定来源分类：user_history / agent_lore / knowledge。
  /// [initialHint] 可自定义触发时的系统提示语（默认通用提示）。
  /// 成功返回 null；失败返回错误文案，由 UI 决定是否弹 Snackbar。
  Future<String?> importMemory({
    required String type,
    required String content,
    String mode = 'full',
    String importType = 'agent_lore',
    String? initialHint,
  }) async {
    addSystemNotice(initialHint ??
        '【系统提示】$_roleName正在努力阅读你的历史记录，她现在可能有点晕...');
    try {
      final result = await api.importMemory(
          type: type, content: content, mode: mode, importType: importType);
      final message = (result['message'] as String?) ?? '后台正在提取记忆...';
      addSystemNotice('【系统】$message');
      return null;
    } catch (e) {
      final error = '$e';
      debugPrint('debug: 导入记忆失败: $error');
      addSystemNotice('导入失败：$error');
      return error;
    }
  }

  void clearConversation() {
    // 清空会话时作废尚在逐句追加的旧回复
    _replyGeneration++;
    _messages.clear();
    notifyListeners();
  }

  /// 切换表情（供 UI 主动切换）。
  Future<void> setEmotion(String emotionTag) async {
    _currentEmotion = emotionTag;
    notifyListeners();
  }

  /// 表情切换规则。
  String _emotionForText(String text) {
    if (_containsAny(text, const ['开心', '高兴', '哈哈'])) return 'happy';
    if (_containsAny(text, const ['难过', '担心'])) return 'caring';
    if (_containsAny(text, const ['疑惑', '不懂'])) return 'confused';
    if (_containsAny(text, const ['累', '困'])) return 'tired';
    if (_containsAny(text, const ['认真', '重要'])) return 'focused';
    return 'calm';
  }

  bool _containsAny(String text, List<String> keys) {
    return keys.any((k) => text.contains(k));
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    super.dispose();
  }
}
