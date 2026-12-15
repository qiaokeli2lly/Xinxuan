import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import '../../app_state.dart';

/// Live2D 模型仓库：持有 models 列表 + activeModelPath。
///
/// 只负责数据加载和状态通知，**不直接**调 Live2D WebView。
/// fallback 由 `_PetWindowState` 拿到返回值后决定是否 `loadModel()`。
class ModelRegistry extends ChangeNotifier {
  List<Map<String, String>> _models = [];
  String _activeModelPath = '';

  List<Map<String, String>> get models => List.unmodifiable(_models);
  String get activeModelPath => _activeModelPath;

  /// 从后端加载。返回 fallback 路径（当前模型被删时需切到的新模型），
  /// null 表示无 fallback 或后端不可用。
  Future<String?> loadFromBackend(AppState? appState) async {
    final api = appState?.api;
    if (api == null) return null;
    try {
      final data = await api.listModels();
      final models = (data['models'] as List? ?? []).map((e) {
        final m = e as Map<String, dynamic>;
        return <String, String>{
          'name': m['name'].toString(),
          'path': m['path'].toString(),
        };
      }).toList();
      if (models.isEmpty) return null;
      final backendActive = data['active_model']?.toString() ?? '';
      String? fallback;
      _models = models;
      final bool currentValid =
          _models.any((m) => m['path'] == _activeModelPath);
      if (!currentValid) {
        final bool backendValid =
            _models.any((m) => m['path'] == backendActive);
        _activeModelPath =
            backendValid ? backendActive : _models.first['path']!;
        fallback = _activeModelPath;
      }
      notifyListeners();
      return fallback;
    } catch (e) {
      debugPrint('debug: 刷新模型列表失败: $e');
      return null;
    }
  }

  /// 从本地打包的 assets/live2d/models_config.json 加载（后端不可用时的回退）。
  Future<void> loadFromLocalAssets() async {
    try {
      final raw =
          await rootBundle.loadString('assets/live2d/models_config.json');
      final map = jsonDecode(raw) as Map<String, dynamic>;
      final models = (map['models'] as List? ?? []).map((e) {
        final m = e as Map<String, dynamic>;
        return <String, String>{
          'name': m['name'].toString(),
          'path': m['path'].toString(),
        };
      }).toList();
      _models = models;
      _activeModelPath = map['active_model']?.toString() ??
          (models.isNotEmpty ? models.first['path']! : '');
      notifyListeners();
    } catch (e) {
      debugPrint('加载 models_config.json 失败: $e');
    }
  }

  /// 切换当前激活模型（只更新数据 + 通知）。
  void setActiveModel(String path) {
    if (_activeModelPath == path) return;
    _activeModelPath = path;
    notifyListeners();
  }
}