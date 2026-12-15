// 本地模型导入：把用户选择/拖入的 VRM/GLB 复制到角色窗实际扫描的目录。
// 目录由 Electron 端给出（用户数据目录），Flutter 不硬编码绝对路径。

import 'dart:io';

import 'character_bridge.dart';

class ModelImportResult {
  final int copied;
  final int skipped;
  final String? dir;

  const ModelImportResult({
    this.copied = 0,
    this.skipped = 0,
    this.dir,
  });
}

class ModelLibrary {
  ModelLibrary(this._bridge);

  final PetCharBridge _bridge;

  static const Set<String> allowedExtensions = {'vrm', 'glb'};

  Future<String?> directory() => _bridge.vrmDir();

  Future<bool> openFolder() => _bridge.openVrmFolder();

  bool isModelPath(String path) {
    final dot = path.lastIndexOf('.');
    if (dot < 0 || dot == path.length - 1) return false;
    return allowedExtensions
        .contains(path.substring(dot + 1).toLowerCase());
  }

  static String _baseName(String path) =>
      path.split(RegExp(r'[\\/]')).last;

  /// 复制模型文件到用户模型目录；重名追加 “(1)” 序号，不覆盖已有模型。
  /// VRM 可能较大，调用方应展示导入中状态。
  Future<ModelImportResult> importFiles(List<String> paths) async {
    final dir = await _bridge.vrmDir();
    if (dir == null || dir.isEmpty) return const ModelImportResult();

    final dirObj = Directory(dir);
    if (!await dirObj.exists()) {
      await dirObj.create(recursive: true);
    }
    final sep = Platform.pathSeparator;

    var copied = 0;
    var skipped = 0;

    for (final raw in paths) {
      if (!isModelPath(raw)) {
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

    return ModelImportResult(copied: copied, skipped: skipped, dir: dir);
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
