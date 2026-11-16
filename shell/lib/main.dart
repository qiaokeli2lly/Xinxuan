// window_manager 的 0.5.x 兼容 API（WindowOptions / setAsFrameless 等）。
// ignore_for_file: deprecated_member_use
/// 桌宠应用入口：透明、无边框、置顶窗口。
library;

import 'dart:ffi' hide Size;
import 'dart:io';

import 'package:ffi/ffi.dart';
import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:window_manager/legacy.dart';

import 'app_state.dart';
import 'ui/pet_window.dart';

/// 在当前进程环境里设置环境变量（Windows kernel32 SetEnvironmentVariableW）。
///
/// 为什么不用 setx：setx 只写注册表，对「之后启动的进程」才生效，
/// 但 WebView2 的浏览器进程是从当前 Flutter 进程 fork 出去的，继承的是
/// 当前进程环境变量 —— 所以必须在当前进程内直接设，WebView2 才能继承到
/// WEBVIEW2_DEFAULT_BACKGROUND_COLOR，实现透明背景。
void _setEnvVar(String name, String value) {
  final kernel32 = DynamicLibrary.open('kernel32.dll');
  final setEnv = kernel32.lookupFunction<
      Int32 Function(Pointer<Utf16>, Pointer<Utf16>),
      int Function(Pointer<Utf16>, Pointer<Utf16>)>('SetEnvironmentVariableW');
  final namePtr = name.toNativeUtf16();
  final valuePtr = value.toNativeUtf16();
  try {
    setEnv(namePtr, valuePtr);
  } finally {
    malloc.free(namePtr);
    malloc.free(valuePtr);
  }
}

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();

  if (Platform.isWindows) {
    // 1) 当前进程直接设（WebView2 子进程能继承到，这是关键）
    _setEnvVar('WEBVIEW2_DEFAULT_BACKGROUND_COLOR', '00FFFFFF');
    // 2) 同时 setx 持久化，保证以后冷启动也生效（双保险）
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
