/// Live2D 控制器：把散落在 PetWindow 里的 executeScript 调用统一封装。
///
/// UI 层只调用本类的方法（playMotion / setExpression / nudge / applyMood /
/// loadModel），不再直接拼 JS 字符串、也不再直接持有 WebviewController。
library;

import 'dart:async';
import 'dart:convert';

import 'package:webview_windows/webview_windows.dart';

class Live2DController {
  final WebviewController webview;

  Live2DController(this.webview);

  /// 当前正在播放的动作时间轴定时器。
  Timer? _timelineTimer;

  /// WebView 是否已初始化（可安全执行脚本）。
  bool get isReady => webview.value.isInitialized;

  /// 播放一个动作（找不到时返回 false，不抛异常）。
  Future<void> playMotion(String name) async {
    await _run("window.playLive2DMotion(${jsonEncode(name)})");
  }

  /// 切换表情（找不到时返回 false，不抛异常）。
  Future<void> setExpression(String name) async {
    await _run("window.playLive2DExpression(${jsonEncode(name)})");
  }

  /// 切换到指定模型路径。
  Future<void> loadModel(String path) async {
    await _run("window.loadModel(${jsonEncode(path)})");
  }

  /// 轻触发一次随机微动作（没有动作列表时退回 idle，失败静默）。
  Future<void> nudge() async {
    const js = """
(() => {
  const arr = window.availableMotions || [];
  const pick = arr.length ? arr[Math.floor(Math.random() * arr.length)] : 'idle';
  return window.playLive2DMotion(pick);
})()
""";
    await _run(js);
  }

  /// 基于后端 PAD 数值做数学区间表情映射，联动 Live2D 表情/动作。
  ///
  /// - P > 0.3 且 A > 0.3 → 开心
  /// - P < -0.3 且 A > 0.3 → 生气/惊吓
  /// - P < -0.3 且 A < -0.3 → 难过
  /// 数值全为 0（如指令类回复）时退回 emotion 字符串兜底。
  Future<void> applyMood(double p, double a, String emotion) async {
    final List<String> expCandidates;
    final List<String> motionCandidates;
    if (p > 0.3 && a > 0.3) {
      expCandidates = const ['开心', '笑', 'smile', 'happy', 'red'];
      motionCandidates = const ['happy', 'tap_head', 'idle'];
    } else if (p < -0.3 && a > 0.3) {
      expCandidates = const ['生气', '怒', 'angry', 'shock', 'black'];
      motionCandidates = const ['angry', 'shock', 'idle'];
    } else if (p < -0.3 && a < -0.3) {
      expCandidates = const ['哭', '难过', 'sad', 'sadness', 'black'];
      motionCandidates = const ['sad', 'idle'];
    } else if (p == 0.0 && a == 0.0 && emotion.isNotEmpty) {
      expCandidates = emotionExpressionCandidates(emotion);
      motionCandidates = const [];
    } else {
      return;
    }
    if (expCandidates.isEmpty && motionCandidates.isEmpty) return;

    final js = """
(() => {
  const exps = window.availableExpressions || [];
  const expCands = ${jsonEncode(expCandidates)};
  for (const name of expCands) {
    if (exps.indexOf(name) >= 0) { return window.playLive2DExpression(name); }
  }
  const motions = window.availableMotions || [];
  const motionCands = ${jsonEncode(motionCandidates)};
  for (const name of motionCands) {
    if (motions.indexOf(name) >= 0) { return window.playLive2DMotion(name); }
  }
  return false;
})()
""";
    await _run(js);
  }

