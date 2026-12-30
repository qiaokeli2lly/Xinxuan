/// 角色与存档管理弹窗：存档列表、切换、新建、改名、人格覆盖。
library;
import 'dart:ui';

import 'package:flutter/material.dart';

import '../../api_client.dart';
import '../components/dialog_material.dart';

class SaveManagerDialog extends StatefulWidget {
  final ApiClient? api;

  const SaveManagerDialog({
    this.api,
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
  double _openness = 0.5;
  double _conscientiousness = 0.5;
  double _extraversion = 0.5;
  double _agreeableness = 0.5;
  double _neuroticism = 0.5;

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


  Future<void> _switchSave(String saveId) async {
    final api = widget.api;
    if (api == null) return;
    try {
      final data = await api.switchSave(saveId);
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
          saveName: name);
      final warning = data['warning'] as String?;
      await _load();
      if (mounted) _showSnack(warning ?? '✨ 新存档已创建');
    } catch (e) {
      if (mounted) _showSnack('创建失败：$e');
    }
  }

  /// 给当前存档改名：save_name 是角色自称的唯一来源，改完下一条消息即生效。
  Future<void> _promptRename() async {
    final api = widget.api;
    if (api == null || _activeId == null) return;
    final controller = TextEditingController(text: _activeSaveName ?? '');
    final name = await showDialog<String>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('✏️ 改个名字'),
        content: TextField(
          controller: controller,
          autofocus: true,
          maxLength: 20,
          decoration: const InputDecoration(hintText: '她会用这个名字自称'),
          onSubmitted: (v) => Navigator.of(ctx).pop(v.trim()),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('取消'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(ctx).pop(controller.text.trim()),
            child: const Text('保存'),
          ),
        ],
      ),
    );
    controller.dispose();
    if (!mounted || name == null || name.trim().isEmpty) return;
    try {
      await api.renameSave(saveId: _activeId!, saveName: name.trim());
      await _load();
      if (mounted) _showSnack('名字已改为「${name.trim()}」');
    } catch (e) {
      if (mounted) _showSnack('改名失败：$e');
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
            if (_activeId != null)
              IconButton(
                onPressed: _promptRename,
                tooltip: '改名',
                icon: const Icon(Icons.edit_outlined, size: 15),
                visualDensity: VisualDensity.compact,
                padding: EdgeInsets.zero,
                constraints: const BoxConstraints(minWidth: 26, minHeight: 26),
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
