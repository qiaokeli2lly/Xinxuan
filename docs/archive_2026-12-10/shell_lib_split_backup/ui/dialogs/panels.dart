/// 面板与弹窗：状态面板、存档管理、人格微调、记忆档案馆、角色状态面板。
library;

import 'dart:ui';

import 'package:flutter/material.dart';

import '../components/status_widgets.dart';

class MemoryArchiveDialog extends StatefulWidget {
  final dynamic api;
  const MemoryArchiveDialog({this.api, super.key});

  @override
  State<MemoryArchiveDialog> createState() => MemoryArchiveDialogState();
}

class MemoryArchiveDialogState extends State<MemoryArchiveDialog> {
  bool _loading = true;
  String? _error;
  List<dynamic> _items = [];

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final api = widget.api;
    if (api == null) {
      if (mounted) {
        setState(() {
          _error = '后端未连接';
          _loading = false;
        });
      }
      return;
    }
    try {
      final data = await api.memoryLedger();
      if (mounted) {
        setState(() {
          _items = data['items'] as List? ?? [];
          _loading = false;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = e.toString();
          _loading = false;
        });
      }
    }
  }

  String _typeIcon(String type) {
    switch (type) {
      case 'user_history':
        return '📄';
      case 'agent_lore':
        return '📖';
      case 'knowledge':
        return '📚';
      default:
        return '📄';
    }
  }

  String _typeLabel(String type) {
    switch (type) {
      case 'user_history':
        return '用户历史';
      case 'agent_lore':
        return '小说设定';
      case 'knowledge':
        return '知识库';
      default:
        return '记忆导入';
    }
  }

  String _formatTime(String raw) {
    if (raw.length >= 16) return raw.substring(0, 16).replaceFirst('T', ' ');
    return raw;
  }

  /// 把账本里的原始变更描述翻译成人话。
  String _impactText(dynamic raw) {
    final list = raw is List ? raw : const [];
    final labels = <String>[];
    for (final item in list) {
      final s = item.toString();
      String label;
      if (s.startsWith('affinity')) {
        label = '💗 改变了亲密度';
      } else if (s.startsWith('ocean_base')) {
        label = '🧬 重塑了性格';
      } else if (s.startsWith('anchor_memories')) {
        label = '📌 记住了关于你的事';
      } else if (s.startsWith('sql_skipped')) {
        label = '📚 作为知识参考';
      } else if (s.startsWith('pad_baseline')) {
        continue;
      } else {
        label = '✨ $s';
      }
      if (!labels.contains(label)) labels.add(label);
    }
    return labels.isEmpty ? '没有留下明显影响' : labels.join(' · ');
  }

  @override
  Widget build(BuildContext context) {
    return BackdropFilter(
      filter: ImageFilter.blur(sigmaX: 12, sigmaY: 12),
      child: Container(
        color: Colors.black.withValues(alpha: 0.25),
        child: Center(
          child: ClipRRect(
            borderRadius: BorderRadius.circular(24),
            child: Container(
              width: 480,
              height: 540,
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                  colors: [
                    Colors.pink.shade50.withValues(alpha: 0.95),
                    Colors.purple.shade50.withValues(alpha: 0.95),
                    Colors.blue.shade50.withValues(alpha: 0.95),
                  ],
                ),
                border: Border.all(color: Colors.white.withValues(alpha: 0.7)),
                borderRadius: BorderRadius.circular(24),
              ),
              child: Column(children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(20, 14, 8, 4),
                  child: Row(children: [
                    const Text('📚 记忆档案馆',
                        style: TextStyle(
                            fontSize: 15, fontWeight: FontWeight.bold)),
                    const Spacer(),
                    IconButton(
                        icon: const Icon(Icons.close, size: 18),
                        onPressed: () => Navigator.of(context).pop()),
                  ]),
                ),
                const Divider(height: 1),
                Expanded(
                  child: _loading
                      ? const Center(child: CircularProgressIndicator())
                      : _error != null
                          ? Center(child: Text('加载失败：$_error'))
                          : _items.isEmpty
                              ? const Center(
                                  child: Column(
                                    mainAxisSize: MainAxisSize.min,
                                    children: [
                                      Text('😭', style: TextStyle(fontSize: 42)),
                                      SizedBox(height: 8),
                                      Text('它还是一张白纸，快去喂它点故事吧～',
                                          style: TextStyle(
                                              fontSize: 12,
                                              color: Colors.black45)),
                                    ],
                                  ),
                                )
                              : ListView.separated(
                                  padding: const EdgeInsets.all(14),
                                  itemCount: _items.length,
                                  separatorBuilder: (_, _) =>
                                      const SizedBox(height: 8),
                                  itemBuilder: (_, i) {
                                    final item =
                                        _items[i] as Map<String, dynamic>;
                                    final String type =
                                        item['import_type']?.toString() ?? '';
                                    final String fileName =
                                        (item['file_name']?.toString() ?? '')
                                                .isEmpty
                                            ? '未知文件'
                                            : item['file_name'].toString();
                                    return Container(
                                      padding: const EdgeInsets.all(12),
                                      decoration: BoxDecoration(
                                        color: Colors.white54,
                                        borderRadius: BorderRadius.circular(14),
                                        border: Border.all(
                                            color: Colors.white38),
                                      ),
                                      child: Row(
                                        crossAxisAlignment:
                                            CrossAxisAlignment.start,
                                        children: [
                                          Text(_typeIcon(type),
                                              style: const TextStyle(
                                                  fontSize: 22)),
                                          const SizedBox(width: 10),
                                          Expanded(
                                            child: Column(
                                              crossAxisAlignment:
                                                  CrossAxisAlignment.start,
                                              children: [
                                                Row(children: [
                                                  Expanded(
                                                    child: Text(
                                                      fileName,
                                                      maxLines: 1,
                                                      overflow:
                                                          TextOverflow.ellipsis,
                                                      style: const TextStyle(
                                                          fontSize: 13,
                                                          fontWeight:
                                                              FontWeight.w600),
                                                    ),
                                                  ),
                                                  const SizedBox(width: 8),
                                                  Text(
                                                    _typeLabel(type),
                                                    style: TextStyle(
                                                        fontSize: 10,
                                                        color: Colors
                                                            .purple.shade300),
                                                  ),
                                                ]),
                                                const SizedBox(height: 3),
                                                Text(
                                                  _formatTime(item[
                                                          'created_at']
                                                          ?.toString() ??
                                                      ''),
                                                  style: const TextStyle(
                                                      fontSize: 10.5,
                                                      color: Colors.black45),
                                                ),
                                                const SizedBox(height: 4),
                                                Text(
                                                  _impactText(
                                                      item['impact_json']),
                                                  style: TextStyle(
                                                      fontSize: 10.5,
                                                      color:
                                                          Colors.pink.shade400),
                                                ),
                                              ],
                                            ),
                                          ),
                                        ],
                                      ),
                                    );
                                  },
                                ),
                ),
              ]),
            ),
          ),
        ),
      ),
    );
  }
}

