/// Windows 工作区与窗口位置夹紧。
///
/// window_manager 的坐标是逻辑像素，而 Win32 的 SPI_GETWORKAREA 返回物理像素；
/// 这里统一提供“物理工作区”和“逻辑工作区”，避免 125%/150% 缩放下算到屏幕外。
library;

import 'dart:ffi' hide Size;
import 'dart:io';

import 'package:ffi/ffi.dart';
import 'package:flutter/widgets.dart';

final class _WinRect extends Struct {
  @Int32()
  external int left;

  @Int32()
  external int top;

  @Int32()
  external int right;

  @Int32()
  external int bottom;
}

Rect getWorkAreaPhysical() {
  if (!Platform.isWindows) {
    return const Rect.fromLTWH(0, 0, 1920, 1080);
  }

  final user32 = DynamicLibrary.open('user32.dll');
  final getWorkArea = user32.lookupFunction<
      Int32 Function(Int32, Int32, Pointer<_WinRect>, Int32),
      int Function(int, int, Pointer<_WinRect>, int)>('SystemParametersInfoW');
  final getMetrics = user32.lookupFunction<Int32 Function(Int32), int Function(int)>(
    'GetSystemMetrics',
  );

  final rect = calloc<_WinRect>();
  try {
    // SPI_GETWORKAREA = 0x0030，返回不含任务栏的当前主屏工作区。
    final ok = getWorkArea(0x0030, 0, rect, 0);
    if (ok != 0) {
      return Rect.fromLTRB(
        rect.ref.left.toDouble(),
        rect.ref.top.toDouble(),
        rect.ref.right.toDouble(),
        rect.ref.bottom.toDouble(),
      );
    }
    return Rect.fromLTWH(
      0,
      0,
      getMetrics(0).toDouble(), // SM_CXSCREEN
      getMetrics(1).toDouble(), // SM_CYSCREEN
    );
  } finally {
    calloc.free(rect);
  }
}

Rect getWorkAreaLogical(double devicePixelRatio) {
  final dpr = devicePixelRatio > 0 ? devicePixelRatio : 1.0;
  final physical = getWorkAreaPhysical();
  return Rect.fromLTRB(
    physical.left / dpr,
    physical.top / dpr,
    physical.right / dpr,
    physical.bottom / dpr,
  );
}

/// 保证整个窗口都落在工作区内；窗口比工作区大时优先保留左上角。
Rect clampRectToWorkArea(Rect rect, Rect workArea) {
  final width = rect.width;
  final height = rect.height;
  final maxLeft = workArea.right - width;
  final maxTop = workArea.bottom - height;

  final left = maxLeft < workArea.left
      ? workArea.left
      : rect.left.clamp(workArea.left, maxLeft).toDouble();
  final top = maxTop < workArea.top
      ? workArea.top
      : rect.top.clamp(workArea.top, maxTop).toDouble();

  return Rect.fromLTWH(left, top, width, height);
}
