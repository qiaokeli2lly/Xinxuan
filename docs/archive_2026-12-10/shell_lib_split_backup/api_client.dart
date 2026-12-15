/// 唯一的 HTTP 出口。
///
/// 其他文件一律不允许直接 import `package:http/http.dart`，
/// 所有网络请求都必须通过 [ApiClient] 完成。
library;

import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

import 'models.dart';

/// 统一的 API 异常，携带后端返回的错误信息。
class ApiException implements Exception {
  final int? statusCode;
  final String message;

  ApiException(this.message, {this.statusCode});

  @override
  String toString() => 'ApiException($statusCode): $message';
}

/// 友好的超时报错文案（避免冷冰冰 TimeoutException）。
const String _timeoutHint =
    '连接超时了，薇薇安可能还在努力思考，请稍后再试~';

class ApiClient {
  static const String baseUrl = 'http://127.0.0.1:8010';

  /// 普通 HTTP 请求总超时（含建立连接 + 读完整 body）。
  static const Duration _timeout = Duration(seconds: 20);

  /// 流式 SSE：首字到达超时。后端 5 秒内没吐出第一帧，
  /// 前端就主动放弃，交给上层降级非流式。
  static const Duration _firstByteTimeout = Duration(seconds: 5);

  final http.Client _client;

  ApiClient({http.Client? client}) : _client = client ?? http.Client();

  /// 发送一条聊天消息，返回助手的回复。
  Future<ChatResponse> chat(String message, {String? sessionId}) async {
    final body = <String, dynamic>{
      'message': message,
      if (sessionId != null && sessionId.isNotEmpty) 'session_id': sessionId,
    };
    final json = await _post('/chat', body: body);
    return ChatResponse.fromJson(json);
  }

  /// SSE 流式聊天：带 5 秒首字超时 + 20 秒总超时保护。
  ///
  /// - 后端 5 秒内没吐出第一帧 → 直接抛 TimeoutException 风格的异常，
  ///   上层 sendMessage 捕获后会自动降级非流式
  /// - 超过 20 秒硬超时同样降级
  /// - 连接被拒（后端没启动）也抛异常，让上层降级
  Stream<String> chatStream(String message, {String? sessionId,
      void Function(ChatResponse)? onMeta}) async* {
    final uri = Uri.parse('$baseUrl/chat/stream');
    final body = <String, dynamic>{
      'message': message,
      if (sessionId != null && sessionId.isNotEmpty) 'session_id': sessionId,
    };
    final request = http.Request('POST', uri)
      ..headers['Content-Type'] = 'application/json'
      ..headers['Accept'] = 'text/event-stream'
      ..body = jsonEncode(body);

    // send() 只负责拿到头，不读 body；也给它 20s 总超时兜底
    final streamed = await _client.send(request).timeout(_timeout);
    if (streamed.statusCode != 200) {
      final errBody = await streamed.stream.bytesToString()
          .timeout(const Duration(seconds: 3));
      throw ApiException(
        'SSE 流式失败 ${streamed.statusCode}: $errBody',
        statusCode: streamed.statusCode,
      );
    }

    // --- 首字超时：后端 5 秒内没吐出任何数据 → 放弃 ---
    final firstByte = Completer<void>();
    late StreamSubscription<List<int>> sub;
    final timeout = Timer(_firstByteTimeout, () {
      if (!firstByte.isCompleted) {
        firstByte.completeError(TimeoutException(
          'SSE 首字超时: $_firstByteTimeout 内没收到任何数据',
        ));
      }
    });

    final streamController = StreamController<List<int>>();
    try {
      sub = streamed.stream.listen((chunk) {
        if (!firstByte.isCompleted) firstByte.complete();
        streamController.add(chunk);
      }, onError: (err) {
        if (!firstByte.isCompleted) firstByte.completeError(err);
        streamController.addError(err);
      }, onDone: () {
        if (!firstByte.isCompleted) {
          // 流被提前关掉（比如后端异常）但没吐出任何数据 → 也放弃
          firstByte.completeError(TimeoutException('SSE 流提前关闭'));
        }
        streamController.close();
      });

      await firstByte.future; // 首字保护点：超了就直接抛，下面的 await for 不跑

      // --- 正常读流：有心跳保护，后端偶尔发呆 20s 还没 chunk → 放弃 ---
      String buffer = '';
      ChatResponse? finalMeta;
      String doneMarker = '[DONE]';
      await for (final rawBytes in streamController.stream
          .timeout(_timeout, onTimeout: (sink) {
        sink.addError(TimeoutException('SSE 总超时 $_timeout'));
        sink.close();
      })) {
        buffer += utf8.decode(rawBytes, allowMalformed: true);
        int idx;
        while ((idx = buffer.indexOf('\n\n')) >= 0) {
          final eventText = buffer.substring(0, idx);
          buffer = buffer.substring(idx + 2);
          final lines = eventText.split('\n');
          for (final line in lines) {
            final trimmed = line.trim();
            if (!trimmed.startsWith('data:')) continue;
            final payload = trimmed.substring(5).trim();
            if (payload == doneMarker) {
              if (onMeta != null && finalMeta != null) onMeta(finalMeta);
              return;
            }
            try {
              final obj = jsonDecode(payload);
              if (obj is Map<String, dynamic>) {
                if (obj.containsKey('text')) {
                  final chunk = obj['text'] as String? ?? '';
                  if (chunk.isNotEmpty) yield chunk;
                } else if (obj.containsKey('meta')) {
                  final meta = obj['meta'] as Map<String, dynamic>?;
                  if (meta != null) {
                    finalMeta = ChatResponse(
                      reply: '',
                      sessionId: meta['session_id'] as String? ?? '',
                      emotion: meta['emotion'] as String? ?? '',
                      padP: (meta['pad_p'] as num?)?.toDouble() ?? 0.0,
                      padA: (meta['pad_a'] as num?)?.toDouble() ?? 0.0,
                    );
                  }
                }
              }
            } on FormatException {
              // 单帧解析失败跳过
            }
          }
        }
      }
      if (onMeta != null && finalMeta != null) onMeta(finalMeta);
    } finally {
      timeout.cancel();
      try { await sub.cancel(); } catch (_) {}
      try { await streamController.close(); } catch (_) {}
    }
  }