// ---------------- 📊 状态面板 Dialog（简化版）----------------

/// 自绘毛玻璃弹窗没有 Dialog/Material 祖先，Slider、InkWell、按钮
/// 会抛 "No Material widget found"。这里统一补一个透明 Material。
Widget materialWrap(Widget child) =>
    Material(type: MaterialType.transparency, child: child);

class StatusPanelDialog extends StatefulWidget {
  final dynamic api;
  const StatusPanelDialog({this.api, super.key});

  @override
  State<StatusPanelDialog> createState() => StatusPanelDialogState();
}

class StatusPanelDialogState extends State<StatusPanelDialog> {
  bool _loading = true;
  String? _error;
  Map<String, dynamic>? _panel;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    final api = widget.api;
    if (api == null) {
      if (mounted) {
        setState(() {
          _error = '后端未连接';
          _loading = false;
        });
      }
      return;
    }
    try {
      final data = await api.fetchPanel();
      if (mounted) setState(() { _panel = data; _loading = false; });
    } catch (e) {
      if (mounted) setState(() { _error = e.toString(); _loading = false; });
    }
  }

  @override
  Widget build(BuildContext context) {
    return BackdropFilter(
      filter: ImageFilter.blur(sigmaX: 12, sigmaY: 12),
      child: Container(
        color: Colors.black.withValues(alpha: 0.25),
        child: Center(
          child: ClipRRect(
            borderRadius: BorderRadius.circular(24),
            child: Container(
              width: 420, height: 400,
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topLeft, end: Alignment.bottomRight,
                  colors: [
                    Colors.pink.shade50.withValues(alpha: 0.95),
                    Colors.purple.shade50.withValues(alpha: 0.95),
                    Colors.blue.shade50.withValues(alpha: 0.95),
                  ],
                ),
                border: Border.all(color: Colors.white.withValues(alpha: 0.7)),
                borderRadius: BorderRadius.circular(24),
              ),
              child: Column(children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(20, 14, 8, 4),
                  child: Row(children: [
                    const Text('📊 状态面板',
                        style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold)),
                    const Spacer(),
                    IconButton(
                        icon: const Icon(Icons.close, size: 18),
                        onPressed: () => Navigator.of(context).pop()),
                  ]),
                ),
                const Divider(height: 1),
                Expanded(child: _loading
                    ? const Center(child: CircularProgressIndicator())
                    : _error != null
                        ? Center(child: Text('加载失败：$_error'))
                        : _buildContent()),
              ]),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildContent() {
    final role = _panel!['role'] as Map<String, dynamic>;
    final ocean = Map<String, double>.from(role['ocean'] as Map);
    final pad = Map<String, double>.from(role['pad'] as Map);
    final aff = role['affinity'] as double;
    const labels = {
      'openness': '开放性', 'conscientiousness': '尽责性',
      'extraversion': '外向性', 'agreeableness': '宜人性',
      'neuroticism': '神经质',
    };

    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 12, 20, 16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('🧠 人格基线',
              style: TextStyle(fontWeight: FontWeight.w600, fontSize: 12)),
          const SizedBox(height: 6),
          for (final key in ocean.keys)
            _oceanRow(labels[key] ?? key, ocean[key]!),
          const SizedBox(height: 14),
          Row(mainAxisAlignment: MainAxisAlignment.spaceEvenly, children: [
            _iconMetric('😊', '愉悦度(P)', pad['P']!),
            _iconMetric('⚡', '唤醒度(A)', pad['A']!),
            _iconMetric('❤️', '亲密度', aff, signed: false),
          ]),
          const Spacer(),
          SizedBox(
            width: double.infinity,
            child: FilledButton(
              style: FilledButton.styleFrom(
                  backgroundColor: Colors.pink.shade300),
              onPressed: () => Navigator.of(context).pop(),
              child: const Text('关闭'),
            ),
          ),
        ],
      ),
    );
  }

  Widget _oceanRow(String label, double value) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(children: [
        SizedBox(width: 56, child: Text(label, style: const TextStyle(fontSize: 11))),
        Expanded(child: ClipRRect(
            borderRadius: BorderRadius.circular(3),
            child: LinearProgressIndicator(
                value: value.clamp(0.0, 1.0),
                minHeight: 8,
                backgroundColor: Colors.white54,
                valueColor: AlwaysStoppedAnimation(Colors.indigo.shade300)))),
        const SizedBox(width: 6),
        SizedBox(width: 30,
            child: Text(value.toStringAsFixed(2),
                textAlign: TextAlign.right,
                style: const TextStyle(fontSize: 11))),
      ]),
    );
  }

  Widget _iconMetric(String icon, String label, double value,
      {bool signed = true}) {
    final double norm = signed
        ? ((value.clamp(-1.0, 1.0) + 1.0) / 2.0)
        : value.clamp(0.0, 1.0);
    final color = signed
        ? (value >= 0 ? Colors.pinkAccent : Colors.blueGrey)
        : Colors.pink.shade300;
    return SizedBox(
      width: 96,
      child: Column(children: [
        Text(icon, style: const TextStyle(fontSize: 22)),
        const SizedBox(height: 2),
        Text(label,
            style: const TextStyle(fontSize: 11, color: Colors.black54)),
        Text(value.toStringAsFixed(2),
            style: TextStyle(
                fontSize: 13, fontWeight: FontWeight.bold, color: color)),
        const SizedBox(height: 4),
        ClipRRect(
          borderRadius: BorderRadius.circular(5),
          child: LinearProgressIndicator(
            value: norm,
            minHeight: 7,
            backgroundColor: Colors.white54,
            valueColor: AlwaysStoppedAnimation<Color>(color),
          ),
        ),
      ]),
    );
  }
}