  /// 读取当前模型可用的动作/表情列表。
  Future<({List<String> motions, List<String> expressions})>
      availableLists() async {
    if (!isReady) {
      return (motions: const <String>[], expressions: const <String>[]);
    }
    try {
      final raw = await webview.executeScript(
        "JSON.stringify({motions: window.availableMotions,"
        " expressions: window.availableExpressions})") as String?;
      if (raw == null || raw.isEmpty) {
        return (motions: const <String>[], expressions: const <String>[]);
      }
      final map = jsonDecode(raw) as Map<String, dynamic>;
      final motions = (map['motions'] as List? ?? [])
          .map((e) => e.toString())
          .toList();
      final expressions = (map['expressions'] as List? ?? [])
          .map((e) => e.toString())
          .toList();
      return (motions: motions, expressions: expressions);
    } catch (_) {
      return (motions: const <String>[], expressions: const <String>[]);
    }
  }

  /// emotion 字符串 → 表情名候选（指令类回复的兜底映射）。
  List<String> emotionExpressionCandidates(String emotion) {
    switch (emotion) {
      case 'happy':
      case 'excited':
        return const ['开心', '笑', 'smile', 'happy', 'red'];
      case 'sad':
      case 'tired':
        return const ['哭', '难过', 'sad', 'black'];
      case 'calm':
      case '认真':
        return const ['平静', 'normal', 'calm'];
      case '微笑':
        return const ['微笑', '笑', 'smile'];
      default:
        return const [];
    }
  }

  /// 统一执行脚本，失败静默（Live2D 联动不应打断主流程）。
  Future<void> _run(String js) async {
    if (!isReady) return;
    try {
      await webview.executeScript(js);
    } catch (_) {}
  }

  // ---------------- 动作时间轴播放 ----------------

  /// 播放后端合成的高频时间轴。
  ///
  /// 数据格式（与 LayeredMotionEngine.compose 对齐）：
  /// ```
  /// {
  ///   "duration": 1.5, "fps": 30,
  ///   "params": {"ParamAngleY": {"min":..,"max":..,"default":..}},
  ///   "timeline": {"ParamAngleY": [{"t":0.0,"v":0.0}, ...]}
  /// }
  /// ```
  /// 未初始化 / 格式不对 / 参数为空时直接忽略，绝不抛异常。
  void playTimeline(Map<String, dynamic> actionData) {
    stopTimeline();
    if (!isReady) return;

    final duration = (actionData['duration'] as num?)?.toDouble() ?? 0.0;
    final fpsRaw = (actionData['fps'] as num?)?.toDouble() ?? 30.0;
    final timelineRaw = actionData['timeline'];
    if (duration <= 0 || timelineRaw is! Map) return;

    // 解析每个参数的关键帧，过滤掉脏数据
    final tracks = <String, List<_Keyframe>>{};
    timelineRaw.forEach((key, value) {
      if (key is! String || value is! List) return;
      final frames = <_Keyframe>[];
      for (final item in value) {
        if (item is! Map) continue;
        final t = (item['t'] as num?)?.toDouble();
        final v = (item['v'] as num?)?.toDouble();
        if (t == null || v == null) continue;
        frames.add(_Keyframe(t, v));
      }
      if (frames.isEmpty) return;
      frames.sort((a, b) => a.t.compareTo(b.t));
      tracks[key] = frames;
    });
    if (tracks.isEmpty) return;

    // 兜底参数默认值：播完把参数还原，避免模型僵在最后一帧
    final paramsRaw = actionData['params'];
    final defaults = <String, double>{};
    if (paramsRaw is Map) {
      paramsRaw.forEach((key, value) {
        if (key is! String || value is! Map) return;
        final d = (value['default'] as num?)?.toDouble();
        if (d != null) defaults[key] = d;
      });
    }

    final fps = fpsRaw <= 0 ? 30.0 : fpsRaw.clamp(5.0, 120.0);
    final frameMicros = (1000000 / fps).round();
    final watch = Stopwatch()..start();
    var frameCount = 0;
    // ignore: avoid_print
    print('[Live2D] 开始播放时间轴: duration=${duration}s fps=$fps '
        'params=${tracks.length} keys='
        '${tracks.map((k, v) => MapEntry(k, v.length))}');

    _timelineTimer = Timer.periodic(
      Duration(microseconds: frameMicros),
      (timer) {
        if (!isReady) {
          // ignore: avoid_print
          print('[Live2D] WebView 未就绪，停止时间轴');
          timer.cancel();
          _timelineTimer = null;
          return;
        }
        final t = watch.elapsedMicroseconds / 1000000.0;
        if (t >= duration) {
          timer.cancel();
          _timelineTimer = null;
          watch.stop();
          _applyParams(defaults); // 归位，防止动作定格
          // ignore: avoid_print
          print('[Live2D] 时间轴播放结束，共 $frameCount 帧');
          return;
        }
        final values = <String, double>{};
        tracks.forEach((param, frames) {
          values[param] = _sampleAt(frames, t);
        });
        if (frameCount < 2) {
          // ignore: avoid_print
          print('[Live2D] 第 ${frameCount + 1} 帧 t=${t.toStringAsFixed(2)}s '
              'values=$values');
        }
        frameCount++;
        _applyParams(values);
      },
    );
  }

