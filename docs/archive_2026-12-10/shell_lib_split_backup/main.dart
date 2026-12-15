// window_manager 的 0.5.x 兼容 API（WindowOptions / setAsFrameless 等）。
// ignore_for_file: deprecated_member_use
/// 桌宠应用入口：透明、无边框、置顶窗口。
library;

import 'dart:io';

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:window_manager/legacy.dart';

import 'app_state.dart';
import 'ui/pet_window.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();

  if (Platform.isWindows) {
    // 强制 WebView2 默认背景透明，规避内核默认白/灰底的闪烁。
    // 00FFFFFF 为 ARGB：Alpha=00 表示全透明。
    try {
      await Process.run('cmd', [
        '/c',
        'setx',
        'WEBVIEW2_DEFAULT_BACKGROUND_COLOR',
        '00FFFFFF',
      ]);
    } catch (e) {
      debugPrint('设置 WEBVIEW2_DEFAULT_BACKGROUND_COLOR 失败: $e');
    }
  }

  await windowManager.ensureInitialized();

  const windowOptions = WindowOptions(
    size: Size(360, 520),
    minimumSize: Size(200, 300), // 允许滚轮缩小，下限 200x300
    center: false,
    backgroundColor: Colors.transparent, // 绝对透明
    skipTaskbar: false,
    titleBarStyle: TitleBarStyle.hidden,
  );

  await windowManager.waitUntilReadyToShow(windowOptions, () async {
    // 彻底干掉 Windows 蓝色标题栏
    await windowManager.setAsFrameless();
    await windowManager.setAlwaysOnTop(true);
    // 初始位置：右下角
    final display = await windowManager.getBounds();
    const width = 360.0;
    const height = 520.0;
    final x = display.right - width - 16;
    final y = display.bottom - height - 16;
    await windowManager.setPosition(Offset(x, y));
    await windowManager.show();
    await windowManager.focus();
  });

  final appState = AppState();
  // 初始化不阻塞首帧；内部已做异常兜底。
  appState.init();

  runApp(
    ChangeNotifierProvider.value(
      value: appState,
      child: MaterialApp(
        debugShowCheckedModeBanner: false,
        color: Colors.transparent,
        theme: ThemeData(
          scaffoldBackgroundColor: Colors.transparent,
          canvasColor: Colors.transparent,
          useMaterial3: true,
        ),
        home: const PetWindow(),
      ),
    ),
  );
}
