/// 数据模型层：与后端 API 契约对应的 Dart 类。
///
/// 字段名使用 Dart 驼峰命名，`fromJson` 读取 snake_case 的 JSON key。
library;

class ChatResponse {
  final String reply;
  final String sessionId;
  final String emotion;

  /// 心理引擎计算出的精确 PAD 数值（用于数学区间表情映射）。
  final double padP;
  final double padA;

  /// 动作引擎合成的时间轴（无动作意图时为 null）。
  final Map<String, dynamic>? actionTimeline;

  /// 音乐指令：play / stop，空串表示不动。
  final String music;

  /// 指定曲目（用户点歌时带上；空串表示随机）。
  final String musicTrack;

  /// 图片理解结果（有图时回填）。
  final String imageSummary;

  /// 本轮逐句语音队列 ID，用于文字与 3D 播放进度对齐。
  final String speechTurnId;

  ChatResponse({
    required this.reply,
    required this.sessionId,
    this.emotion = '',
    this.padP = 0.0,
    this.padA = 0.0,
    this.actionTimeline,
    this.music = '',
    this.musicTrack = '',
    this.imageSummary = '',
    this.speechTurnId = '',
  });

  factory ChatResponse.fromJson(Map<String, dynamic> json) {
    final timeline = json['action_timeline'];
    return ChatResponse(
      reply: json['reply'] as String? ?? '',
      sessionId: json['session_id'] as String? ?? '',
      emotion: json['emotion'] as String? ?? '',
      padP: (json['pad_p'] as num?)?.toDouble() ?? 0.0,
      padA: (json['pad_a'] as num?)?.toDouble() ?? 0.0,
      actionTimeline: timeline is Map<String, dynamic> ? timeline : null,
      music: json['music'] as String? ?? '',
      musicTrack: json['music_track'] as String? ?? '',
      imageSummary: json['image_summary'] as String? ?? '',
      speechTurnId: json['speech_turn_id'] as String? ?? '',
    );
  }
}

/// 主动消息响应：has_message 为 true 时携带 reply / emotion。
class ProactiveMessage {
  final bool hasMessage;
  final String reply;
  final String emotion;
  final double padP;
  final double padA;
  /// 主动开口时伴随的动作 ID（如 peek / wave / smile）
  final String action;

  /// 本轮逐句语音队列 ID。
  final String speechTurnId;

  ProactiveMessage({
    required this.hasMessage,
    this.reply = '',
    this.emotion = '',
    this.padP = 0.0,
    this.padA = 0.0,
    this.action = '',
    this.speechTurnId = '',
  });

  factory ProactiveMessage.fromJson(Map<String, dynamic> json) {
    return ProactiveMessage(
      hasMessage: json['has_message'] as bool? ?? false,
      reply: json['reply'] as String? ?? '',
      emotion: json['emotion'] as String? ?? '',
      padP: (json['pad_p'] as num?)?.toDouble() ?? 0.0,
      padA: (json['pad_a'] as num?)?.toDouble() ?? 0.0,
      action: json['action'] as String? ?? '',
      speechTurnId: json['speech_turn_id'] as String? ?? '',
    );
  }
}

/// 素材库条目：内置表情、用户保存的表情或图片。
class MediaItem {
  final String id;
  final String kind; // sticker / image
  final String name;
  final String url;
  final String source; // builtin / user

  const MediaItem({
    required this.id,
    required this.kind,
    required this.name,
    required this.url,
    this.source = 'user',
  });

  bool get isSticker => kind == 'sticker';

  factory MediaItem.fromJson(Map<String, dynamic> json) {
    return MediaItem(
      id: json['id'] as String? ?? '',
      kind: json['kind'] as String? ?? 'image',
      name: json['name'] as String? ?? '',
      url: json['url'] as String? ?? '',
      source: json['source'] as String? ?? 'user',
    );
  }
}

class SummaryItem {
  final String messageId;
  final String sessionId;
  final String content;
  final String createTime;
  final List<String> refs;

  SummaryItem({
    required this.messageId,
    required this.sessionId,
    required this.content,
    required this.createTime,
    required this.refs,
  });

  factory SummaryItem.fromJson(Map<String, dynamic> json) {
    return SummaryItem(
      messageId: json['message_id'] as String? ?? '',
      sessionId: json['session_id'] as String? ?? '',
      content: json['content'] as String? ?? '',
      createTime: json['create_time'] as String? ?? '',
      refs: _asStringList(json['refs']),
    );
  }
}


class ApiError {
  final String error;
  final String detail;
  final String code;

  ApiError({
    required this.error,
    required this.detail,
    required this.code,
  });

  factory ApiError.fromJson(Map<String, dynamic> json) {
    return ApiError(
      error: json['error'] as String? ?? '',
      detail: json['detail'] as String? ?? '',
      code: json['code'] as String? ?? '',
    );
  }
}

/// 把 JSON 中的列表字段安全转成 [String] 列表，兼容 null、单元素、Map 等脏数据。
List<String> _asStringList(dynamic value) {
  if (value == null) return const [];
  if (value is List) {
    return value.map((e) => e?.toString() ?? '').toList();
  }
  if (value is String) return [value];
  return const [];
}