// ---------------- 📂 角色与存档管理 Dialog ----------------

class SaveManagerDialog extends StatefulWidget {
  final dynamic api;
  final List<Map<String, String>> models;
  final String activeModelPath;
  final Future<void> Function(String path) onSwitchModel;

  const SaveManagerDialog({
    this.api,
    this.models = const [],
    this.activeModelPath = '',
    required this.onSwitchModel,
    super.key,
  });

  @override
  State<SaveManagerDialog> createState() => SaveManagerDialogState();
}

class SaveManagerDialogState extends State<SaveManagerDialog> {
  bool _loading = true;
  String? _error;
  List<dynamic> _saves = [];
  String? _activeId;
  String? _activeSaveName;
  String _currentModelPath = '';
  late List<Map<String, String>> _models;
  double _openness = 0.5;
  double _conscientiousness = 0.5;
  double _extraversion = 0.5;
  double _agreeableness = 0.5;
  double _neuroticism = 0.5;

  @override
  void initState() {
    super.initState();
    _currentModelPath = widget.activeModelPath;
    _models = List<Map<String, String>>.of(widget.models);
    _load();
  }

  Future<void> _load() async {
    final api = widget.api;
    if (api == null) {
      if (mounted) {
        setState(() {
          _error = '后端未连接';
          _loading = false;
        });
      }
      return;
    }
    try {
      final data = await api.listSaves();
      final saves = (data['saves'] as List? ?? []);
      _activeId = data['active_save_id'] as String?;
      Map<String, dynamic>? active;
      for (final s in saves) {
        final m = s as Map<String, dynamic>;
        if (m['is_active'] == true) {
          active = m;
          break;
        }
      }
      if (active != null) {
        _activeSaveName = active['save_name'] as String?;
        final modelPath = active['live2d_model_path'] as String?;
        if (modelPath != null && modelPath.isNotEmpty) {
          _currentModelPath = modelPath;
        }
        final persona =
            (active['personality'] as Map<String, dynamic>?) ?? const {};
        _openness = (persona['openness'] as num?)?.toDouble() ?? 0.5;
        _conscientiousness =
            (persona['conscientiousness'] as num?)?.toDouble() ?? 0.5;
        _extraversion = (persona['extraversion'] as num?)?.toDouble() ?? 0.5;
        _agreeableness = (persona['agreeableness'] as num?)?.toDouble() ?? 0.5;
        _neuroticism = (persona['neuroticism'] as num?)?.toDouble() ?? 0.5;
      } else {
        _activeSaveName = null;
      }
      if (mounted) {
        setState(() {
          _saves = saves;
          _loading = false;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = e.toString();
          _loading = false;
        });
      }
    }
  }

  String _modelName(String path) {
    if (path.isEmpty) return '（未绑定皮囊）';
    for (final m in _models) {
      if (m['path'] == path) return m['name'] ?? path;
    }
    return path.split('/').first;
  }