  /// 轮询主动消息：后端判断是否需要主动说一句话。
  Future<ProactiveMessage> proactive() async {
    final data = await _get('/chat/proactive');
    return ProactiveMessage.fromJson(_asMap(data));
  }

  /// 导入外部聊天记录（文件路径或纯文本），后端后台解析并注入。
  ///
  /// [importType] 决定来源分类：user_history / agent_lore / knowledge。
  Future<Map<String, dynamic>> importMemory({
    required String type,
    required String content,
    String mode = 'full',
    String importType = 'agent_lore',
  }) async {
    final data = await _post('/memory/import', body: {
      'type': type,
      'content': content,
      'mode': mode,
      'import_type': importType,
    });
    return _asMap(data);
  }

  /// 查询后台记忆导入状态（进度条轮询用）。
  Future<Map<String, dynamic>> memoryStatus() async {
    return _asMap(await _get('/memory/status'));
  }

  /// 记忆档案馆：历史导入记录与影响。
  Future<Map<String, dynamic>> memoryLedger({int limit = 100}) async {
    return _asMap(await _get('/memory/ledger?limit=$limit'));
  }

  /// 保存一条大模型现场生成（自学习）的动作图纸。
  Future<Map<String, dynamic>> saveCustomMotion({
    required String name,
    required Map<String, dynamic> config,
    String? motionId,
  }) async {
    final body = <String, dynamic>{
      'name': name,
      'config': config,
      if (motionId != null && motionId.isNotEmpty) 'motion_id': motionId,
    };
    return _asMap(await _post('/action/save_custom', body: body));
  }

  /// 列出所有可用头像（列表项，不含 base64 大字段）。
  Future<List<AvatarListItem>> listAvatars() async {
    final data = await _get('/avatar/list');
    if (data is List) {
      return data
          .map((e) => AvatarListItem.fromJson(_asMap(e)))
          .toList();
    }
    return const [];
  }

  /// 获取角色面板数据（OCEAN / PAD / affinity / 用户画像 tags）。
  Future<Map<String, dynamic>> fetchPanel() async {
    final data = await _get('/state/panel');
    return _asMap(data);
  }

  // ==================== 存档系统 ====================

  Future<Map<String, dynamic>> listSaves() async {
    return _asMap(await _get('/save/list'));
  }

  Future<Map<String, dynamic>> createSave({
    required String saveName,
    String? live2dModelPath,
  }) async {
    final body = <String, dynamic>{'save_name': saveName};
    if (live2dModelPath != null) body['live2d_model_path'] = live2dModelPath;
    return _asMap(await _post('/save/create', body: body));
  }

  Future<Map<String, dynamic>> switchSave(String saveId) async {
    return _asMap(await _post('/save/switch', body: {'save_id': saveId}));
  }

