import 'package:flutter/material.dart';
import 'package:window_manager/legacy.dart';

import '../../app_state.dart';
import '../dialogs/panels.dart';
import 'import_controller.dart';
import 'live2d_view.dart';
import 'model_registry.dart';

/// 右键多级菜单协调器。
///
/// 职责：所有菜单/对话框的显隐、异步数据加载（动作/表情/模型列表）都在这消化，
/// 父组件只负责 `openRootMenu(context, details)` 一次调用。
class ContextMenuCoordinator {
  final AppState? Function() _getAppState;
  final Live2DViewController _live2d;
  final ModelRegistry _modelRegistry;
  final ImportController _importController;
  final VoidCallback _onToggleChat;
  final Future<void> Function(String path) _onSwitchModel;
  final Future<bool> Function() _refreshModels;

  ContextMenuCoordinator({
    required AppState? Function() getAppState,
    required Live2DViewController live2d,
    required ModelRegistry modelRegistry,
    required ImportController importController,
    required VoidCallback onToggleChat,
    required Future<void> Function(String path) onSwitchModel,
    required Future<bool> Function() refreshModels,
  })  : _getAppState = getAppState,
        _live2d = live2d,
        _modelRegistry = modelRegistry,
        _importController = importController,
        _onToggleChat = onToggleChat,
        _onSwitchModel = onSwitchModel,
        _refreshModels = refreshModels;