  /// 挑选皮囊：先从后端刷新一次模型列表（剔除幽灵模型），再选中即切换。
  Future<void> _pickModel() async {
    final api = widget.api;
    if (api == null) return;
    var models = _models;
    try {
      final data = await api.listModels();
      final fresh = (data['models'] as List? ?? []).map((e) {
        final m = e as Map<String, dynamic>;
        return <String, String>{
          'name': m['name'].toString(),
          'path': m['path'].toString(),
        };
      }).toList();
      if (fresh.isNotEmpty) models = fresh;
    } catch (e) {
      debugPrint('debug: 刷新模型列表失败: $e');
    }
    if (!mounted) return;
    if (models.isEmpty) {
      _showSnack('没有可用模型');
      return;
    }
    final String? selected = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('🔄 切换模型'),
        content: SizedBox(
          width: 320,
          height: 320,
          child: ListView.builder(
            itemCount: models.length,
            itemBuilder: (_, i) {
              final m = models[i];
              final bool isActive = m['path'] == _currentModelPath;
              return ListTile(
                dense: true,
                leading: Icon(
                  isActive ? Icons.check_circle : Icons.radio_button_unchecked,
                  size: 18,
                  color: isActive ? Colors.pinkAccent : Colors.black26,
                ),
                title: Text(m['name'] ?? ''),
                onTap: () => Navigator.of(ctx).pop(m['path']),
              );
            },
          ),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('取消'),
          ),
        ],
      ),
    );
    if (!mounted || selected == null) return;
    await widget.onSwitchModel(selected);
    setState(() {
      _models = models;
      _currentModelPath = selected;
    });
    if (_activeId != null) {
      try {
        await api.updateSaveModel(
            saveId: _activeId!, live2dModelPath: selected);
      } catch (e) {
        if (mounted) _showSnack('皮囊已切换，但存档绑定失败：$e');
      }
    }
    if (mounted) _showSnack('🎭 已切换皮囊');
  }

  Future<void> _switchSave(String saveId) async {
    final api = widget.api;
    if (api == null) return;
    try {
      final data = await api.switchSave(saveId);
      final String? modelPath =
          (data['save'] as Map<String, dynamic>?)?['live2d_model_path']
              as String?;
      if (modelPath != null && modelPath.isNotEmpty) {
        _currentModelPath = modelPath;
        await widget.onSwitchModel(modelPath);
      }
      await _load();
      final warning = data['warning'] as String?;
      if (mounted) {
        _showSnack(warning ?? '🔄 已切换存档');
      }
    } catch (e) {
      if (mounted) _showSnack('切换失败：$e');
    }
  }

  Future<void> _savePersonality() async {
    final api = widget.api;
    if (_activeId == null || api == null) {
      if (mounted) _showSnack('请先新建或切换到一个存档');
      return;
    }
    try {
      await api.updateSavePersonality(
        saveId: _activeId!,
        openness: _openness,
        conscientiousness: _conscientiousness,
        extraversion: _extraversion,
        agreeableness: _agreeableness,
        neuroticism: _neuroticism,
      );
      if (mounted) _showSnack('⚖️ 性格已微调');
    } catch (e) {
      if (mounted) _showSnack('保存失败：$e');
    }
  }

  Future<void> _promptCreateSave() async {
    final api = widget.api;
    if (api == null) return;
    final controller = TextEditingController();
    final name = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('✨ 新建存档'),
        content: TextField(
          controller: controller,
          autofocus: true,
          decoration: const InputDecoration(hintText: '给新灵魂起个名字'),
          onSubmitted: (v) => Navigator.of(ctx).pop(v.trim()),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(controller.text.trim()),
            child: const Text('创建'),
          ),
        ],
      ),
    );
    controller.dispose();
    if (!mounted || name == null || name.isEmpty) return;
    try {
      final data = await api.createSave(
          saveName: name, live2dModelPath: _currentModelPath);
      final warning = data['warning'] as String?;
      await _load();
      if (mounted) _showSnack(warning ?? '✨ 新存档已创建');
    } catch (e) {
      if (mounted) _showSnack('创建失败：$e');
    }
  }

  /// 把当前激活存档标记为"默认启动项"。
  ///
  /// 后端 switch_save 已经同步把 active_save_id 写入 app_state，
  /// 所以这里只需要再调一次 switchSave(_activeId) 即可让后端持久化。
  Future<void> _setAsDefault() async {
    final api = widget.api;
    if (api == null) return;
    if (_activeId == null) {
      if (mounted) _showSnack('请先新建或切换到一个存档');
      return;
    }
    try {
      await api.switchSave(_activeId!);
      if (mounted) {
        _showSnack('🌟 已设为默认启动项，下次启动自动加载');
      }
    } catch (e) {
      if (mounted) _showSnack('设置失败：$e');
    }
  }

  /// 底部【新建 / 切换存档】：弹出存档 ListView，选中即切换。
  Future<void> _openSavePicker() async {
    String? picked;
    var create = false;
    await showDialog<void>(
      context: context,
      barrierColor: Colors.black26,
      builder: (ctx) => materialWrap(BackdropFilter(
        filter: ImageFilter.blur(sigmaX: 10, sigmaY: 10),
        child: Center(
          child: Container(
            width: 380,
            height: 420,
            decoration: BoxDecoration(
              gradient: LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                colors: [
                  Colors.pink.shade50,
                  Colors.purple.shade50,
                  Colors.blue.shade50,
                ],
              ),
              borderRadius: BorderRadius.circular(24),
              border: Border.all(color: Colors.white.withValues(alpha: 0.7)),
            ),
            child: Column(children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(18, 12, 8, 4),
                child: Row(children: [
                  const Text('📚 新建 / 切换存档',
                      style:
                          TextStyle(fontSize: 14, fontWeight: FontWeight.bold)),
                  const Spacer(),
                  IconButton(
                      icon: const Icon(Icons.close, size: 18),
                      onPressed: () => Navigator.of(ctx).pop()),
                ]),
              ),
              const Divider(height: 1),
              Expanded(
                child: _saves.isEmpty
                    ? const Center(child: Text('暂无存档，先新建一个吧'))
                    : ListView.separated(
                        padding: const EdgeInsets.all(12),
                        itemCount: _saves.length,
                        separatorBuilder: (_, _) => const SizedBox(height: 6),
                        itemBuilder: (_, i) {
                          final s = _saves[i] as Map<String, dynamic>;
                          final bool isActive = s['is_active'] == true;
                          final bool validModel =
                              s['is_valid_model'] as bool? ?? true;
                          return InkWell(
                            onTap: () {
                              picked = s['save_id'] as String;
                              Navigator.of(ctx).pop();
                            },
                            borderRadius: BorderRadius.circular(12),
                            child: Container(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 12, vertical: 10),
                              decoration: BoxDecoration(
                                color: isActive
                                    ? Colors.pink.shade100
                                    : Colors.white54,
                                borderRadius: BorderRadius.circular(12),
                                border: Border.all(
                                  color: isActive
                                      ? Colors.pink.shade300
                                      : Colors.white38,
                                ),
                              ),
                              child: Row(children: [
                                Icon(isActive ? Icons.star : Icons.save,
                                    size: 16,
                                    color: isActive
                                        ? Colors.pinkAccent
                                        : Colors.black45),
                                const SizedBox(width: 8),
                                Expanded(
                                  child: Column(
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Text(s['save_name'] as String? ?? ''),
                                      if (!validModel)
                                        const Text('⚠️ 绑定模型已丢失，切换时自动修复',
                                            style: TextStyle(
                                                fontSize: 10,
                                                color: Colors.orangeAccent)),
                                    ],
                                  ),
                                ),
                                Text(isActive ? '激活中' : '点击切换',
                                    style: const TextStyle(
                                        fontSize: 11, color: Colors.black45)),
                              ]),
                            ),
                          );
                        },
                      ),
              ),
              const Divider(height: 1),
              Padding(
                padding: const EdgeInsets.all(12),
                child: SizedBox(
                  width: double.infinity,
                  child: FilledButton.icon(
                    onPressed: () {
                      create = true;
                      Navigator.of(ctx).pop();
                    },
                    icon: const Icon(Icons.add, size: 18),
                    label: const Text('✨ 新建存档'),
                  ),
                ),
              ),
            ]),
          ),
        ),
      ),
    ));
    if (!mounted) return;
    if (create) {
      await _promptCreateSave();
    } else if (picked != null) {
      await _switchSave(picked!);
    }
  }

  void _showSnack(String msg) {
    final m = ScaffoldMessenger.maybeOf(context);
    m?.showSnackBar(SnackBar(content: Text(msg), duration: const Duration(seconds: 2)));
  }

  @override
  Widget build(BuildContext context) {
    return BackdropFilter(
      filter: ImageFilter.blur(sigmaX: 12, sigmaY: 12),
      child: Container(
        color: Colors.black.withValues(alpha: 0.25),
        child: Center(
          child: ClipRRect(
            borderRadius: BorderRadius.circular(24),
            child: Container(
              width: 560, height: 560,
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topLeft, end: Alignment.bottomRight,
                  colors: [
                    Colors.pink.shade50.withValues(alpha: 0.95),
                    Colors.purple.shade50.withValues(alpha: 0.95),
                    Colors.blue.shade50.withValues(alpha: 0.95),
                  ],
                ),
                border: Border.all(color: Colors.white.withValues(alpha: 0.7)),
                borderRadius: BorderRadius.circular(24),
              ),
              child: Column(children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(20, 14, 8, 4),
                  child: Row(children: [
                    const Text('📂 角色与存档管理',
                        style: TextStyle(fontSize: 15, fontWeight: FontWeight.bold)),
                    const Spacer(),
                    IconButton(
                        icon: const Icon(Icons.close, size: 18),
                        onPressed: () => Navigator.of(context).pop()),
                  ]),
                ),
                const Divider(height: 1),
                Expanded(child: _loading
                    ? const Center(child: CircularProgressIndicator())
                    : _error != null
                        ? Center(child: Text('加载失败：$_error'))
                        : _buildBody()),
              ]),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildBody() {
    return Padding(
      padding: const EdgeInsets.fromLTRB(18, 10, 18, 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // --- 上半部：当前皮囊 ---
          const Text('🎭 当前皮囊',
              style: TextStyle(fontWeight: FontWeight.w600, fontSize: 12)),
          const SizedBox(height: 6),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
            decoration: BoxDecoration(
                color: Colors.white54, borderRadius: BorderRadius.circular(12)),
            child: Row(children: [
              const Icon(Icons.accessibility_new,
                  size: 18, color: Colors.pinkAccent),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  _modelName(_currentModelPath),
                  style: const TextStyle(
                      fontSize: 13, fontWeight: FontWeight.w600),
                  overflow: TextOverflow.ellipsis,
                ),
              ),
              FilledButton.tonal(
                onPressed: _pickModel,
                child: const Text('切换模型'),
              ),
            ]),
          ),
          const SizedBox(height: 14),

          // --- 下半部：当前灵魂（OCEAN 滑块）---
          Row(children: [
            const Text('🧠 当前灵魂',
                style: TextStyle(fontWeight: FontWeight.w600, fontSize: 12)),
            const Spacer(),
            Flexible(
              child: Text(
                _activeSaveName == null ? '（暂无激活存档）' : '存档：$_activeSaveName',
                style: const TextStyle(fontSize: 11, color: Colors.black54),
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ]),
          const SizedBox(height: 2),
          // 固定高度的灵魂区：无激活存档时不渲染滑块，避免无约束撑爆布局
          Expanded(
            child: _activeSaveName == null
                ? SizedBox(
                    height: 200,
                    child: Center(
                      child: Text(
                        '暂无数据，请新建或导入存档',
                        textAlign: TextAlign.center,
                        style: TextStyle(
                            fontSize: 12, color: Colors.black.withValues(alpha: 0.45)),
                      ),
                    ),
                  )
                : SingleChildScrollView(
                    child: Column(
                      children: [
                        _sliderRow('开放性', _openness,
                            (v) => setState(() => _openness = v)),
                        _sliderRow('尽责性', _conscientiousness,
                            (v) => setState(() => _conscientiousness = v)),
                        _sliderRow('外向性', _extraversion,
                            (v) => setState(() => _extraversion = v)),
                        _sliderRow('宜人性', _agreeableness,
                            (v) => setState(() => _agreeableness = v)),
                        _sliderRow('神经质', _neuroticism,
                            (v) => setState(() => _neuroticism = v)),
                        Align(
                          alignment: Alignment.centerRight,
                          child: FilledButton.tonal(
                              onPressed: _savePersonality,
                              child: const Text('💾 保存修改')),
                        ),
                      ],
                    ),
                  ),
          ),
          const SizedBox(height: 8),

          // --- 底部：一键设默认 + 新建/切换存档 ---
          Row(
            children: [
              Expanded(
                child: FilledButton.tonalIcon(
                  onPressed: _setAsDefault,
                  icon: const Icon(Icons.star, size: 18),
                  label: const Text('🌟 设为默认'),
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: FilledButton.icon(
                  onPressed: _openSavePicker,
                  icon: const Icon(Icons.folder_open, size: 18),
                  label: const Text('📚 新建/切换'),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _sliderRow(String label, double value, void Function(double) onChanged) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 0),
      child: Row(children: [
        SizedBox(width: 64, child: Text(label, style: const TextStyle(fontSize: 11))),
        Expanded(
          child: SizedBox(
            height: 34,
            child: Slider(
              value: value, min: 0.0, max: 1.0,
              divisions: 99, onChanged: onChanged,
              activeColor: Colors.indigo.shade300,
            ),
          ),
        ),
        SizedBox(width: 40,
            child: Text(value.toStringAsFixed(2),
                textAlign: TextAlign.right,
                style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600))),
      ]),
    );
  }
}

// ---------------- 🎯 性格微调 Dialog（快捷版）----------------

class PersonalityTweakDialog extends StatefulWidget {
  final dynamic api;
  const PersonalityTweakDialog({this.api, super.key});

  @override
  State<PersonalityTweakDialog> createState() => PersonalityTweakDialogState();
}

class PersonalityTweakDialogState extends State<PersonalityTweakDialog> {
  bool _loading = true;
  String? _activeId;
  double _o = 0.5, _c = 0.5, _e = 0.5, _a = 0.5, _n = 0.5;

  @override
  void initState() { super.initState(); _load(); }

  Future<void> _load() async {
    try {
      final data = await widget.api!.listSaves();
      final saves = data['saves'] as List? ?? [];
      final active = saves.cast<Map<String, dynamic>>().firstWhere(
          (s) => s['is_active'] == true, orElse: () => const {});
      _activeId = active['save_id'] as String?;
      final p = (active['personality'] as Map<String, dynamic>?) ?? const {};
      _o = (p['openness'] as num?)?.toDouble() ?? 0.5;
      _c = (p['conscientiousness'] as num?)?.toDouble() ?? 0.5;
      _e = (p['extraversion'] as num?)?.toDouble() ?? 0.5;
      _a = (p['agreeableness'] as num?)?.toDouble() ?? 0.5;
      _n = (p['neuroticism'] as num?)?.toDouble() ?? 0.5;
      if (mounted) setState(() { _loading = false; });
    } catch (_) {}
  }

  Future<void> _save() async {
    if (_activeId == null) return;
    try {
      await widget.api!.updateSavePersonality(
          saveId: _activeId!,
          openness: _o, conscientiousness: _c, extraversion: _e,
          agreeableness: _a, neuroticism: _n);
      if (mounted) Navigator.of(context).pop();
    } catch (_) {}
  }

  @override
  Widget build(BuildContext context) {
    return BackdropFilter(
      filter: ImageFilter.blur(sigmaX: 12, sigmaY: 12),
      child: Container(
        color: Colors.black.withValues(alpha: 0.25),
        child: Center(
          child: ClipRRect(
            borderRadius: BorderRadius.circular(24),
            child: Container(
              width: 400, height: 340,
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topLeft, end: Alignment.bottomRight,
                  colors: [Colors.pink.shade50, Colors.purple.shade50, Colors.blue.shade50]),
                borderRadius: BorderRadius.circular(24),
                border: Border.all(color: Colors.white.withValues(alpha: 0.7)),
              ),
              child: Column(children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(18, 12, 8, 4),
                  child: Row(children: [
                    const Text('⚖️ 性格微调',
                        style: TextStyle(fontSize: 14, fontWeight: FontWeight.bold)),
                    const Spacer(),
                    IconButton(icon: const Icon(Icons.close, size: 18),
                        onPressed: () => Navigator.of(context).pop()),
                  ]),
                ),
                const Divider(height: 1),
                _loading
                    ? const Expanded(child: Center(child: CircularProgressIndicator()))
                    : Expanded(child: Padding(
                        padding: const EdgeInsets.fromLTRB(16, 8, 16, 12),
                        child: Column(children: [
                          _tweakRow('开放性', _o, (v) => setState(() => _o = v)),
                          _tweakRow('尽责性', _c, (v) => setState(() => _c = v)),
                          _tweakRow('外向性', _e, (v) => setState(() => _e = v)),
                          _tweakRow('宜人性', _a, (v) => setState(() => _a = v)),
                          _tweakRow('神经质', _n, (v) => setState(() => _n = v)),
                          const Spacer(),
                          Row(children: [
                            const Spacer(),
                            FilledButton(
                              style: FilledButton.styleFrom(
                                  backgroundColor: Colors.pink.shade300),
                              onPressed: _save,
                              child: const Text('💾 保存'),
                            ),
                          ]),
                        ]),
                      )),
              ]),
            ),
          ),
        ),
      ),
    );
  }

  Widget _tweakRow(String label, double value, void Function(double) onChanged) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 0),
      child: Row(children: [
        SizedBox(width: 70, child: Text(label, style: const TextStyle(fontSize: 12))),
        Expanded(child: Slider(
            value: value, min: 0.0, max: 1.0, divisions: 99,
            onChanged: onChanged, activeColor: Colors.indigo.shade300)),
        SizedBox(width: 36,
            child: Text(value.toStringAsFixed(2),
                textAlign: TextAlign.right,
                style: const TextStyle(fontSize: 11, fontWeight: FontWeight.w600))),
      ]),
    );
  }
}

