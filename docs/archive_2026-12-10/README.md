# 2026-12-10 归档

本目录保存从现行源码/根目录移出的历史文件，不是删除，后续仍可查阅。

## 本次归档

- `README_Live2D_历史版.md`：根 README 的旧版，描述 Live2D/WebView 架构；现根 README 已改为 3D 架构。
- `shell_lib_split_backup/`：`shell/lib_split_backup/` 整目录，未完成的组件化拆分备份，当前 `shell/lib/` 不引用。
- `pet_window_备份.dart`：`shell/lib/ui/pet_window 备份.dart` 的旧快照，当前入口不引用。
- `网页原型_20261120/`：早期网页版 `心轩的房间.html`，不属于当前 Electron/Flutter 运行链路。
- `history_import_old.py`：旧版历史导入脚本，带硬编码旧路径；当前主线为 `core/history_import_v2.py`。

## 说明

- 本次只移动未引用旧代码和旧文档，没有删除用户数据、数据库、模型或 Live2D 资产。
- `shell/assets/live2d/`、`webview_windows` 仍保留，作为 `XINXUAN_CHARACTER_BACKEND=live2d` 的显式回滚路径。
