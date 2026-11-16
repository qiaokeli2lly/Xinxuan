/// 应用状态：ChangeNotifier，维护会话、表情、点击穿透和消息列表。
library;

import 'dart:async';
import 'dart:convert';
import 'dart:math';

import 'package:flutter/foundation.dart';

import 'api_client.dart';
import 'session_store.dart';

/// 单条聊天消息。
class ChatMessage {
  final String text;
  final bool isUser;

  /// 为 true 时这是“正在思考...”占位符（用户发消息后立刻出现），
  /// 流式第一帧到达后会被替换为真实回复的第一句。
  final bool isThinking;

  const ChatMessage({
    required this.text,
    required this.isUser,
    this.isThinking = false,
  });
}

class AppState extends ChangeNotifier {
  final ApiClient api;
  final SessionStore store;

  AppState({ApiClient? api, SessionStore? store})
      : api = api ?? ApiClient(),
        store = store ?? SessionStore();

  String? _sessionId;
  String _currentEmotion = 'calm';
  bool _clickThrough = false;
  final List<ChatMessage> _messages = [];

  /// 后端心理引擎算出的精确 PAD，UI 用它做数学区间表情映射。
  double _padP = 0.0;
  double _padA = 0.0;

  /// 句间随机停顿用（1.0~1.5 秒）。
  final Random _random = Random();

  /// 表情 base64 缓存：emotionTag -> base64 字符串。
  final Map<String, String> _emotionCache = {};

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

  /// 每追加一句回复时触发的动作回调（由 UI 注入，用于联动 Live2D）。
  void Function()? onReplyChunk;

  /// 收到后端动作时间轴时的回调（由 UI 注入，转发给 Live2DController）。
  void Function(Map<String, dynamic> timeline)? onActionTimeline;

  /// 待确认保存的自定义动作（动作播完后弹出确认框）。
  Map<String, dynamic>? _pendingCustomAction;
  Timer? _customPromptTimer;
  bool _disposed = false;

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

  /// 动作播放结束后再等 2 秒，弹出「要存进记忆吗」确认。
  void _scheduleCustomPrompt(Map<String, dynamic> timeline) {
    _customPromptTimer?.cancel();
    final duration = (timeline['duration'] as num?)?.toDouble() ?? 1.5;
    final delayMs = (duration * 1000).round() + 2000;
    _customPromptTimer = Timer(Duration(milliseconds: delayMs), () {
      if (_disposed) return;
      _pendingCustomAction = {
        'name': timeline['custom_name'] ?? '这个动作',
        'id': timeline['motion_id'] ?? '',
        'config': timeline['custom_config'] ?? <String, dynamic>{},
      };
      notifyListeners();
    });
  }

  String? get sessionId => _sessionId;
  String get currentEmotion => _currentEmotion;
  double get padP => _padP;
  double get padA => _padA;
  bool get clickThrough => _clickThrough;
  List<ChatMessage> get messages => List.unmodifiable(_messages);
  int get proactiveTick => _proactiveTick;
  String? get lastProactiveText => _lastProactiveText;

  /// 当前表情的 base64 数据（可能为 null，表示尚未加载）。
  String? get currentAvatarBase64 => _emotionCache[_currentEmotion];

