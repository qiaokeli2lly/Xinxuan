/// 弹窗通用小工具。
library;
import 'package:flutter/material.dart';

/// 自绘毛玻璃弹窗没有 Dialog/Material 祖先，Slider、InkWell、按钮
/// 会抛 "No Material widget found"。这里统一补一个透明 Material。
Widget materialWrap(Widget child) =>
    Material(type: MaterialType.transparency, child: child);
