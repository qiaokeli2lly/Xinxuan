import 'package:flutter/material.dart';
import 'package:webview_windows/webview_windows.dart';

import '../../core/live2d_controller.dart';
import 'async_loader.dart';

/// Live2D WebView 的控制器。
///
/// 职责：
/// - 管理 `WebviewController` / `Live2DController` 的生命周期（统一在 dispose 释放）；
/// - 暴露 `LoadState<bool>` 让 UI 区分 Loading / Ready / Failure；
/// - 对外提供 live2d 动作调用（nudge / playTimeline / applyMood / loadModel /
///   playMotion / setExpression / availableLists），内部做 ready 守卫。
///
/// initialize 序列与重构前能跑的版本逐字一致：
/// 环境注入 → initialize → 透明背景 → loadUrl → Success。
/// 中间不加任何额外的设背景 / 注入脚本调用。
class Live2DViewController extends ChangeNotifier {
  final WebviewController _webview = WebviewController();
  late final Live2DController _live2d = Live2DController(_webview);

  LoadState<bool> _state = const Loading<bool>();
  bool _disposed = false;

  LoadState<bool> get state => _state;
  bool get isReady => _state is Success<bool>;
  WebviewController get webview => _webview;

  Future<void> initialize() async {
    if (_disposed) return;
    try {
      // 启动参数必须在 initialize() 之前注入；WebView 环境全进程只初始化一次
      try {
        await WebviewController.initializeEnvironment(
          additionalArguments: '--enable-transparent-visuals --disable-gpu',
        );
      } catch (e) {
        debugPrint('debug: WebView 环境已初始化，跳过参数注入: $e');
      }
      await _webview.initialize();
      await _webview.setBackgroundColor(Colors.transparent);
      await _webview.loadUrl('http://127.0.0.1:8080/index.html');
      if (_disposed) return;
      _state = const Success<bool>(true);
      notifyListeners();
    } catch (e) {
      debugPrint('debug: WebView 初始化失败: $e');
      if (_disposed) return;
      _state = Failure<bool>(e, StackTrace.current);
      notifyListeners();
    }
  }

  void nudge() {
    if (!isReady) return;
    _live2d.nudge();
  }

  void playTimeline(Map<String, dynamic> timeline) {
    if (!isReady) return;
    _live2d.playTimeline(timeline);
  }

  Future<void> applyMood(double p, double a, String emotion) async {
    if (!isReady) return;
    await _live2d.applyMood(p, a, emotion);
  }

  Future<void> loadModel(String path) async {
    if (!isReady) return;
    await _live2d.loadModel(path);
  }

  Future<void> playMotion(String name) async {
    if (!isReady) return;
    await _live2d.playMotion(name);
  }

  Future<void> setExpression(String name) async {
    if (!isReady) return;
    await _live2d.setExpression(name);
  }

  /// 返回 `(motions, expressions)`。未就绪时返回空列表，避免调用方额外判空。
  Future<({List<String> motions, List<String> expressions})>
      availableLists() async {
    if (!isReady) {
      return (motions: <String>[], expressions: <String>[]);
    }
    final lists = await _live2d.availableLists();
    return (motions: lists.motions, expressions: lists.expressions);
  }

  @override
  void dispose() {
    _disposed = true;
    _live2d.dispose();
    _webview.dispose();
    super.dispose();
  }
}

/// Live2D 视图。
///
/// 刻意用 StatefulWidget + setState，复刻重构前能跑版本的 `_buildAvatarArea`
/// 重建语义：Webview 就绪后才挂载，父链上没有 AnimatedBuilder、没有
/// RepaintBoundary。platform view（Win32 子窗口）的透明合成对 Flutter 侧
/// 的持有/重建方式敏感，与能跑版本的结构保持一致是最高优先级。
class Live2DView extends StatefulWidget {
  final Live2DViewController controller;

  const Live2DView({super.key, required this.controller});

  @override
  State<Live2DView> createState() => _Live2DViewState();
}

class _Live2DViewState extends State<Live2DView> {
  @override
  void initState() {
    super.initState();
    widget.controller.addListener(_onControllerChanged);
  }

  void _onControllerChanged() {
    if (mounted) setState(() {});
  }

  @override
  void didUpdateWidget(covariant Live2DView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.controller != widget.controller) {
      oldWidget.controller.removeListener(_onControllerChanged);
      widget.controller.addListener(_onControllerChanged);
    }
  }

  @override
  void dispose() {
    widget.controller.removeListener(_onControllerChanged);
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return switch (widget.controller.state) {
      Loading<bool>() => const _LoadingView(),
      Success<bool>() => Container(
          color: Colors.transparent,
          child: Webview(
            widget.controller.webview,
            permissionRequested: (url, kind, isUserInitiated) async =>
                WebviewPermissionDecision.deny,
          ),
        ),
      Failure<bool>() => const _ErrorView(),
    };
  }
}

class _LoadingView extends StatelessWidget {
  const _LoadingView();

  @override
  Widget build(BuildContext context) {
    return const Center(
      child: SizedBox(
        width: 30,
        height: 30,
        child: CircularProgressIndicator(
          strokeWidth: 2,
          color: Colors.white54,
        ),
      ),
    );
  }
}

class _ErrorView extends StatelessWidget {
  const _ErrorView();

  @override
  Widget build(BuildContext context) {
    return const Center(
      child: Text(
        'Live2D 加载失败',
        style: TextStyle(color: Colors.white70, fontSize: 12),
      ),
    );
  }
}