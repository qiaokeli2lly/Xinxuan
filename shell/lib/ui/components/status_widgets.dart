/// 状态面板相关的小组件：标题、亲密度环、PAD 条、迷你仪表、OCEAN 条。
library;

import 'package:flutter/material.dart';

class SectionTitle extends StatelessWidget {
  final String text;
  const SectionTitle(this.text, {super.key});

  @override
  Widget build(BuildContext context) {
    return Text(text,
        style: const TextStyle(
            fontSize: 13, fontWeight: FontWeight.w700, color: Colors.black54));
  }
}

class AffinityRing extends StatelessWidget {
  final double affinity;
  const AffinityRing({required this.affinity, super.key});

  @override
  Widget build(BuildContext context) {
    final pct = (affinity * 100).toStringAsFixed(0);
    return Row(
      children: [
        SizedBox(
          width: 56,
          height: 56,
          child: Stack(
            alignment: Alignment.center,
            children: [
              SizedBox(
                width: 56,
                height: 56,
                child: CircularProgressIndicator(
                  value: affinity.clamp(0.0, 1.0),
                  strokeWidth: 6,
                  backgroundColor: Colors.white30,
                  valueColor: AlwaysStoppedAnimation<Color>(
                      Colors.pink.shade400),
                ),
              ),
              Text('$pct%',
                  style: const TextStyle(
                      fontSize: 12, fontWeight: FontWeight.bold)),
            ],
          ),
        ),
        const SizedBox(width: 10),
        const Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('❤️ 亲密度',
                  style: TextStyle(fontWeight: FontWeight.w600)),
              Text('她对你的好感度',
                  style: TextStyle(fontSize: 11, color: Colors.black45)),
            ],
          ),
        ),
      ],
    );
  }
}

class PadBar extends StatelessWidget {
  final String label;
  final double value; // -1 ~ +1
  final Color posColor;
  const PadBar(
      {required this.label,
      required this.value,
      required this.posColor,
      super.key});

  @override
  Widget build(BuildContext context) {
    final width = 80.0; // 半宽
    final clamped = value.clamp(-1.0, 1.0);
    final fraction = clamped.abs();
    final barColor = clamped >= 0 ? posColor : Colors.blueGrey;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        children: [
          SizedBox(
              width: 52,
              child: Text(label, style: const TextStyle(fontSize: 11))),
          Expanded(
            child: Row(
              children: [
                Container(
                    width: width,
                    height: 8,
                    color: Colors.white30,
                    alignment: Alignment.centerRight,
                    child: Container(
                      width: clamped < 0 ? fraction * width : 0,
                      height: 8,
                      color: Colors.blueGrey,
                    )),
                Container(width: 1, height: 12, color: Colors.black26),
                Container(
                    width: width,
                    height: 8,
                    color: Colors.white30,
                    alignment: Alignment.centerLeft,
                    child: Container(
                      width: clamped >= 0 ? fraction * width : 0,
                      height: 8,
                      color: barColor,
                    )),
              ],
            ),
          ),
          const SizedBox(width: 6),
          SizedBox(
              width: 36,
              child: Text(clamped.toStringAsFixed(2),
                  textAlign: TextAlign.right,
                  style: const TextStyle(fontSize: 11))),
        ],
      ),
    );
  }
}

class MiniGauge extends StatelessWidget {
  final String label;
  final double value; // 0~1
  final Color color;
  final String text;
  const MiniGauge(
      {required this.label,
      required this.value,
      required this.color,
      required this.text,
      super.key});

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(children: [
          Text(label, style: const TextStyle(fontSize: 11)),
          const Spacer(),
          Text(text,
              style:
                  const TextStyle(fontSize: 11, fontWeight: FontWeight.w600)),
        ]),
        const SizedBox(height: 3),
        ClipRRect(
          borderRadius: BorderRadius.circular(4),
          child: LinearProgressIndicator(
            value: value.clamp(0.0, 1.0),
            minHeight: 8,
            backgroundColor: Colors.white30,
            valueColor: AlwaysStoppedAnimation<Color>(color),
          ),
        ),
      ],
    );
  }
}

class OceanBar extends StatelessWidget {
  final String label;
  final double value; // 0~1
  const OceanBar({required this.label, required this.value, super.key});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 1.5),
      child: Row(
        children: [
          SizedBox(
              width: 56,
              child: Text(label, style: const TextStyle(fontSize: 11))),
          Expanded(
            child: ClipRRect(
              borderRadius: BorderRadius.circular(3),
              child: LinearProgressIndicator(
                value: value.clamp(0.0, 1.0),
                minHeight: 8,
                backgroundColor: Colors.white30,
                valueColor: AlwaysStoppedAnimation<Color>(
                    Colors.indigo.shade300),
              ),
            ),
          ),
          const SizedBox(width: 6),
          SizedBox(
              width: 30,
              child: Text(value.toStringAsFixed(2),
                  textAlign: TextAlign.right,
                  style: const TextStyle(fontSize: 11))),
        ],
      ),
    );
  }
}