  Future<void> openRootMenu(
      BuildContext context, TapDownDetails details) async {
    if (!_live2d.isReady) return;
    final RenderBox overlayBox =
        Overlay.of(context).context.findRenderObject() as RenderBox;
    final RelativeRect position = RelativeRect.fromRect(
      Rect.fromPoints(details.globalPosition, details.globalPosition),
      Offset.zero & overlayBox.size,
    );

    final lists = await _live2d.availableLists();
    final List<String> motions = lists.motions;
    final List<String> expressions = lists.expressions;
    if (!context.mounted) return;

    bool isBlank = true;
    try {
      final api = _getAppState()?.api;
      if (api != null) {
        final data = await api.listSaves();
        isBlank = (data['personality_is_blank'] as bool?) ?? true;
      }
    } catch (_) {}
    if (!context.mounted) return;

    final List<PopupMenuEntry<Object>> entries = [
      PopupMenuItem<Object>(value: ('panel', ''), child: Text('📊 状态面板')),
      PopupMenuItem<Object>(value: ('toggle_chat', ''), child: Text('💬 展开/收起聊天')),
      const PopupMenuDivider(),
      PopupMenuItem<Object>(
        value: ('memory_root', ''),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            const Text('🧠 记忆与灵魂'),
            if (isBlank) ...[
              const SizedBox(width: 6),
              const Text('🔴(未完善)',
                  style: TextStyle(fontSize: 10, color: Colors.redAccent)),
            ],
            const SizedBox(width: 4),
            const Icon(Icons.chevron_right, size: 16, color: Colors.grey),
          ],
        ),
      ),
      PopupMenuItem<Object>(
        value: ('avatar_root', ''),
        child: const Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Text('🎭 形象与动作'),
            SizedBox(width: 4),
            Icon(Icons.chevron_right, size: 16, color: Colors.grey),
          ],
        ),
      ),
      const PopupMenuDivider(),
      PopupMenuItem<Object>(
        value: ('quit', ''),
        child: const Text('❌ 退出', style: TextStyle(color: Colors.grey)),
      ),
    ];

    final Object? result = await showMenu<Object>(
        context: context, position: position, items: entries);
    if (!context.mounted || result is! (String, String)) return;
    final (kind, name) = result;

    switch (kind) {
      case 'panel':
        await _showPanelDialog(context);
      case 'toggle_chat':
        _onToggleChat();
      case 'memory_root':
        await _openMemoryRootMenu(context, position, isBlank: isBlank);
      case 'avatar_root':
        await _openAvatarRootMenu(context, position, motions, expressions);
      case 'quit':
        try {
          await windowManager.close();
        } catch (_) {}
    }
  }

  Future<void> _openMemoryRootMenu(
    BuildContext context,
    RelativeRect position, {
    required bool isBlank,
  }) async {
    final entries = <PopupMenuEntry<Object>>[];
    if (isBlank) {
      entries.add(const PopupMenuItem<Object>(
        enabled: false,
        value: 'memory_warning',
        child: Text('⚠️ 角色还未塑造，请点击下方"导入设定"！',
            style: TextStyle(color: Colors.orangeAccent, fontSize: 11)),
      ));
      entries.add(const PopupMenuDivider());
    }
    entries.addAll(const [
      PopupMenuItem<Object>(
          value: 'memory_import',
          child: ListTile(
              leading: Icon(Icons.download, size: 20),
              title: Text('📥 导入记忆'),
              dense: true,
              contentPadding: EdgeInsets.zero)),
      PopupMenuItem<Object>(
          value: 'memory_archive',
          child: ListTile(
              leading: Icon(Icons.auto_stories, size: 20),
              title: Text('📚 记忆档案馆'),
              dense: true,
              contentPadding: EdgeInsets.zero)),
      PopupMenuItem<Object>(
          value: 'save_manage',
          child: ListTile(
              leading: Icon(Icons.save_alt, size: 20),
              title: Text('📂 角色与存档管理'),
              dense: true,
              contentPadding: EdgeInsets.zero)),
      PopupMenuItem<Object>(
          value: 'personality_tweak',
          child: ListTile(
              leading: Icon(Icons.tune, size: 20),
              title: Text('⚖️ 性格微调'),
              dense: true,
              contentPadding: EdgeInsets.zero)),
    ]);

    final Object? choice = await showMenu<Object>(
        context: context, position: position, items: entries);
    if (!context.mounted || choice is! String) return;

    switch (choice) {
      case 'memory_import':
        await _openMemoryImportMenu(context, position);
      case 'memory_archive':
        await _showMemoryArchiveDialog(context);
      case 'save_manage':
        await _showSaveManagerDialog(context);
      case 'personality_tweak':
        await _showPersonalityTweakDialog(context);
    }
  }

  Future<void> _openAvatarRootMenu(
    BuildContext context,
    RelativeRect position,
    List<String> motions,
    List<String> expressions,
  ) async {
    await _refreshModels();
    if (!context.mounted) return;

    final entries = <PopupMenuEntry<Object>>[];

    entries.add(const PopupMenuItem<Object>(
        enabled: false,
        value: 'avatar_section_model',
        child: Text('🔄 切换模型',
            style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13))));
    for (final m in _modelRegistry.models) {
      final bool isActive = m['path'] == _modelRegistry.activeModelPath;
      entries.add(PopupMenuItem<Object>(
        value: ('model', m['path']!),
        child: Row(children: [
          if (isActive)
            const Icon(Icons.check, size: 16, color: Colors.pinkAccent)
          else
            const SizedBox(width: 16),
          const SizedBox(width: 4),
          Expanded(child: Text(m['name']!)),
        ]),
      ));
    }

    entries.add(const PopupMenuDivider());
    entries.add(const PopupMenuItem<Object>(
        enabled: false,
        value: 'avatar_section_motion',
        child: Text('🎬 播放动作',
            style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13))));
    if (motions.isEmpty) {
      entries.add(const PopupMenuItem<Object>(
          enabled: false,
          value: 'avatar_no_motion',
          child: Text('该模型无动作',
              style: TextStyle(fontSize: 12, color: Colors.grey))));
    } else {
      for (final motion in motions) {
        entries.add(PopupMenuItem<Object>(
            value: ('motion', motion), child: Text(motion)));
      }
    }

    entries.add(const PopupMenuDivider());
    entries.add(const PopupMenuItem<Object>(
        enabled: false,
        value: 'avatar_section_expr',
        child: Text('😊 切换表情',
            style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13))));
    if (expressions.isEmpty) {
      entries.add(const PopupMenuItem<Object>(
          enabled: false,
          value: 'avatar_no_expr',
          child: Text('该模型无表情',
              style: TextStyle(fontSize: 12, color: Colors.grey))));
    } else {
      for (final exp in expressions) {
        entries.add(PopupMenuItem<Object>(
            value: ('expression', exp), child: Text(exp)));
      }
    }

    final Object? result = await showMenu<Object>(
        context: context, position: position, items: entries);
    if (!context.mounted || result is! (String, String)) return;
    final (kind, name) = result;
    switch (kind) {
      case 'model':
        await _onSwitchModel(name);
      case 'motion':
        await _live2d.playMotion(name);
      case 'expression':
        await _live2d.setExpression(name);
    }
  }

  Future<void> _openMemoryImportMenu(
      BuildContext context, RelativeRect position) async {
    const userHistory = 'type:user_history';
    const agentLore = 'type:agent_lore';
    const knowledge = 'type:knowledge';

    final Object? choice = await showMenu<Object>(
      context: context,
      position: position,
      items: const [
        PopupMenuDivider(),
        PopupMenuItem<Object>(
          enabled: false,
          value: 'section:memory-type',
          child: Text('选择导入来源',
              style: TextStyle(fontWeight: FontWeight.bold, fontSize: 13)),
        ),
        PopupMenuItem<Object>(
          value: userHistory,
          child: ListTile(
            leading: Icon(Icons.person, size: 20, color: Colors.blueAccent),
            title: Text('👤 导入历史聊天'),
            subtitle: Text('认识我', style: TextStyle(fontSize: 11)),
            contentPadding: EdgeInsets.zero,
            dense: true,
          ),
        ),
        PopupMenuItem<Object>(
          value: agentLore,
          child: ListTile(
            leading: Icon(Icons.theaters, size: 20, color: Colors.pinkAccent),
            title: Text('🎭 导入小说设定'),
            subtitle: Text('塑造角色', style: TextStyle(fontSize: 11)),
            contentPadding: EdgeInsets.zero,
            dense: true,
          ),
        ),
        PopupMenuItem<Object>(
          value: knowledge,
          child: ListTile(
            leading: Icon(Icons.menu_book, size: 20, color: Colors.tealAccent),
            title: Text('📚 导入知识库'),
            subtitle: Text('纯资料', style: TextStyle(fontSize: 11)),
            contentPadding: EdgeInsets.zero,
            dense: true,
          ),
        ),
        PopupMenuDivider(),
      ],
    );
    if (!context.mounted || choice is! String) return;

    final importType = choice.split(':').last;
    await _openMemorySourceMenu(context, position, importType);
  }

  Future<void> _openMemorySourceMenu(
    BuildContext context,
    RelativeRect position,
    String importType,
  ) async {
    const fromFile = 'from_file';
    const fromFolder = 'from_folder';
    const fromClipboard = 'from_clipboard';
    const fromWebpage = 'from_webpage';
    const fromFileSummary = 'from_file_summary';

    final Object? choice = await showMenu<Object>(
      context: context,
      position: position,
      items: const [
        PopupMenuItem<Object>(value: fromFile, child: Text('📄 从文件导入')),
        PopupMenuItem<Object>(
            value: fromFolder, child: Text('📁 从文件夹导入（跳过 user 目录）')),
        PopupMenuItem<Object>(value: fromClipboard, child: Text('📋 从剪贴板导入')),
        PopupMenuItem<Object>(
            value: fromFileSummary, child: Text('🔒 仅导入脱敏摘要')),
        PopupMenuItem<Object>(
            value: fromWebpage, child: Text('🌐 一键读取网页 (实验性)')),
      ],
    );
    if (!context.mounted || choice is! String) return;

    switch (choice) {
      case fromFile:
        await _importController.pickFileAndImport(
            summary: false, importType: importType);
      case fromFolder:
        await _importController.pickFolderAndImport(importType: importType);
      case fromClipboard:
        await _importController.importFromClipboard(importType: importType);
      case fromFileSummary:
        await _importController.pickFileAndImport(
            summary: true, importType: importType);
      case fromWebpage:
        await _showWebpageHint(context);
    }
  }

  Future<void> _showWebpageHint(BuildContext context) async {
    if (!context.mounted) return;
    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('一键读取网页 (实验性)'),
        content: const Text('请使用浏览器插件导出聊天记录，然后用「从文件导入」。'),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(),
            child: const Text('知道了'),
          ),
        ],
      ),
    );
  }

  Future<void> _showPanelDialog(BuildContext context) async {
    showDialog<void>(
      context: context,
      barrierColor: Colors.black26,
      builder: (_) => materialWrap(
        StatusPanelDialog(api: _getAppState()?.api),
      ),
    );
  }

  Future<void> _showSaveManagerDialog(BuildContext context) async {
    await _refreshModels();
    if (!context.mounted) return;
    await showDialog<void>(
      context: context,
      barrierColor: Colors.black26,
      builder: (_) => materialWrap(
        SaveManagerDialog(
          api: _getAppState()?.api,
          models: List<Map<String, String>>.from(_modelRegistry.models),
          activeModelPath: _modelRegistry.activeModelPath,
          onSwitchModel: _onSwitchModel,
        ),
      ),
    );
  }

  Future<void> _showPersonalityTweakDialog(BuildContext context) async {
    showDialog<void>(
      context: context,
      barrierColor: Colors.black26,
      builder: (_) => materialWrap(
        PersonalityTweakDialog(api: _getAppState()?.api),
      ),
    );
  }

  Future<void> _showMemoryArchiveDialog(BuildContext context) async {
    await showDialog<void>(
      context: context,
      barrierColor: Colors.black26,
      builder: (_) => materialWrap(
        MemoryArchiveDialog(api: _getAppState()?.api),
      ),
    );
  }
}