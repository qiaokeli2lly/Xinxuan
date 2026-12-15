// 形象选择中心：列出内置与用户导入的 VRM/GLB，选中后由 Electron 自动重载。
// 模型文件复制由 ModelLibrary 完成，列表/切换/目录均走 8011 控制接口。

import 'dart:async';

import 'package:desktop_drop/desktop_drop.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../../core/character_bridge.dart';
import '../../core/model_library.dart';

class ModelPanelDialog extends StatefulWidget {
  const ModelPanelDialog({super.key, required this.bridge});

  final PetCharBridge bridge;

  @override
  State<ModelPanelDialog> createState() => _ModelPanelDialogState();
}

class _ModelPanelDialogState extends State<ModelPanelDialog> {
  late final ModelLibrary _library = ModelLibrary(widget.bridge);

  List<Map<String, dynamic>> _models = const [];
  bool _loading = true;
  bool _busy = false;
  bool _importing = false;
  bool _dragHover = false;
  String _hint = '';

  @override
  void initState() {
    super.initState();
    unawaited(_refresh());
  }

  Future<void> _refresh() async {
    final info = await widget.bridge.fetchVrmInfo();
    if (!mounted) return;
    final raw = info?['models'];
    setState(() {
      _models = raw is List
          ? raw.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList()
          : const [];
      _loading = false;
    });
  }