  Future<Map<String, dynamic>> updateSavePersonality({
    required String saveId,
    double? openness,
    double? conscientiousness,
    double? extraversion,
    double? agreeableness,
    double? neuroticism,
  }) async {
    final body = <String, dynamic>{'save_id': saveId};
    if (openness != null) body['openness'] = openness;
    if (conscientiousness != null) body['conscientiousness'] = conscientiousness;
    if (extraversion != null) body['extraversion'] = extraversion;
    if (agreeableness != null) body['agreeableness'] = agreeableness;
    if (neuroticism != null) body['neuroticism'] = neuroticism;
    return _asMap(await _post('/save/update_personality', body: body));
  }

  /// 给存档重新绑定皮囊（Live2D 模型）。
  Future<Map<String, dynamic>> updateSaveModel({
    required String saveId,
    required String live2dModelPath,
  }) async {
    return _asMap(await _post('/save/update_model', body: {
      'save_id': saveId,
      'live2d_model_path': live2dModelPath,
    }));
  }

  /// 删除存档（后端会级联清理 SQLite 与 Qdrant 中该存档的记忆）。
  Future<Map<String, dynamic>> deleteSave(String saveId) async {
    return _asMap(await _delete('/save/$saveId'));
  }

  /// 刷新并获取后端真实可用的 Live2D 模型列表（已剔除幽灵模型）。
  Future<Map<String, dynamic>> listModels() async {
    return _asMap(await _get('/models/list'));
  }

  /// 按表情标签获取单个头像（含 base64 图片数据）。
  Future<AvatarInfo> getAvatar(String emotionTag) async {
    final data = await _get('/avatar/$emotionTag');
    return AvatarInfo.fromJson(_asMap(data));
  }

  /// 列出摘要记录。
  Future<List<SummaryItem>> listSummaries({String? sessionId}) async {
    final query = <String, String>{
      if (sessionId != null && sessionId.isNotEmpty) 'session_id': sessionId,
    };
    final data = await _get('/summary/list', query: query);
    if (data is List) {
      return data.map((e) => SummaryItem.fromJson(_asMap(e))).toList();
    }
    return const [];
  }

  /// 使某条摘要失效。
  Future<void> invalidateSummary(String messageId) async {
    await _post('/summary/$messageId/invalidate');
  }

  // ---- 内部通用方法 ----

  Future<dynamic> _get(String path, {Map<String, String>? query}) async {
    final uri = Uri.parse('$baseUrl$path').replace(queryParameters: query);
    late http.Response resp;
    try {
      resp = await _client.get(uri).timeout(_timeout);
    } on TimeoutException {
      throw ApiException(_timeoutHint);
    } on SocketException catch (e) {
      throw ApiException('无法连接后端: $e');
    }
    return _decode(resp);
  }

  Future<dynamic> _post(String path, {Map<String, dynamic>? body}) async {
    final uri = Uri.parse('$baseUrl$path');
    late http.Response resp;
    try {
      resp = await _client
          .post(
            uri,
            headers: {'Content-Type': 'application/json'},
            body: body == null ? null : jsonEncode(body),
          )
          .timeout(_timeout);
    } on TimeoutException {
      throw ApiException(_timeoutHint);
    } on SocketException catch (e) {
      throw ApiException('无法连接后端: $e');
    }
    return _decode(resp);
  }

  Future<dynamic> _delete(String path) async {
    final uri = Uri.parse('$baseUrl$path');
    late http.Response resp;
    try {
      resp = await _client.delete(uri).timeout(_timeout);
    } on TimeoutException {
      throw ApiException(_timeoutHint);
    } on SocketException catch (e) {
      throw ApiException('无法连接后端: $e');
    }
    return _decode(resp);
  }

  dynamic _decode(http.Response resp) {
    if (resp.statusCode == 200) {
      if (resp.body.isEmpty) return const <String, dynamic>{};
      final decoded = jsonDecode(utf8.decode(resp.bodyBytes));
      return decoded;
    }
    throw _errorFrom(resp);
  }

  ApiException _errorFrom(http.Response resp) {
    String message = '请求失败 (${resp.statusCode})';
    try {
      final decoded = jsonDecode(utf8.decode(resp.bodyBytes));
      if (decoded is Map<String, dynamic>) {
        final err = ApiError.fromJson(decoded);
        if (err.error.isNotEmpty) message = err.error;
        if (err.detail.isNotEmpty) message = err.detail;
      }
    } catch (_) {
      // 解析失败则保留默认消息。
    }
    return ApiException(message, statusCode: resp.statusCode);
  }

  Map<String, dynamic> _asMap(dynamic value) {
    if (value is Map<String, dynamic>) return value;
    return const {};
  }

  void dispose() {
    _client.close();
  }
}
