/// 面板与弹窗：状态面板、存档管理、人格微调、记忆档案馆、角色状态面板。
library;

import 'dart:ui';

import 'package:flutter/material.dart';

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
  List<dynamic> _facts = [];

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
      final ledgerData = await api.memoryLedger();
      final factsData = await api.memoryFacts(includeExpired: true);
      if (mounted) {
        setState(() {
          _items = ledgerData['items'] as List? ?? [];
          _facts = factsData['items'] as List? ?? [];
          _error = null;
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

  Future<void> _deleteFact(Map<String, dynamic> item) async {
    final api = widget.api;
    if (api == null) return;
    final content = item['content']?.toString() ?? '';
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('删除这条记忆？'),
        content: Text('“$content”\n\n删除后她不会再主动提起这条；操作会留审计记录。'),
        actions: [
          TextButton(onPressed: () => Navigator.of(ctx).pop(false),
              child: const Text('取消')),
          TextButton(onPressed: () => Navigator.of(ctx).pop(true),
              child: const Text('删除')),
        ],
      ),
    );
    if (ok != true) return;
    try {
      await api.deleteMemoryFact(
        kind: item['kind']?.toString() ?? 'profile',
        factId: item['fact_id']?.toString() ?? '',
      );
      await _load();
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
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
      case 'auto_extract':
        return '💬';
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
      case 'auto_extract':
        return '对话记忆';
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
      if (s.startsWith('记忆：')) {
        label = '📝 ${s.substring('记忆：'.length)}';
      } else if (s.startsWith('画像：')) {
        label = '👤 ${s.substring('画像：'.length)}';
      } else if (s.startsWith('跳过 ')) {
        label = '⏭ ${s.substring(3)}';
      } else if (s.startsWith('affinity')) {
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

  String _factLabel(String kind, String type) {
    if (kind == 'profile') {
      switch (type) {
        case 'identity':
          return '身份';
        case 'preference':
          return '偏好';
        case 'relationship':
          return '关系';
        case 'skill':
          return '技能';
      }
    }
    switch (type) {
      case 'event':
        return '事件';
      case 'plan':
        return '计划';
      default:
        return '记忆';
    }
  }

  String _predicateLabel(String predicate) {
    switch (predicate) {
      case 'name':
        return '称呼';
      case 'age':
        return '年龄';
      case 'city':
        return '城市';
      case 'job':
        return '职业';
      case 'school':
        return '学校';
      case 'likes':
        return '喜欢';
      case 'dislikes':
        return '不喜欢';
      case 'style':
        return '交流偏好';
      case 'relationship':
        return '关系';
      case 'skill':
        return '技能';
      case 'event':
        return '事件';
      case 'plan':
        return '计划';
      default:
        return predicate.isEmpty ? '一般事实' : predicate;
    }
  }

  String _formatConfidence(dynamic raw) {
    final value = (raw as num?)?.toDouble() ?? 0.0;
    return '${(value * 100).round()}%';
  }

  Widget _sectionTitle(String title, int count) {
    return Padding(
      padding: const EdgeInsets.only(top: 6, bottom: 7, left: 2),
      child: Row(children: [
        Text(title,
            style: const TextStyle(
                fontSize: 13, fontWeight: FontWeight.bold)),
        const SizedBox(width: 6),
        Text('$count',
            style: TextStyle(fontSize: 10.5, color: Colors.pink.shade300)),
      ]),
    );
  }

  Widget _buildFactCard(Map<String, dynamic> item) {
    final kind = item['kind']?.toString() ?? 'profile';
    final factType = item['fact_type']?.toString() ?? '';
    final predicate = item['predicate']?.toString() ?? '';
    final status = item['status']?.toString() ?? 'active';
    final expired = status != 'active';
    final quote = item['source_quote']?.toString() ?? '';
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.fromLTRB(11, 10, 4, 10),
      decoration: BoxDecoration(
        color: expired ? Colors.white24 : Colors.white60,
        borderRadius: BorderRadius.circular(13),
        border: Border.all(
            color: expired ? Colors.orange.shade100 : Colors.white38),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(expired ? '🕰️' : (kind == 'profile' ? '👤' : '📌'),
              style: const TextStyle(fontSize: 20)),
          const SizedBox(width: 9),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  item['content']?.toString() ?? '',
                  maxLines: 3,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 12.5,
                    height: 1.35,
                    fontWeight: FontWeight.w600,
                    color: expired ? Colors.black45 : Colors.black87,
                  ),
                ),
                const SizedBox(height: 4),
                Text(
                  '${_factLabel(kind, factType)} · ${_predicateLabel(predicate)}'
                  ' · 置信 ${_formatConfidence(item['confidence'])}'
                  ' · ${expired ? '已过期' : '有效'}',
                  style: TextStyle(
                      fontSize: 10,
                      color: expired
                          ? Colors.orange.shade400
                          : Colors.purple.shade300),
                ),
                if (quote.isNotEmpty) ...[
                  const SizedBox(height: 3),
                  Text('原话：“$quote”',
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                          fontSize: 9.5, color: Colors.black45, height: 1.3)),
                ],
                const SizedBox(height: 3),
                Text(
                  _formatTime((item['valid_from'] ??
                          item['created_at'] ??
                          '')
                      .toString()),
                  style:
                      const TextStyle(fontSize: 9.5, color: Colors.black38),
                ),
              ],
            ),
          ),
          IconButton(
            visualDensity: VisualDensity.compact,
            tooltip: '删除这条记忆',
            icon: const Icon(Icons.delete_outline, size: 16),
            color: Colors.black38,
            onPressed: () => _deleteFact(item),
          ),
        ],
      ),
    );
  }

  Widget _buildLedgerCard(Map<String, dynamic> item) {
    final type = item['import_type']?.toString() ?? '';
    final fileName = (item['file_name']?.toString() ?? '').isEmpty
        ? '未知文件'
        : item['file_name'].toString();
    return Container(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: Colors.white54,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: Colors.white38),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(_typeIcon(type), style: const TextStyle(fontSize: 22)),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(children: [
                  Expanded(
                    child: Text(
                      fileName,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                          fontSize: 13, fontWeight: FontWeight.w600),
                    ),
                  ),
                  const SizedBox(width: 8),
                  Text(_typeLabel(type),
                      style: TextStyle(
                          fontSize: 10, color: Colors.purple.shade300)),
                ]),
                const SizedBox(height: 3),
                Text(
                  _formatTime(item['created_at']?.toString() ?? ''),
                  style: const TextStyle(
                      fontSize: 10.5, color: Colors.black45),
                ),
                const SizedBox(height: 4),
                Text(
                  _impactText(item['impact_json']),
                  style: TextStyle(
                      fontSize: 10.5, color: Colors.pink.shade400),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildContent() {
    if (_facts.isEmpty && _items.isEmpty) {
      return const Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text('😭', style: TextStyle(fontSize: 42)),
            SizedBox(height: 8),
            Text('它还是一张白纸，快去喂它点故事吧～',
                style: TextStyle(fontSize: 12, color: Colors.black45)),
          ],
        ),
      );
    }
    final children = <Widget>[];
    if (_facts.isNotEmpty) {
      children.add(_sectionTitle('她记住的你', _facts.length));
      for (final raw in _facts) {
        if (raw is Map<String, dynamic>) {
          children.add(_buildFactCard(raw));
        }
      }
    }
    if (_items.isNotEmpty) {
      children.add(_sectionTitle('导入记录', _items.length));
      for (final raw in _items) {
        if (raw is Map<String, dynamic>) {
          children.add(_buildLedgerCard(raw));
        }
      }
    }
    return ListView(
      padding: const EdgeInsets.fromLTRB(14, 8, 14, 14),
      children: children,
    );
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
                        icon: const Icon(Icons.refresh, size: 18),
                        tooltip: '刷新记忆',
                        onPressed: _load),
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
                          : _buildContent(),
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

