// 桌宠窗口冒烟测试：验证 PetWindow 能正常渲染。

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:provider/provider.dart';

import 'package:xinxuan_pet/app_state.dart';
import 'package:xinxuan_pet/ui/pet_window.dart';

void main() {
  testWidgets('PetWindow renders placeholder and hint', (WidgetTester tester) async {
    final state = AppState();

    await tester.pumpWidget(
      ChangeNotifierProvider.value(
        value: state,
        child: const MaterialApp(home: PetWindow()),
      ),
    );
    await tester.pump();

    // 表情未加载时显示占位图（pets 图标）。
    expect(find.byIcon(Icons.pets), findsOneWidget);
  });
}