  /// 兼容旧命名。
  String? get currentEmotionBase64 => currentAvatarBase64;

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
      // 用 /state 当 ping：轻量，能返回就说明后端活了
      final _ = await api.fetchPanel();
      backendOk = true;
    } catch (e) {
      debugPrint('debug: 后端 ping 失败（将以离线模式继续）: $e');
    }

    if (backendOk) {
      _messages.add(const ChatMessage(
        text: '【系统】正在加载薇薇安的心智与记忆库...',
        isUser: false,
      ));
      notifyListeners();
    }

    _currentEmotion = 'calm';
    // 表情预取 + 启动轮询都不阻塞苏醒日志，并发跑
    unawaited(_prefetchEmotion('calm'));
    _startProactivePolling();

    // ---------- 苏醒第三步 ----------
    await Future.delayed(const Duration(milliseconds: 300));
    _messages.add(ChatMessage(
      text: backendOk
          ? '【系统】加载完成，薇薇安已苏醒！'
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
        addSystemNotice('【系统】后端已重新连接，薇薇安回来了～');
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
      await _prefetchEmotion(emotion);
      notifyListeners();
      await _streamSentences(msg.reply, generation);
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
  Future<void> sendMessage(String text) async {
    if (text.trim().isEmpty) return;

    final int generation = ++_replyGeneration;

    // --- 点击即反馈：立刻插入用户消息 + thinking 占位符 ---
    _messages.add(ChatMessage(text: text, isUser: true));
    final int thinkingIndex = _messages.length;
    _messages.add(const ChatMessage(
      text: '正在思考...',
      isUser: false,
      isThinking: true,
    ));
    notifyListeners();

    try {
      final resp = await api.chat(text, sessionId: _sessionId);

      // 请求成功：如果之前是离线状态，恢复
      if (_isBackendOffline) {
        _isBackendOffline = false;
        _startProactivePolling(reschedule: true);
        addSystemNotice('【系统】后端已重新连接，薇薇安回来了～');
      }

      _sessionId = resp.sessionId;
      await store.saveSessionId(resp.sessionId);

      final emotion = resp.emotion.isNotEmpty
          ? resp.emotion
          : _emotionForText(text);
      _currentEmotion = emotion;
      _padP = resp.padP;
      _padA = resp.padA;
      unawaited(_prefetchEmotion(emotion));

      // 动作时间轴：立刻播放，和下面的打字机互不干扰
      final timeline = resp.actionTimeline;
      // ignore: avoid_print
      print('[前端收到 action_timeline]: $timeline');
      if (timeline != null && timeline.isNotEmpty) {
        onActionTimeline?.call(timeline);
        // 后端自动固化的动作不再询问；仅旧版现场动作才提示"要记住吗"
        if (timeline['is_custom'] == true && timeline['auto_saved'] != true) {
          _scheduleCustomPrompt(timeline);
        }
      }

      // 删除 thinking 占位符，然后逐句追加真实回复
      if (generation != _replyGeneration) return;
      if (_messages.length > thinkingIndex &&
          _messages[thinkingIndex].isThinking) {
        _messages.removeAt(thinkingIndex);
      }
      await _streamSentences(resp.reply, generation);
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

  /// 把 `|||` 分隔的回复逐句追加到消息列表，句间随机停顿 1.0~1.5 秒。
  ///
  /// 通过 [_replyGeneration] 实现安全中断：用户发新消息时代次自增，
  /// 旧的追加循环会在下一次检查时直接返回，不会把过期回复塞进列表。
  Future<void> _streamSentences(String reply, int generation) async {
    final sentences = reply
        .split('|||')
        .map((s) => s.trim())
        .where((s) => s.isNotEmpty)
        .toList();

    for (var i = 0; i < sentences.length; i++) {
      if (generation != _replyGeneration) return;
      _messages.add(ChatMessage(text: sentences[i], isUser: false));
      notifyListeners();
      // 每加一句触发一次 Live2D 随机微动作（由 UI 注入）。
      onReplyChunk?.call();
      if (i != sentences.length - 1) {
        final delayMs = 1000 + _random.nextInt(500);
        await Future.delayed(Duration(milliseconds: delayMs));
      }
    }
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
        '【系统提示】薇薇安正在努力阅读你的历史记录，她现在可能有点晕...');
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
    await _prefetchEmotion(emotionTag);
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

  /// 预取指定表情并缓存 base64。
  ///
  /// 404、空数据或解析失败一律缓存空字符串，UI 层显示占位图，绝不抛异常。
  Future<void> _prefetchEmotion(String emotionTag) async {
    if (_emotionCache.containsKey(emotionTag)) return;
    String b64 = '';
    try {
      final info = await api.getAvatar(emotionTag);
      b64 = info.imageBase64.trim();
      if (b64.isEmpty) {
        debugPrint('debug: 表情 $emotionTag 返回的 image_base64 为空');
      }
    } catch (e) {
      // 404 或网络异常：记录日志，缓存空串交给 UI 占位图兜底。
      debugPrint('debug: 预取表情 $emotionTag 失败: $e');
    }
    _emotionCache[emotionTag] = b64;
  }

  /// 把当前表情的 base64 解码为字节，供 Image.memory 使用。
  Uint8List? decodeCurrentEmotion() {
    final b64 = currentEmotionBase64;
    if (b64 == null || b64.isEmpty) return null;
    try {
      return base64Decode(b64);
    } catch (_) {
      return null;
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _pollTimer?.cancel();
    _customPromptTimer?.cancel();
    super.dispose();
  }
}
