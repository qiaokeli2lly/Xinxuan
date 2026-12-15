import 'dart:async';

import 'package:file_picker/file_picker.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import '../../app_state.dart';

/// 记忆导入控制器：持有 isImporting + 轮询 Timer。
///
/// 通过 `getAppState` 回调动态读取当前 AppState（避免与 PetWindow 的 `_appState`
/// 生命周期绑死），通过 `showSnack` 回调把错误提示抛给父级。
class ImportController extends ChangeNotifier {
  final AppState? Function() _getAppState;
  final void Function(String) _showSnack;

  Timer? _pollTimer;
  bool _importing = false;
  bool _disposed = false;

  ImportController({
    required AppState? Function() getAppState,
    required void Function(String) showSnack,
  })  : _getAppState = getAppState,
        _showSnack = showSnack;

  bool get isImporting => _importing;

  /// 导入触发后开始轮询后台状态，直到 is_importing 变回 false。
  void watchProgress() {
    _pollTimer?.cancel();
    _setImporting(true);
    _pollTimer = Timer.periodic(const Duration(seconds: 5), (_) {
      pollStatus();
    });
    pollStatus();
  }

  Future<void> pollStatus() async {
    final api = _getAppState()?.api;
    if (api == null) return;
    try {
      final data = await api.memoryStatus();
      if (_disposed) return;
      final bool importing = data['is_importing'] as bool? ?? false;
      if (importing) {
        _setImporting(true);
        return;
      }
      _pollTimer?.cancel();
      _pollTimer = null;
      final bool wasImporting = _importing;
      _setImporting(false);
      if (wasImporting) {
        _getAppState()?.addSystemNotice('【系统】记忆消化完毕！');
      }
    } catch (e) {
      debugPrint('debug: 查询导入状态失败: $e');
    }
  }

  void _setImporting(bool value) {
    if (_disposed || _importing == value) return;
    _importing = value;
    notifyListeners();
  }

  Future<void> pickFolderAndImport({required String importType}) async {
    try {
      final folderPath = await FilePicker.platform.getDirectoryPath();
      if (folderPath == null || folderPath.isEmpty) return;
      final error = await _getAppState()?.importMemory(
        type: 'folder',
        content: folderPath,
        mode: 'full',
        importType: importType,
        initialHint: '【系统提示】薇薇安正在努力阅读你的历史记录，她现在可能有点晕...',
      );
      if (error != null) {
        _showSnack('文件夹解析失败：$error');
      } else {
        watchProgress();
      }
    } catch (e) {
      debugPrint('debug: 选择文件夹失败: $e');
      _showSnack('文件夹选择失败：$e');
    }
  }

  Future<void> pickFileAndImport({
    required bool summary,
    required String importType,
  }) async {
    try {
      final picked = await FilePicker.platform.pickFiles(
        type: FileType.custom,
        allowedExtensions: const ['txt', 'json', 'md'],
      );
      final path = picked?.files.single.path;
      if (path == null) return;
      final error = await _getAppState()?.importMemory(
        type: 'file',
        content: path,
        mode: summary ? 'summary' : 'full',
        importType: importType,
      );
      if (error != null) {
        _showSnack('导入失败：$error');
      } else {
        watchProgress();
      }
    } catch (e) {
      debugPrint('debug: 选择文件失败: $e');
      _showSnack('导入失败：$e');
    }
  }

  Future<void> importFromClipboard({required String importType}) async {
    try {
      final data = await Clipboard.getData(Clipboard.kTextPlain);
      final text = data?.text;
      if (text == null || text.trim().isEmpty) {
        _showSnack('剪贴板里没有可导入的文本');
        return;
      }
      final error = await _getAppState()?.importMemory(
        type: 'clipboard',
        content: text,
        mode: 'full',
        importType: importType,
      );
      if (error != null) {
        _showSnack('导入失败：$error');
      } else {
        watchProgress();
      }
    } catch (e) {
      debugPrint('debug: 读取剪贴板失败: $e');
      _showSnack('导入失败：$e');
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _pollTimer?.cancel();
    _pollTimer = null;
    super.dispose();
  }
}