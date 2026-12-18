/// 把聊天动作转发给独立 Electron 3D 角色窗（pet_char）。
///
/// 3D 窗只认语义动作名（wave / hug / ...），不认 Live2D 参数时间轴。
/// 这里只做“语义动作 ID -> 本地 8011 控制接口”的窄桥接；
/// 3D 窗不可用时返回 false。当前默认 3D 模式不会自动回退 Live2D，
/// 由调用方提示用户启动角色窗；显式设置 XINXUAN_CHARACTER_BACKEND=live2d 才走旧链路。
library;

import 'dart:convert';
import 'dart:io';

import 'package:http/http.dart' as http;

class PetCharBridge {
  PetCharBridge({int? port})
      : port = port ??
            int.tryParse(Platform.environment['PET_CONTROL_PORT'] ?? '') ??
            8011;

  final int port;

  /// 与 pet_char/renderer/actions.json 一致的内置动作。
  static const Set<String> supportedActions = {
    'nod',
    'shake_head',
    'shy',
    'wave',
    'dance',
    'greet',
    'smile',
    'sad',
    'blink',
    'blow_heart',
    'bow',
    'squat',
    'blow_kiss',
    'raise_hand',
    'hug',
    'salute',
    'spin',
    'confused',
    'startle',
    'faint',
    'stomp',
    'pounce',
    'dizzy',
    'peek',
  };

  Uri get _actionUri => Uri.parse('http://127.0.0.1:$port/action');
  Uri get _musicListUri => Uri.parse('http://127.0.0.1:$port/music/list');
  Uri get _musicPlayUri => Uri.parse('http://127.0.0.1:$port/music/play');
  Uri get _musicStopUri => Uri.parse('http://127.0.0.1:$port/music/stop');
  Uri get _musicDeleteUri => Uri.parse('http://127.0.0.1:$port/music/delete');
  Uri get _musicPauseUri => Uri.parse('http://127.0.0.1:$port/music/pause');
  Uri get _musicResumeUri => Uri.parse('http://127.0.0.1:$port/music/resume');
  Uri get _musicNextUri => Uri.parse('http://127.0.0.1:$port/music/next');
  Uri get _musicVolumeUri => Uri.parse('http://127.0.0.1:$port/music/volume');
  Uri get _musicStateUri => Uri.parse('http://127.0.0.1:$port/music/state');
  Uri get _speechStateUri => Uri.parse('http://127.0.0.1:$port/speech/state');
  Uri get _musicDirUri => Uri.parse('http://127.0.0.1:$port/music/dir');
  Uri get _musicOpenFolderUri =>
      Uri.parse('http://127.0.0.1:$port/music/open-folder');

  Uri get _vrmListUri => Uri.parse('http://127.0.0.1:$port/vrm/list');
  Uri get _vrmDirUri => Uri.parse('http://127.0.0.1:$port/vrm/dir');
  Uri get _vrmOpenFolderUri =>
      Uri.parse('http://127.0.0.1:$port/vrm/open-folder');
  Uri get _vrmSelectUri => Uri.parse('http://127.0.0.1:$port/vrm/select');
  Uri get _vrmResetUri => Uri.parse('http://127.0.0.1:$port/vrm/reset');

  /// 3D 窗是否接受这个动作 ID。
  /// 内置动作用静态白名单做快速拒绝；custom_vrm_ 由后端先装进 3D 再播放，
  /// 这里只做格式校验，真正的白名单以 3D 端 ACTION_IDS 为准。
  bool supports(String actionId) {
    final id = actionId.trim();
    if (supportedActions.contains(id)) return true;
    return RegExp(r'^custom_vrm_[a-z0-9_]+$').hasMatch(id);
  }

  /// 尝试让 3D 角色窗播放一个语义动作。
  /// 返回 true 表示 3D 窗已接收；false 表示未启动、动作不支持或请求失败。
  Future<bool> playAction(String actionId) async {
    final id = actionId.trim();
    if (!supports(id)) return false;
    try {
      final response = await http
          .post(
            _actionUri,
            headers: const {'content-type': 'application/json'},
            body: jsonEncode({'action_id': id}),
          )
          .timeout(const Duration(milliseconds: 450));
      if (response.statusCode != 200) return false;
      final body = jsonDecode(response.body);
      return body is Map && body['ok'] == true;
    } catch (_) {
      // 3D 窗没启动时连接被拒绝，属于正常回退路径，不打扰用户。
      return false;
    }
  }

  /// 曲库列表；角色窗没开时返回空列表。
  Future<List<Map<String, dynamic>>> listMusic() async {
    try {
      final response = await http
          .get(_musicListUri)
          .timeout(const Duration(milliseconds: 900));
      if (response.statusCode != 200) return const [];
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      final tracks = body is Map ? body['tracks'] : null;
      if (tracks is! List) return const [];
      return tracks
          .whereType<Map>()
          .map((e) => Map<String, dynamic>.from(e))
          .toList();
    } catch (_) {
      return const [];
    }
  }

  /// 让 3D 角色窗放一首歌（随机或指定 track）。返回 false 表示角色窗没开。
  Future<bool> playMusic({String? track}) async {
    try {
      final response = await http
          .post(
            _musicPlayUri,
            headers: const {'content-type': 'application/json'},
            body: jsonEncode({
              if (track != null && track.isNotEmpty) 'track': track,
            }),
          )
          .timeout(const Duration(milliseconds: 1200));
      if (response.statusCode != 200) return false;
      final body = jsonDecode(response.body);
      return body is Map && body['ok'] == true;
    } catch (_) {
      return false;
    }
  }

