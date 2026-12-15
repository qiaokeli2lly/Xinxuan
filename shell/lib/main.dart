// window_manager 的 0.5.x 兼容 API（WindowOptions / setAsFrameless 等）。
// ignore_for_file: deprecated_member_use
/// 桌宠应用入口：透明、无边框、置顶窗口。
library;

import 'package:flutter/material.dart';
import 'package:provider/provider.dart';
import 'package:window_manager/legacy.dart';

import 'app_state.dart';
import 'chat_window_prefs.dart';
import 'ui/pet_window.dart';
import 'window_geometry.dart';

/// Windows 工作区读取在 `window_geometry.dart`，胶囊态与面板态共用 DPI 换算。
Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();

  await windowManager.ensureInitialized();

  final prefs = await ChatWindowPrefs.load();
  final dpr = WidgetsBinding
      .instance.platformDispatcher.views.first.devicePixelRatio;
  // 窗口管理器用逻辑像素；工作区也换算成逻辑像素再夹紧。
  final workArea = getWorkAreaLogical(dpr);

  // 聊天窗是独立胶囊，不按角色窗位置计算。
  final savedBubble = prefs.bubblePosition;
  final bubbleRect = savedBubble == null
      ? Rect.fromLTWH(
          workArea.right - bubbleWindowSize.width - 24,
          // 默认放右上角：右下角常被输入法/迅雷等置顶浮层盖住，用户看不到也点不到。
          workArea.top + 24,
          bubbleWindowSize.width,
          bubbleWindowSize.height,
        )
      : Rect.fromLTWH(
          savedBubble.dx,
          savedBubble.dy,
          bubbleWindowSize.width,
          bubbleWindowSize.height,
        );
  final Rect initialRect = clampRectToWorkArea(bubbleRect, workArea);

  final windowOptions = WindowOptions(
    size: initialRect.size,
    // 3D 胶囊必须允许低于原来的 200×300 下限。
    minimumSize: bubbleWindowSize,
    center: false,
    backgroundColor: Colors.transparent, // 绝对透明
    skipTaskbar: false,
    titleBarStyle: TitleBarStyle.hidden,
  );

  await windowManager.waitUntilReadyToShow(windowOptions, () async {
    // 彻底干掉 Windows 蓝色标题栏
    await windowManager.setAsFrameless();
    // 圆形气泡不能带系统矩形投影，否则透明窗口会露出一个方形阴影框。
    await windowManager.setHasShadow(false);
    await windowManager.setAlwaysOnTop(true);
    await windowManager.setMinimumSize(bubbleWindowSize);
    await windowManager.setResizable(true);
    await windowManager.setBounds(initialRect);
    await windowManager.show();
    // 气泡窗口不拦截鼠标穿透；用户点击/拖动都应交给 Flutter 手势。
    await windowManager.setIgnoreMouseEvents(false);
    // 先降再升，强制把窗口重新放到置顶组最前面；只 setAlwaysOnTop(true)
    // 在窗口已经是 TOPMOST 时不会重新排序，会被输入法/迅雷浮层压住。
    await windowManager.setAlwaysOnTop(false);
    await windowManager.setAlwaysOnTop(true);
    await windowManager.focus();
  });

  final savedPanel = prefs.panelPosition;
  final initialPanelPosition = savedPanel == null
      ? null
      : clampRectToWorkArea(
          Rect.fromLTWH(
            savedPanel.dx,
            savedPanel.dy,
            panelWindowSize.width,
            panelWindowSize.height,
          ),
          workArea,
        ).topLeft;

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
        home: PetWindow(
          initialPanelPosition: initialPanelPosition,
        ),
      ),
    ),
  );
}