  /// 取消正在播放的时间轴（切换动作 / 新回复时调用）。
  void stopTimeline() {
    _timelineTimer?.cancel();
    _timelineTimer = null;
  }

  /// 释放资源：取消正在播放的时间轴定时器，防止 Timer 泄漏。
  ///
  /// 组件（PetWindow）dispose 时必须调用，否则动作播到一半销毁 UI
  /// 会残留一个周期性 Timer 持续空转。
  void dispose() {
    stopTimeline();
  }

  /// 在关键帧数组上做线性插值（超出范围时取首/尾帧）。
  double _sampleAt(List<_Keyframe> frames, double t) {
    if (frames.isEmpty) return 0.0;
    if (t <= frames.first.t) return frames.first.v;
    if (t >= frames.last.t) return frames.last.v;
    for (var i = 0; i < frames.length - 1; i++) {
      final a = frames[i];
      final b = frames[i + 1];
      if (t < a.t || t > b.t) continue;
      final span = b.t - a.t;
      if (span <= 0) return b.v;
      final ratio = (t - a.t) / span;
      return a.v + (b.v - a.v) * ratio;
    }
    return frames.last.v;
  }

  /// 批量写入参数：一帧只执行一次 JS，避免高频桥接把 WebView 打满。
  void _applyParams(Map<String, double> values) {
    if (values.isEmpty || !isReady) return;
    final rounded = {
      for (final e in values.entries) e.key: double.parse(e.value.toStringAsFixed(3)),
    };
    final js = """
(() => {
  if (!window.setLive2DParameter) return false;
  const vals = ${jsonEncode(rounded)};
  for (const k in vals) { window.setLive2DParameter(k, vals[k]); }
  return true;
})()
""";
    unawaited(_runChecked(js));
  }

  /// 是否已经确认过 JS 桥接可用（只打印一次，避免刷屏）。
  bool _bridgeChecked = false;

  /// 执行脚本并首次回报桥接状态，便于排查"动作没生效"。
  Future<void> _runChecked(String js) async {
    if (!isReady) return;
    try {
      final result = await webview.executeScript(js);
      if (!_bridgeChecked) {
        _bridgeChecked = true;
        // ignore: avoid_print
        print('[Live2D] setLive2DParameter 桥接返回: $result');
        // 返回 false 时跑一次网页内自检，打印模型/coreModel 状态
        final ok = result == true || result == 'true';
        if (!ok) {
          final diag = await webview.executeScript(
              'window.live2dSelfTest ? window.live2dSelfTest() : "NO_SELFTEST"');
          // ignore: avoid_print
          print('[Live2D] 自检结果: $diag');
        }
      }
    } catch (e) {
      if (!_bridgeChecked) {
        _bridgeChecked = true;
        // ignore: avoid_print
        print('[Live2D] 参数桥接执行失败: $e');
      }
    }
  }
}

/// 动作时间轴上的单个关键帧。
class _Keyframe {
  final double t;
  final double v;
  const _Keyframe(this.t, this.v);
}
