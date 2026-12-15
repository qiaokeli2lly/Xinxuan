import 'package:flutter/material.dart';

/// 拖入文件时的高亮覆盖层。
///
/// 作为 Stack 的直接子节点使用；只在 `PetWindowState.dragging == true` 时构建，
/// 因此无需内部状态。整层 `RepaintBoundary` 隔离重绘。
class DropHighlight extends StatelessWidget {
  const DropHighlight({super.key});

  @override
  Widget build(BuildContext context) {
    return Positioned.fill(
      child: IgnorePointer(
        child: RepaintBoundary(
          child: DecoratedBox(
            decoration: BoxDecoration(
              color: const Color(0x332196F3),
              border: Border.all(
                color: const Color(0xFF2196F3),
                width: 3,
              ),
            ),
            child: const Center(
              child: Text(
                '松开鼠标，导入 txt 小说',
                style: TextStyle(
                  fontSize: 16,
                  color: Color(0xFF1565C0),
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}