  Future<bool> _confirmSwitch(String name) async {
    final result = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('切换形象'),
        content: Text('要把心轩换成「$name」吗？\n角色窗会自动重新加载，短暂消失一两秒。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('再想想'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: const Color(0xFFFF8FB8),
            ),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('切换'),
          ),
        ],
      ),
    );
    return result == true;
  }

  Future<void> _select(Map<String, dynamic> model) async {
    if (_busy || model['active'] == true) return;
    final source = (model['source'] ?? '').toString();
    final file = (model['file'] ?? '').toString();
    final name = (model['name'] ?? file).toString();
    if (source.isEmpty || file.isEmpty) return;

    if (!await _confirmSwitch(name)) return;

    setState(() {
      _busy = true;
      _hint = '正在加载「$name」…';
    });
    final res = await widget.bridge.selectVrm(source, file);
    if (!mounted) return;

    if (res != null && res['ok'] == true) {
      final calibrated = res['calibrated'] == true;
      setState(() {
        _hint = calibrated
            ? '已切换到「$name」'
            : '已切换到「$name」；这个模型还没有专属站姿/点击区域配置，可能需要后续校准';
      });
      await Future.delayed(const Duration(milliseconds: 900));
      if (mounted) await _refresh();
    } else {
      setState(() {
        _hint = '切换失败：${res?['error'] ?? '角色窗没有响应或模型文件无效'}';
      });
    }
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _resetDefault() async {
    if (_busy) return;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('恢复默认形象'),
        content: const Text('会切回内置的心轩（redgirl），角色窗自动重载。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('取消'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: const Color(0xFFFF8FB8),
            ),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('恢复'),
          ),
        ],
      ),
    );
    if (ok != true) return;

    setState(() {
      _busy = true;
      _hint = '正在恢复默认形象…';
    });
    final res = await widget.bridge.resetVrm();
    if (!mounted) return;
    if (res != null && res['ok'] == true) {
      await Future.delayed(const Duration(milliseconds: 900));
      if (mounted) await _refresh();
      setState(() => _hint = '已恢复默认形象');
    } else {
      setState(() => _hint = '恢复失败：角色窗没有响应');
    }
    if (mounted) setState(() => _busy = false);
  }

  Future<void> _pickFiles() async {
    if (_importing) return;
    setState(() {
      _importing = true;
      _hint = '正在打开文件选择器…';
    });
    try {
      final result = await FilePicker.platform.pickFiles(
        type: FileType.custom,
        allowedExtensions: ModelLibrary.allowedExtensions.toList(),
        allowMultiple: true,
      );
      final paths = result?.files
              .map((f) => f.path)
              .whereType<String>()
              .toList() ??
          const [];
      if (paths.isEmpty) {
        if (mounted) setState(() => _hint = '');
        return;
      }
      await _importPaths(paths);
    } catch (e) {
      if (mounted) setState(() => _hint = '选择文件失败：$e');
    } finally {
      if (mounted) setState(() => _importing = false);
    }
  }

  Future<void> _importPaths(List<String> paths) async {
    if (paths.isEmpty) return;
    setState(() {
      _importing = true;
      _hint = '正在复制模型，大文件可能要等一会…';
    });
    try {
      final result = await _library.importFiles(paths);
      await _refresh();
      if (!mounted) return;
      setState(() {
        _hint = result.copied > 0
            ? '已添加 $result.copied 个模型'
                '${result.skipped > 0 ? '，跳过 $result.skipped 个不支持或重复文件' : ''}'
            : '没有可导入的新模型（仅支持 .vrm/.glb）';
      });
    } finally {
      if (mounted) setState(() => _importing = false);
    }
  }

  Future<void> _openFolder() async {
    final ok = await _library.openFolder();
    if (!mounted) return;
    setState(() {
      _hint = ok ? '已打开模型文件夹，把 .vrm 放进去后回到这里刷新' : '打不开模型文件夹';
    });
  }

  @override
  Widget build(BuildContext context) {
    return Dialog(
      backgroundColor: Colors.transparent,
      insetPadding: const EdgeInsets.symmetric(horizontal: 28, vertical: 24),
      child: DropTarget(
        onEnter: (_) {
          if (mounted) setState(() => _dragHover = true);
        },
        onLeave: () {
          if (mounted) setState(() => _dragHover = false);
        },
        onDrop: (details) async {
          if (mounted) setState(() => _dragHover = false);
          final paths = details.items
              .whereType<DropFileItem>()
              .map((f) => f.localPath)
              .whereType<String>()
              .toList();
          await _importPaths(paths);
        },
        child: Stack(
          children: [
            Container(
              width: 340,
              height: 540,
              padding: const EdgeInsets.fromLTRB(14, 10, 14, 12),
              decoration: BoxDecoration(
                color: const Color(0xFFFFF6FA),
                borderRadius: BorderRadius.circular(24),
                border: Border.all(color: const Color(0xFFFFD6E6)),
                boxShadow: [
                  BoxShadow(
                    color: Colors.black.withValues(alpha: 0.12),
                    blurRadius: 24,
                    offset: const Offset(0, 10),
                  ),
                ],
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  _buildHeader(),
                  const SizedBox(height: 6),
                  _buildNotice(),
                  const SizedBox(height: 8),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: Text(
                      '可用形象（${_models.length}）',
                      style: const TextStyle(
                        fontSize: 12,
                        fontWeight: FontWeight.w700,
                        color: Color(0xFF8A6B7B),
                      ),
                    ),
                  ),
                  const SizedBox(height: 4),
                  Expanded(child: _buildList()),
                  const SizedBox(height: 8),
                  _buildButtons(),
                  if (_hint.isNotEmpty) ...[
                    const SizedBox(height: 6),
                    Text(
                      _hint,
                      maxLines: 2,
                      textAlign: TextAlign.center,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(
                          fontSize: 11, color: Color(0xFFB06A86)),
                    ),
                  ],
                ],
              ),
            ),
            if (_dragHover) _buildDragMask(),
          ],
        ),
      ),
    );
  }

  Widget _buildHeader() {
    return Row(
      children: [
        const Icon(Icons.face_retouching_natural_rounded,
            color: Color(0xFFFF6FA5), size: 20),
        const SizedBox(width: 6),
        const Text(
          '形象选择',
          style: TextStyle(
            fontSize: 15,
            fontWeight: FontWeight.w800,
            color: Color(0xFF6F5060),
          ),
        ),
        const Spacer(),
        IconButton(
          visualDensity: VisualDensity.compact,
          icon: const Icon(Icons.close_rounded, color: Color(0xFFB06A86)),
          onPressed: _busy ? null : () => Navigator.of(context).pop(),
        ),
      ],
    );
  }

  Widget _buildNotice() {
    return Container(
      width: double.infinity,
      padding: const EdgeInsets.fromLTRB(12, 8, 12, 8),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [Color(0xFFFFE3EF), Color(0xFFEFE9FF)],
        ),
        borderRadius: BorderRadius.circular(16),
      ),
      child: const Text(
        '点选形象后角色窗会自动重载。自己的模型可点“添加模型”或直接拖进来，仅支持 .vrm/.glb。',
        style: TextStyle(fontSize: 11, height: 1.4, color: Color(0xFF8A5A72)),
      ),
    );
  }

  Widget _buildList() {
    if (_loading || _busy && _models.isEmpty) {
      return const Center(
        child: SizedBox(
          width: 22,
          height: 22,
          child: CircularProgressIndicator(
              strokeWidth: 2.4, color: Color(0xFFFF8FB8)),
        ),
      );
    }
    if (_models.isEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 18),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.person_outline_rounded,
                  size: 40, color: Color(0xFFE7B9CC)),
              const SizedBox(height: 8),
              const Text(
                '还没有可切换的模型',
                style: TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: Color(0xFF8A6B7B)),
              ),
              const SizedBox(height: 4),
              const Text(
                '把 VRoid 导出的 .vrm 文件添加进来，或打开模型文件夹放入',
                textAlign: TextAlign.center,
                style: TextStyle(fontSize: 11, color: Color(0xFFB098A6)),
              ),
            ],
          ),
        ),
      );
    }

    return ListView.builder(
      padding: const EdgeInsets.symmetric(vertical: 2),
      itemCount: _models.length,
      itemBuilder: (context, i) {
        final m = _models[i];
        final name = (m['name'] ?? m['file'] ?? '').toString();
        final file = (m['file'] ?? '').toString();
        final source = (m['source'] ?? '').toString();
        final sizeMB = m['sizeMB'];
        final calibrated = m['calibrated'] == true;
        final active = m['active'] == true;

        final subtitle = <String>[
          source == 'user' ? '我的模型' : '内置',
          if (sizeMB is num && sizeMB > 0) '${sizeMB}MB',
          file,
        ].join(' · ');

        return InkWell(
          borderRadius: BorderRadius.circular(12),
          onTap: active ? null : () => unawaited(_select(m)),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
            decoration: BoxDecoration(
              color: active ? const Color(0xFFFFE0EC) : Colors.transparent,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Row(
              children: [
                Icon(
                  active
                      ? Icons.check_circle_rounded
                      : Icons.face_outlined,
                  size: 20,
                  color: active
                      ? const Color(0xFFE0608E)
                      : const Color(0xFFC39AAE),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Flexible(
                            child: Text(
                              name,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: TextStyle(
                                fontSize: 13,
                                fontWeight: active
                                    ? FontWeight.w800
                                    : FontWeight.w600,
                                color: const Color(0xFF6F5060),
                              ),
                            ),
                          ),
                          if (!calibrated) ...[
                            const SizedBox(width: 6),
                            Container(
                              padding: const EdgeInsets.symmetric(
                                  horizontal: 6, vertical: 1),
                              decoration: BoxDecoration(
                                color: const Color(0xFFFFF0D6),
                                borderRadius: BorderRadius.circular(8),
                              ),
                              child: const Text(
                                '未校准',
                                style: TextStyle(
                                    fontSize: 9,
                                    color: Color(0xFFB07A2C)),
                              ),
                            ),
                          ],
                        ],
                      ),
                      Text(
                        subtitle,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                            fontSize: 10, color: Color(0xFFB098A6)),
                      ),
                    ],
                  ),
                ),
                if (!active)
                  const Icon(Icons.chevron_right_rounded,
                      size: 18, color: Color(0xFFD2A9BB)),
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _buildButtons() {
    return Column(
      children: [
        Row(
          children: [
            Expanded(
              child: FilledButton.icon(
                style: FilledButton.styleFrom(
                  backgroundColor: const Color(0xFFFF8FB8),
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(14)),
                ),
                onPressed:
                    (_busy || _importing) ? null : () => unawaited(_pickFiles()),
                icon: _importing
                    ? const SizedBox(
                        width: 16,
                        height: 16,
                        child: CircularProgressIndicator(
                            strokeWidth: 2, color: Colors.white),
                      )
                    : const Icon(Icons.add_rounded, size: 18),
                label: Text(_importing ? '导入中' : '添加模型',
                    style: const TextStyle(fontSize: 13)),
              ),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: OutlinedButton.icon(
                style: OutlinedButton.styleFrom(
                  foregroundColor: const Color(0xFFB06A86),
                  side: const BorderSide(color: Color(0xFFFFC7DD)),
                  padding: const EdgeInsets.symmetric(vertical: 10),
                  shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(14)),
                ),
                onPressed: _busy ? null : () => unawaited(_openFolder()),
                icon: const Icon(Icons.folder_open_rounded, size: 18),
                label: const Text('模型文件夹',
                    style: TextStyle(fontSize: 13)),
              ),
            ),
          ],
        ),
        const SizedBox(height: 6),
        TextButton.icon(
          onPressed: _busy ? null : () => unawaited(_resetDefault()),
          icon: const Icon(Icons.restart_alt_rounded, size: 17),
          label: const Text('恢复默认心轩', style: TextStyle(fontSize: 12)),
          style: TextButton.styleFrom(foregroundColor: const Color(0xFFB06A86)),
        ),
      ],
    );
  }

  Widget _buildDragMask() {
    return Positioned.fill(
      child: Container(
        decoration: BoxDecoration(
          color: const Color(0xFFFF8FB8).withValues(alpha: 0.18),
          borderRadius: BorderRadius.circular(24),
          border: Border.all(color: const Color(0xFFFF6FA5), width: 2.4),
        ),
        child: const Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(Icons.file_download_outlined,
                  size: 46, color: Color(0xFFE0608E)),
              SizedBox(height: 8),
              Text(
                '松开，把模型加进来',
                style: TextStyle(
                  fontSize: 15,
                  fontWeight: FontWeight.w800,
                  color: Color(0xFFE0608E),
                ),
              ),
              SizedBox(height: 4),
              Text(
                '仅支持 .vrm / .glb',
                style: TextStyle(fontSize: 11, color: Color(0xFFB06A86)),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
