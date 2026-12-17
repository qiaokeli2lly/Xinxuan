// 聊天面板内的音乐中心：选歌、播放控制、音量、导入本地歌曲。
// 数据全部来自 Electron 角色窗的 8011 接口；导入由 MusicLibrary 复制文件。

import 'dart:async';

import 'package:desktop_drop/desktop_drop.dart';
import 'package:file_picker/file_picker.dart';
import 'package:flutter/material.dart';

import '../../core/character_bridge.dart';
import '../../core/music_library.dart';

class MusicPanelDialog extends StatefulWidget {
  const MusicPanelDialog({super.key, required this.bridge});

  final PetCharBridge bridge;

  @override
  State<MusicPanelDialog> createState() => _MusicPanelDialogState();
}

class _MusicPanelDialogState extends State<MusicPanelDialog> {
  late final MusicLibrary _library = MusicLibrary(widget.bridge);

  Timer? _timer;
  List<Map<String, dynamic>> _tracks = const [];
  bool _loading = true;
  bool _importing = false;
  bool _dragHover = false;
  String? _deletingId;

  bool _playing = false;
  bool _paused = false;
  String _title = '';
  String? _currentFile;
  double _volume = 1.0;
  String _hint = '';

  @override
  void initState() {
    super.initState();
    unawaited(_refreshAll());
    _timer = Timer.periodic(const Duration(seconds: 2), (_) {
      unawaited(_refreshState());
    });
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  Future<void> _refreshAll() async {
    await Future.wait([_refreshTracks(), _refreshState()]);
    if (mounted) setState(() => _loading = false);
  }

  Future<void> _refreshTracks() async {
    final tracks = await widget.bridge.listMusic();
    if (!mounted) return;
    setState(() => _tracks = tracks);
  }

  Future<void> _refreshState() async {
    final data = await widget.bridge.musicState();
    if (!mounted || data == null) return;

    final r = data['renderer'];
    final c = data['current'];
    final renderer = r is Map ? r : null;
    final current = c is Map ? c : null;

    setState(() {
      _playing = renderer?['playing'] == true;
      _paused = renderer?['paused'] == true;
      _title = (renderer?['title'] ?? current?['title'] ?? '').toString();
      _currentFile = current?['file']?.toString();
      if (renderer?['volume'] is num) {
        _volume = (renderer!['volume'] as num).toDouble().clamp(0.0, 1.0);
      }
    });
  }

  Future<void> _run(Future<bool> Function() action,
      {String? failHint, Duration? settle}) async {
    final ok = await action();
    if (!ok && mounted) {
      setState(() => _hint = failHint ?? '3D 角色窗没有响应');
    }
    if (settle != null) await Future.delayed(settle);
    if (mounted) await _refreshState();
  }

  Future<void> _playFile(String file) async {
    await _run(
      () => widget.bridge.playMusic(track: file),
      settle: const Duration(milliseconds: 500),
    );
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
        allowedExtensions: MusicLibrary.allowedExtensions.toList(),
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
      _hint = '正在导入…';
    });
    try {
      final result = await _library.importFiles(paths);
      await _refreshTracks();
      if (!mounted) return;
      setState(() {
        _hint = result.copied > 0
            ? '已添加 ${result.copied} 首歌'
                '${result.skipped > 0 ? '，跳过 ${result.skipped} 个不支持或重复文件' : ''}'
            : '没有可导入的新歌曲（仅支持 mp3/wav/ogg/m4a/flac）';
      });
    } finally {
      if (mounted) setState(() => _importing = false);
    }
  }

  Future<void> _openFolder() async {
    final ok = await _library.openFolder();
    if (!mounted) return;
    setState(() {
      _hint = ok ? '已打开音乐文件夹，把歌拖进去即可' : '打不开音乐文件夹';
    });
  }

  Future<void> _confirmDelete(Map<String, dynamic> track) async {
    final file = (track['file'] ?? '').toString();
    final title = (track['title'] ?? file).toString();
    final external = track['external'] == true;
    final sourceLabel = (track['sourceLabel'] ?? '外部音乐文件夹').toString();
    if (file.isEmpty || _deletingId != null) return;

    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('删除歌曲'),
        content: Text(
          '确定把「$title」移入回收站吗？\n\n'
          '文件会进入系统回收站，需要时可以还原，不是永久删除。'
          '${external ? '\n\n注意：它来自 $sourceLabel，删除的是该文件夹里的原始文件。' : ''}',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('取消'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(
              backgroundColor: const Color(0xFFE0608E),
            ),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('移入回收站'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;

    setState(() {
      _deletingId = file;
      _hint = '正在删除…';
    });

    final result = await widget.bridge.deleteMusic(file);
    if (!mounted) return;

    if (result?['ok'] == true) {
      setState(() {
        _tracks = _tracks.where((t) => (t['file'] ?? '').toString() != file).toList();
        if (_currentFile == file) {
          _currentFile = null;
          _playing = false;
          _paused = false;
          _title = '';
        }
        _hint = '已移入回收站，可在系统回收站还原';
      });
      await Future.wait([_refreshTracks(), _refreshState()]);
    } else {
      final error = result?['error']?.toString() ?? 'delete_failed';
      setState(() {
        _hint = error == 'track_not_found'
            ? '没找到这个文件，列表可能已过期'
            : '删除失败：文件可能正在播放或被占用，请先停止播放再试';
      });
      await _refreshTracks();
    }

    if (mounted) setState(() => _deletingId = null);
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
              width: 330,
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
                  const SizedBox(height: 8),
                  _buildNowCard(),
                  const SizedBox(height: 10),
                  _buildListHeader(),
                  const SizedBox(height: 4),
                  Expanded(child: _buildTrackList()),
                  const SizedBox(height: 8),
                  _buildImportButtons(),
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
        const Icon(Icons.music_note_rounded,
            color: Color(0xFFFF6FA5), size: 20),
        const SizedBox(width: 6),
        const Text(
          '玄宝的歌单',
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
          onPressed: () => Navigator.of(context).pop(),
        ),
      ],
    );
  }

  Widget _buildNowCard() {
    return Container(
      padding: const EdgeInsets.fromLTRB(12, 10, 12, 8),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          colors: [Color(0xFFFFE3EF), Color(0xFFEFE9FF)],
        ),
        borderRadius: BorderRadius.circular(18),
      ),
      child: Column(
        children: [
          Row(
            children: [
              Icon(
                _playing && !_paused
                    ? Icons.graphic_eq_rounded
                    : Icons.music_note_outlined,
                size: 18,
                color: const Color(0xFFE0608E),
              ),
              const SizedBox(width: 6),
              Expanded(
                child: Text(
                  _title.isEmpty ? '还没有播放音乐' : _title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: Color(0xFF6F5060),
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 6),
          Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              IconButton(
                iconSize: 30,
                color: const Color(0xFFE0608E),
                icon: Icon(_paused
                    ? Icons.play_circle_fill_rounded
                    : Icons.pause_circle_filled_rounded),
                onPressed: () => unawaited(_run(
                  () => _paused || !_playing
                      ? widget.bridge.resumeMusic()
                      : widget.bridge.pauseMusic(),
                  settle: const Duration(milliseconds: 300),
                )),
              ),
              const SizedBox(width: 10),
              IconButton(
                iconSize: 26,
                color: const Color(0xFFB06A86),
                icon: const Icon(Icons.skip_next_rounded),
                onPressed: () => unawaited(_run(
                  widget.bridge.nextMusic,
                  settle: const Duration(milliseconds: 500),
                )),
              ),
              const SizedBox(width: 10),
              IconButton(
                iconSize: 24,
                color: const Color(0xFFB06A86),
                icon: const Icon(Icons.stop_circle_outlined),
                onPressed: () => unawaited(_run(
                  widget.bridge.stopMusic,
                  settle: const Duration(milliseconds: 300),
                )),
              ),
            ],
          ),
          Row(
            children: [
              const Icon(Icons.volume_up_rounded,
                  size: 16, color: Color(0xFFB06A86)),
              Expanded(
                child: SliderTheme(
                  data: SliderTheme.of(context).copyWith(
                    trackHeight: 3,
                    thumbShape:
                        const RoundSliderThumbShape(enabledThumbRadius: 7),
                    overlayShape:
                        const RoundSliderOverlayShape(overlayRadius: 14),
                  ),
                  child: Slider(
                    value: _volume.clamp(0.0, 1.0),
                    activeColor: const Color(0xFFFF8FB8),
                    inactiveColor: Colors.white,
                    onChanged: (v) => setState(() => _volume = v),
                    onChangeEnd: (v) => unawaited(
                        _run(() => widget.bridge.setMusicVolume(v))),
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _buildListHeader() {
    return Align(
      alignment: Alignment.centerLeft,
      child: Text(
        '全部歌曲（${_tracks.length}）',
        style: const TextStyle(
          fontSize: 12,
          fontWeight: FontWeight.w700,
          color: Color(0xFF8A6B7B),
        ),
      ),
    );
  }

  Widget _buildTrackList() {
    if (_loading) {
      return const Center(
        child: SizedBox(
          width: 22,
          height: 22,
          child: CircularProgressIndicator(
              strokeWidth: 2.4, color: Color(0xFFFF8FB8)),
        ),
      );
    }
    if (_tracks.isEmpty) {
      return Center(
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 18),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              const Icon(Icons.library_music_outlined,
                  size: 40, color: Color(0xFFE7B9CC)),
              const SizedBox(height: 8),
              const Text(
                '歌单还是空的',
                style: TextStyle(
                    fontSize: 13,
                    fontWeight: FontWeight.w700,
                    color: Color(0xFF8A6B7B)),
              ),
              const SizedBox(height: 4),
              const Text(
                '点下面“添加歌曲”，或把音乐文件直接拖进这个窗口',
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
      itemCount: _tracks.length,
      itemBuilder: (context, i) {
        final track = _tracks[i];
        final file = (track['file'] ?? '').toString();
        final title = (track['title'] ?? file).toString();
        final style = (track['style'] ?? '').toString();
        final selected = file.isNotEmpty && file == _currentFile;
        return InkWell(
          borderRadius: BorderRadius.circular(12),
          onTap: file.isEmpty ? null : () => unawaited(_playFile(file)),
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
            decoration: BoxDecoration(
              color: selected ? const Color(0xFFFFE0EC) : Colors.transparent,
              borderRadius: BorderRadius.circular(12),
            ),
            child: Row(
              children: [
                Icon(
                  selected && _playing && !_paused
                      ? Icons.graphic_eq_rounded
                      : Icons.music_note_outlined,
                  size: 18,
                  color: selected
                      ? const Color(0xFFE0608E)
                      : const Color(0xFFC39AAE),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        title,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(
                          fontSize: 13,
                          fontWeight:
                              selected ? FontWeight.w800 : FontWeight.w500,
                          color: const Color(0xFF6F5060),
                        ),
                      ),
                      if (style.isNotEmpty)
                        Text(
                          style,
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: const TextStyle(
                              fontSize: 10, color: Color(0xFFB098A6)),
                        ),
                    ],
                  ),
                ),
                const SizedBox(width: 4),
                if (_deletingId == file)
                  const SizedBox(
                    width: 22,
                    height: 22,
                    child: Padding(
                      padding: EdgeInsets.all(3),
                      child: CircularProgressIndicator(
                          strokeWidth: 2, color: Color(0xFFE0608E)),
                    ),
                  )
                else
                  IconButton(
                    visualDensity: VisualDensity.compact,
                    tooltip: '删除文件',
                    iconSize: 19,
                    icon: const Icon(Icons.delete_outline_rounded),
                    color: const Color(0xFFC39AAE),
                    onPressed: file.isEmpty
                        ? null
                        : () => unawaited(_confirmDelete(track)),
                  ),
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _buildImportButtons() {
    return Row(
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
            onPressed: _importing ? null : () => unawaited(_pickFiles()),
            icon: _importing
                ? const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(
                        strokeWidth: 2, color: Colors.white),
                  )
                : const Icon(Icons.add_rounded, size: 18),
            label: Text(_importing ? '导入中' : '添加歌曲',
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
            onPressed: () => unawaited(_openFolder()),
            icon: const Icon(Icons.folder_open_rounded, size: 18),
            label: const Text('音乐文件夹', style: TextStyle(fontSize: 13)),
          ),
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
          border: Border.all(
              color: const Color(0xFFFF6FA5), width: 2.4),
        ),
        child: const Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(Icons.file_download_outlined,
                  size: 46, color: Color(0xFFE0608E)),
              SizedBox(height: 8),
              Text(
                '松开，把歌加进来',
                style: TextStyle(
                  fontSize: 15,
                  fontWeight: FontWeight.w800,
                  color: Color(0xFFE0608E),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
