/// 会话持久化：用 shared_preferences 保存 session_id 和 clickThrough。
library;

import 'package:shared_preferences/shared_preferences.dart';

class SessionStore {
  static const String _prefix = 'xinxuan_pet.';
  static const String _sessionIdKey = '${_prefix}session_id';
  static const String _clickThroughKey = '${_prefix}click_through';

  Future<String?> loadSessionId() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getString(_sessionIdKey);
  }

  Future<void> saveSessionId(String sessionId) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_sessionIdKey, sessionId);
  }

  Future<bool> loadClickThrough() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getBool(_clickThroughKey) ?? false;
  }

  Future<void> saveClickThrough(bool value) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool(_clickThroughKey, value);
  }

  Future<void> clear() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.remove(_sessionIdKey);
    await prefs.remove(_clickThroughKey);
  }
}
