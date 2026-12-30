/// 记忆档案馆弹窗：她记住的你（原话引句）、导入记录台账、单条删除。
library;
import 'dart:ui';

import 'package:flutter/material.dart';

import '../../api_client.dart';

class MemoryArchiveDialog extends StatefulWidget {
  final ApiClient? api;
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
