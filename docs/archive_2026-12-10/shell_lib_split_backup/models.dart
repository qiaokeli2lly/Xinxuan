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

  ChatResponse({
    required this.reply,
    required this.sessionId,
    this.emotion = '',
    this.padP = 0.0,
    this.padA = 0.0,
    this.actionTimeline,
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

  ProactiveMessage({
    required this.hasMessage,
    this.reply = '',
    this.emotion = '',
    this.padP = 0.0,
    this.padA = 0.0,
  });

  factory ProactiveMessage.fromJson(Map<String, dynamic> json) {
    return ProactiveMessage(
      hasMessage: json['has_message'] as bool? ?? false,
      reply: json['reply'] as String? ?? '',
      emotion: json['emotion'] as String? ?? '',
      padP: (json['pad_p'] as num?)?.toDouble() ?? 0.0,
      padA: (json['pad_a'] as num?)?.toDouble() ?? 0.0,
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

class AvatarInfo {
  final String avatarId;
  final String emotionTag;
  final String imageBase64;
  final String version;

  AvatarInfo({
    required this.avatarId,
    required this.emotionTag,
    required this.imageBase64,
    required this.version,
  });

  factory AvatarInfo.fromJson(Map<String, dynamic> json) {
    return AvatarInfo(
      avatarId: json['avatar_id'] as String? ?? '',
      emotionTag: json['emotion_tag'] as String? ?? '',
      imageBase64: json['image_base64'] as String? ?? '',
      version: _asString(json['version']),
    );
  }
}

class AvatarListItem {
  final String avatarId;
  final String emotionTag;
  final String imagePath;
  final String version;

  AvatarListItem({
    required this.avatarId,
    required this.emotionTag,
    required this.imagePath,
    required this.version,
  });

  factory AvatarListItem.fromJson(Map<String, dynamic> json) {
    return AvatarListItem(
      avatarId: json['avatar_id'] as String? ?? '',
      emotionTag: json['emotion_tag'] as String? ?? '',
      imagePath: json['image_path'] as String? ?? '',
      version: _asString(json['version']),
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

/// 把 JSON 值安全转成字符串，兼容 int（后端 version 是整数）等类型。
String _asString(dynamic value) {
  if (value == null) return '';
  return value.toString();
}
