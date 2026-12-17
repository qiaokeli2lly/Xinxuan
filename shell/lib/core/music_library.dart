// 本地音乐导入：把用户选择/拖入的音频复制到角色窗实际扫描的音乐目录。
// 目录由 Electron 端统一给出（用户数据目录），Flutter 不硬编码绝对路径，
// 这样换机器、重新打包都不受影响。

import 'dart:io';

import 'character_bridge.dart';

class MusicImportResult {
  /// 成功复制的文件数。
  final int copied;

  /// 跳过的文件数（格式不支持、源不存在、同名同源、复制失败）。
  final int skipped;

  /// 目标音乐目录（角色窗未开时为 null）。
  final String? dir;

  const MusicImportResult({
    this.copied = 0,
    this.skipped = 0,
    this.dir,
  });
}

class MusicLibrary {
  MusicLibrary(this._bridge);

  final PetCharBridge _bridge;

  static const Set<String> allowedExtensions = {
    'mp3',
    'wav',
    'ogg',
    'm4a',
    'flac',
    'aac',
    'opus',
  };

  Future<String?> directory() => _bridge.musicDir();

  Future<bool> openFolder() => _bridge.openMusicFolder();

  bool isMusicPath(String path) {
    final dot = path.lastIndexOf('.');
    if (dot < 0 || dot == path.length - 1) return false;
    return allowedExtensions
        .contains(path.substring(dot + 1).toLowerCase());
  }

  static String _baseName(String path) =>
      path.split(RegExp(r'[\\/]')).last;

  /// 复制一批本地文件到音乐目录；重名自动追加 “(1)” 序号，不覆盖已有歌曲。
  Future<MusicImportResult> importFiles(List<String> paths) async {
    final dir = await _bridge.musicDir();
    if (dir == null || dir.isEmpty) {
      return const MusicImportResult();
    }

    final dirObj = Directory(dir);
    if (!await dirObj.exists()) {
      await dirObj.create(recursive: true);
    }
    final sep = Platform.pathSeparator;

    var copied = 0;
    var skipped = 0;

    for (final raw in paths) {
      if (!isMusicPath(raw)) {
        skipped++;
        continue;
      }

      final src = File(raw);
      if (!await src.exists()) {
        skipped++;
        continue;
      }

      final originalName = _baseName(raw);
      final dot = originalName.lastIndexOf('.');
      final stem = dot > 0 ? originalName.substring(0, dot) : originalName;
      final ext = dot >= 0 ? originalName.substring(dot) : '';

      var targetName = originalName;
      var targetPath = '$dir$sep$targetName';

      // 源文件本来就在音乐目录里（例如从打开的文件夹拖入），无需复制。
      if (_samePath(src.absolute.path, targetPath)) {
        skipped++;
        continue;
      }

      var index = 1;
      while (await File(targetPath).exists()) {
        targetName = '$stem ($index)$ext';
        targetPath = '$dir$sep$targetName';
        index++;
      }

      try {
        await src.copy(targetPath);
        copied++;
      } catch (_) {
        skipped++;
      }
    }

    return MusicImportResult(copied: copied, skipped: skipped, dir: dir);
  }

  bool _samePath(String a, String b) {
    try {
      return File(a).absolute.path.toLowerCase() ==
          File(b).absolute.path.toLowerCase();
    } catch (_) {
      return false;
    }
  }
}