// ================================================================
// 以下保留旧的 PanelDialog（角色面板 / 用户画像双栏版），未被本次重构删除。
// 状态面板入口改用 StatusPanelDialog；角色管理用 SaveManagerDialog。
// ================================================================

// ---------------- 📊 角色面板 Dialog（旧版，保留供内部调用） ----------------

class PanelDialog extends StatefulWidget {
  final dynamic api;
  const PanelDialog({required this.api, super.key});

  @override
  State<PanelDialog> createState() => PanelDialogState();
}

class PanelDialogState extends State<PanelDialog> {
  bool _loading = true;
  String? _error;
  Map<String, dynamic>? _panel;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    try {
      final data = await widget.api!.fetchPanel();
      if (mounted) {
        setState(() {
          _panel = data;
          _loading = false;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = e.toString();
          _loading = false;
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    return BackdropFilter(
      filter: ImageFilter.blur(sigmaX: 14, sigmaY: 14),
      child: Container(
        color: Colors.black.withValues(alpha: 0.2),
        child: Center(
          child: ClipRRect(
            borderRadius: BorderRadius.circular(24),
            child: Container(
              width: 560,
              height: 420,
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  begin: Alignment.topLeft,
                  end: Alignment.bottomRight,
                  colors: [
                    Colors.pink.shade100.withValues(alpha: 0.92),
                    Colors.purple.shade100.withValues(alpha: 0.92),
                    Colors.blue.shade100.withValues(alpha: 0.88),
                  ],
                ),
                borderRadius: BorderRadius.circular(24),
                border: Border.all(
                    color: Colors.white.withValues(alpha: 0.6), width: 1.2),
                boxShadow: const [
                  BoxShadow(color: Colors.black12, blurRadius: 20),
                ],
              ),
              child: Column(
                children: [
                  _buildHeader(),
                  Expanded(
                    child: _loading
                        ? const Center(child: CircularProgressIndicator())
                        : _error != null
                            ? Center(child: Text('加载失败：$_error'))
                            : _buildBody(),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _buildHeader() {
    return Padding(
      padding: const EdgeInsets.fromLTRB(24, 16, 12, 8),
      child: Row(
        children: [
          const Text('📊 角色面板',
              style: TextStyle(fontSize: 16, fontWeight: FontWeight.bold)),
          const Spacer(),
          IconButton(
            icon: const Icon(Icons.close, size: 18),
            onPressed: () => Navigator.of(context).pop(),
            splashRadius: 18,
          ),
        ],
      ),
    );
  }

  Widget _buildBody() {
    final panel = _panel!;
    final role = panel['role'] as Map<String, dynamic>;
    final user = panel['user'] as Map<String, dynamic>;
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 0, 20, 20),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Expanded(child: _buildRoleSide(role)),
          const SizedBox(width: 16),
          Expanded(child: _buildUserSide(user)),
        ],
      ),
    );
  }

  // --- 左边：角色状态 ---

  Widget _buildRoleSide(Map<String, dynamic> role) {
    final ocean = Map<String, double>.from(role['ocean'] as Map);
    final pad = Map<String, double>.from(role['pad'] as Map);
    final needs = Map<String, double>.from(role['needs'] as Map);
    final affinity = role['affinity'] as double;

    const oceanLabels = {
      'openness': '开放性',
      'conscientiousness': '尽责性',
      'extraversion': '外向性',
      'agreeableness': '宜人性',
      'neuroticism': '神经质',
    };

    return ListView(
      children: [
        // 标题
        const SectionTitle('🐱 她的状态'),
        const SizedBox(height: 6),

        // affinity 圆形进度
        AffinityRing(affinity: affinity),
        const SizedBox(height: 10),

        // PAD 三角
        PadBar(label: '愉悦 P', value: pad['P']!, posColor: Colors.pinkAccent),
        PadBar(label: '唤醒 A', value: pad['A']!, posColor: Colors.orangeAccent),
        PadBar(label: '支配 D', value: pad['D']!, posColor: Colors.purpleAccent),
        const SizedBox(height: 10),

        // needs
        Row(children: [
          Expanded(
            child: MiniGauge(
              label: '⚡ 精力',
              value: needs['energy']! / 100.0,
              color: Colors.amber,
              text: needs['energy']!.toStringAsFixed(1),
            ),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: MiniGauge(
              label: '🧩 社交',
              value: needs['social']!.clamp(0.0, 1.0),
              color: Colors.teal,
              text: needs['social']!.toStringAsFixed(2),
            ),
          ),
        ]),
        const SizedBox(height: 12),

        // OCEAN 5 维
        const Text('🧠 人格基线',
            style: TextStyle(fontWeight: FontWeight.w600, fontSize: 12)),
        const SizedBox(height: 4),
        for (final key in ocean.keys)
          OceanBar(
            label: oceanLabels[key] ?? key,
            value: ocean[key]!,
          ),
      ],
    );
  }

  // --- 右边：用户画像 ---

  Widget _buildUserSide(Map<String, dynamic> user) {
    final anchors = (user['anchors'] as List<dynamic>?) ?? [];
    return ListView(
      children: [
        const SectionTitle('💫 关于你'),
        const SizedBox(height: 8),
        if (anchors.isEmpty)
          Container(
            padding: const EdgeInsets.all(12),
            decoration: BoxDecoration(
              color: Colors.white24,
              borderRadius: BorderRadius.circular(12),
            ),
            child: const Text('暂无记忆，导入聊天记录后会出现 📝',
                style: TextStyle(fontSize: 12, color: Colors.black54)),
          )
        else
          ...anchors.map((a) {
            final anchor = a as Map<String, dynamic>;
            final text = anchor['text'] as String? ?? '';
            final imp = (anchor['importance'] as num?)?.toDouble() ?? 0.5;
            return Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Container(
                padding: const EdgeInsets.symmetric(
                    horizontal: 10, vertical: 8),
                decoration: BoxDecoration(
                  color: Colors.white24,
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Container(
                      width: 8,
                      height: 8,
                      margin: const EdgeInsets.only(top: 6),
                      decoration: BoxDecoration(
                        color: _importanceColor(imp),
                        shape: BoxShape.circle,
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(text,
                          style: const TextStyle(
                              fontSize: 12, color: Colors.black87),
                          maxLines: 3,
                          overflow: TextOverflow.ellipsis),
                    ),
                  ],
                ),
              ),
            );
          }),
      ],
    );
  }

  Color _importanceColor(double imp) {
    if (imp >= 0.8) return Colors.redAccent;
    if (imp >= 0.6) return Colors.orangeAccent;
    return Colors.grey;
  }
}

// ---------------- ✨ 自定义动作确认 Dialog ----------------

/// 动作播完后询问是否把「现编的动作」存进长期记忆。
/// 返回 true = 记住啦，false/null = 不用了。
class CustomMotionDialog extends StatelessWidget {
  final String name;
  const CustomMotionDialog({required this.name, super.key});

  @override
  Widget build(BuildContext context) {
    return ClipRRect(
      borderRadius: BorderRadius.circular(24),
      child: Container(
        width: 380,
        padding: const EdgeInsets.fromLTRB(24, 22, 24, 18),
        decoration: BoxDecoration(
          gradient: LinearGradient(
            begin: Alignment.topLeft,
            end: Alignment.bottomRight,
            colors: [
              Colors.pink.shade100.withValues(alpha: 0.95),
              Colors.purple.shade100.withValues(alpha: 0.95),
            ],
          ),
          borderRadius: BorderRadius.circular(24),
          border: Border.all(
              color: Colors.white.withValues(alpha: 0.7), width: 1.2),
          boxShadow: const [
            BoxShadow(color: Colors.black26, blurRadius: 22),
          ],
        ),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Text('✨', style: TextStyle(fontSize: 20)),
                const SizedBox(width: 8),
                Text('新动作：$name',
                    style: const TextStyle(
                        fontSize: 16, fontWeight: FontWeight.w600)),
              ],
            ),
            const SizedBox(height: 12),
            Text(
              '主人，刚才那个$name是我现编的，要存进记忆吗？',
              style: const TextStyle(fontSize: 13, height: 1.5),
            ),
            const SizedBox(height: 6),
            const Text(
              '记住之后，下次直接说名字我就能做出来～',
              style: TextStyle(fontSize: 11, color: Colors.black54),
            ),
            const SizedBox(height: 18),
            Row(
              children: [
                Expanded(
                  child: OutlinedButton(
                    onPressed: () => Navigator.of(context).pop(false),
                    child: const Text('不用了'),
                  ),
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: FilledButton(
                    onPressed: () => Navigator.of(context).pop(true),
                    child: const Text('记住啦'),
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