  /// 停止音乐。
  Future<bool> stopMusic() async {
    return _postMusic(_musicStopUri);
  }

  /// 删除歌曲文件。主进程会把文件移入系统回收站，可还原。
  /// 返回 {ok, error}；网络/解析失败返回 null。
  Future<Map<String, dynamic>?> deleteMusic(String id) {
    return _postJson(_musicDeleteUri, {
      'id': id,
      'confirm': true,
    }, 2500);
  }

  /// 暂停 / 继续 / 下一首 / 音量（0~1）。角色窗没开时返回 false。
  Future<bool> pauseMusic() => _postMusic(_musicPauseUri);
  Future<bool> resumeMusic() => _postMusic(_musicResumeUri);
  Future<bool> nextMusic() => _postMusic(_musicNextUri, null, 1200);
  Future<bool> setMusicVolume(double volume) =>
      _postMusic(_musicVolumeUri, {'volume': volume.clamp(0.0, 1.0)});

  Future<bool> _postMusic(Uri uri,
      [Map<String, dynamic>? body, int timeoutMs = 800]) async {
    try {
      final response = await http
          .post(
            uri,
            headers: const {'content-type': 'application/json'},
            body: jsonEncode(body ?? const {}),
          )
          .timeout(Duration(milliseconds: timeoutMs));
      if (response.statusCode != 200) return false;
      final decoded = jsonDecode(response.body);
      return decoded is Map && decoded['ok'] == true;
    } catch (_) {
      return false;
    }
  }

  /// 读取当前播放状态：{current, renderer:{playing,paused,title,volume,...}}。
  Future<Map<String, dynamic>?> musicState() async {
    try {
      final response = await http
          .get(_musicStateUri)
          .timeout(const Duration(milliseconds: 700));
      if (response.statusCode != 200) return null;
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      return body is Map ? Map<String, dynamic>.from(body) : null;
    } catch (_) {
      return null;
    }
  }

  /// 当前语音队列状态；角色窗未启动或接口不可用时返回 null。
  Future<Map<String, dynamic>?> speechState() async {
    try {
      final response = await http
          .get(_speechStateUri)
          .timeout(const Duration(milliseconds: 700));
      if (response.statusCode != 200) return null;
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body is Map && body['ok'] == true && body['data'] is Map) {
        return Map<String, dynamic>.from(body['data'] as Map);
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  /// 角色窗实际使用的音乐目录（用户数据目录，重新打包不丢歌）。
  Future<String?> musicDir() async {
    try {
      final response = await http
          .get(_musicDirUri)
          .timeout(const Duration(milliseconds: 800));
      if (response.statusCode != 200) return null;
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body is Map && body['ok'] == true) {
        final dir = body['dir']?.toString();
        return (dir == null || dir.isEmpty) ? null : dir;
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  /// 在系统资源管理器中打开音乐文件夹。
  Future<bool> openMusicFolder() => _postMusic(_musicOpenFolderUri);

  // ================= 形象（VRM）选择 =================

  /// 模型清单与当前激活项：
  /// {models:[{id,source,file,name,sizeMB,calibrated,active}], dir, active}。
  Future<Map<String, dynamic>?> fetchVrmInfo() async {
    try {
      final response = await http
          .get(_vrmListUri)
          .timeout(const Duration(milliseconds: 900));
      if (response.statusCode != 200) return null;
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      return body is Map ? Map<String, dynamic>.from(body) : null;
    } catch (_) {
      return null;
    }
  }

  /// 角色窗实际扫描的用户模型目录。
  Future<String?> vrmDir() async {
    try {
      final response = await http
          .get(_vrmDirUri)
          .timeout(const Duration(milliseconds: 800));
      if (response.statusCode != 200) return null;
      final body = jsonDecode(utf8.decode(response.bodyBytes));
      if (body is Map && body['ok'] == true) {
        final dir = body['dir']?.toString();
        return (dir == null || dir.isEmpty) ? null : dir;
      }
      return null;
    } catch (_) {
      return null;
    }
  }

  Future<bool> openVrmFolder() async {
    final body = await _postJson(_vrmOpenFolderUri, const {}, 1200);
    return body?['ok'] == true;
  }

  /// 切换形象。成功时角色窗会自动 reload；返回完整响应以便展示错误。
  Future<Map<String, dynamic>?> selectVrm(String source, String file) {
    return _postJson(
      _vrmSelectUri,
      {'source': source, 'file': file},
      1500,
    );
  }

  /// 恢复内置默认形象。
  Future<Map<String, dynamic>?> resetVrm() {
    return _postJson(_vrmResetUri, const {}, 1200);
  }

  Future<Map<String, dynamic>?> _postJson(
    Uri uri,
    Map<String, dynamic> body,
    int timeoutMs,
  ) async {
    try {
      final response = await http
          .post(
            uri,
            headers: const {'content-type': 'application/json'},
            body: jsonEncode(body),
          )
          .timeout(Duration(milliseconds: timeoutMs));
      final decoded = jsonDecode(utf8.decode(response.bodyBytes));
      return decoded is Map ? Map<String, dynamic>.from(decoded) : null;
    } catch (_) {
      return null;
    }
  }
}
