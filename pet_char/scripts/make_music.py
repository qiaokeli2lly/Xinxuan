"""生成三首原创的短循环 BGM（纯 stdlib 合成，无版权问题）。

用法：python scripts/make_music.py
输出：music/neon_bubbles.wav / pixel_heartbeat.wav / night_breeze_radio.wav

风格走“流行感”：city pop 和弦、chiptune 主旋律、lo-fi 慢拍。
不是任何现成歌曲的翻录，只是自己合成的片段，随便用。
"""

from __future__ import annotations

import math
import os
import random
import struct
import wave

SR = 32000
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "music")

random.seed(7)


def note_freq(semitone: float) -> float:
    """以 A4=440 为基准，semitone 相对 MIDI 69。"""
    return 440.0 * (2 ** ((semitone - 69) / 12))


def adsr(n: int, attack: float, decay: float, sustain: float, release: float) -> list[float]:
    a = max(1, int(attack * SR))
    d = max(1, int(decay * SR))
    r = max(1, int(release * SR))
    s = max(1, n - a - d - r)
    env = []
    for i in range(a):
        env.append(i / a)
    for i in range(d):
        env.append(1 - (1 - sustain) * (i / d))
    env.extend([sustain] * s)
    for i in range(r):
        env.append(sustain * (1 - i / r))
    if len(env) < n:
        env.extend([0.0] * (n - len(env)))
    return env[:n]


def add(buf: list[float], start: int, samples: list[float], gain: float = 1.0) -> None:
    for i, v in enumerate(samples):
        idx = start + i
        if 0 <= idx < len(buf):
            buf[idx] += v * gain


def sine(freq: float, dur: float) -> list[float]:
    n = int(dur * SR)
    return [math.sin(2 * math.pi * freq * i / SR) for i in range(n)]


def triangle(freq: float, dur: float) -> list[float]:
    n = int(dur * SR)
    out = []
    for i in range(n):
        phase = (freq * i / SR) % 1.0
        out.append(4 * abs(phase - 0.5) - 1)
    return out


def square(freq: float, dur: float, duty: float = 0.5) -> list[float]:
    n = int(dur * SR)
    return [1.0 if ((freq * i / SR) % 1.0) < duty else -1.0 for i in range(n)]


def saw(freq: float, dur: float) -> list[float]:
    n = int(dur * SR)
    return [2 * ((freq * i / SR) % 1.0) - 1 for i in range(n)]


def noise(dur: float, decay: float = 40.0) -> list[float]:
    n = int(dur * SR)
    return [random.uniform(-1, 1) * math.exp(-decay * i / SR) for i in range(n)]


def kick(dur: float = 0.32, f0: float = 130, f1: float = 45) -> list[float]:
    n = int(dur * SR)
    out = []
    phase = 0.0
    for i in range(n):
        t = i / SR
        f = f1 + (f0 - f1) * math.exp(-t * 18)
        phase += 2 * math.pi * f / SR
        out.append(math.sin(phase) * math.exp(-t * 8.5))
    return out


def snare(dur: float = 0.18) -> list[float]:
    n = int(dur * SR)
    out = []
    for i in range(n):
        t = i / SR
        out.append((0.65 * random.uniform(-1, 1) + 0.35 * math.sin(2 * math.pi * 190 * t))
                   * math.exp(-t * 26))
    return out


def hat(dur: float = 0.06) -> list[float]:
    n = int(dur * SR)
    out = []
    prev = 0.0
    for i in range(n):
        t = i / SR
        cur = random.uniform(-1, 1)
        out.append((cur - prev) * 0.5 * math.exp(-t * 90))
        prev = cur
    return out


def bell(freq: float, dur: float) -> list[float]:
    n = int(dur * SR)
    out = []
    for i in range(n):
        t = i / SR
        v = (math.sin(2 * math.pi * freq * t) * 0.7
             + math.sin(2 * math.pi * freq * 2.01 * t) * 0.22
             + math.sin(2 * math.pi * freq * 3.98 * t) * 0.1)
        out.append(v * math.exp(-t * 3.2))
    return out


def pad(freqs: list[float], dur: float) -> list[float]:
    n = int(dur * SR)
    out = [0.0] * n
    for f in freqs:
        for detune, amp in ((-0.4, 0.5), (0.4, 0.5)):
            ff = f * (2 ** (detune / 12))
            for i in range(n):
                t = i / SR
                out[i] += math.sin(2 * math.pi * ff * t) * amp * 0.18
    env = adsr(n, 0.35, 0.3, 0.75, 0.5)
    return [v * e for v, e in zip(out, env)]


def echo(buf: list[float], delay: float, feedback: float, mix: float) -> list[float]:
    d = int(delay * SR)
    out = list(buf)
    for i in range(d, len(out)):
        out[i] += out[i - d] * feedback * mix
    return out


def soft_clip(buf: list[float], drive: float = 1.1) -> list[float]:
    return [math.tanh(v * drive) for v in buf]


def write_wav(path: str, buf: list[float], gain: float = 0.9) -> None:
    peak = max(1e-6, max(abs(v) for v in buf))
    scale = gain / peak
    frames = bytearray()
    for v in buf:
        s = int(max(-1.0, min(1.0, v * scale)) * 32767)
        frames += struct.pack("<h", s)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(bytes(frames))
    print(f"[music] {os.path.basename(path)}  {len(buf) / SR:.1f}s  {os.path.getsize(path) / 1024:.0f}KB")


NOTE = {
    "C": 0, "C#": 1, "D": 2, "D#": 3, "E": 4, "F": 5,
    "F#": 6, "G": 7, "G#": 8, "A": 9, "A#": 10, "B": 11,
}


def midi(name: str, octave: int) -> int:
    return 12 * (octave + 1) + NOTE[name]


# ---------------- 1. 霓虹泡泡：city pop 96 BPM ----------------
def track_neon_bubbles() -> list[float]:
    bpm = 96
    beat = 60 / bpm
    bar = beat * 4
    bars = 8
    total = bar * bars
    buf = [0.0] * int(total * SR)

    # Fmaj7 - G7 - Em7 - Am7
    chords = [
        [midi("F", 3), midi("A", 3), midi("C", 4), midi("E", 4)],
        [midi("G", 3), midi("B", 3), midi("D", 4), midi("F", 4)],
        [midi("E", 3), midi("G", 3), midi("B", 3), midi("D", 4)],
        [midi("A", 2), midi("C", 4), midi("E", 4), midi("G", 4)],
    ]
    roots = [midi("F", 2), midi("G", 2), midi("E", 2), midi("A", 1)]
    arps = [
        [midi("C", 5), midi("E", 5), midi("A", 4), midi("E", 5)],
        [midi("B", 4), midi("D", 5), midi("G", 4), midi("D", 5)],
        [midi("B", 4), midi("E", 5), midi("G", 4), midi("E", 5)],
        [midi("A", 4), midi("C", 5), midi("E", 4), midi("C", 5)],
    ]

    for b in range(bars):
        chord = chords[b % 4]
        root = roots[b % 4]
        arp = arps[b % 4]
        t0 = b * bar

        freqs = [note_freq(n) for n in chord]
        add(buf, int(t0 * SR), pad(freqs, bar), 1.0)

        # bass：每拍一下，第 3 拍加八度跳
        for k in range(4):
            f = note_freq(root + (12 if k == 2 else 0))
            tone = sine(f, beat * 0.9)
            env = adsr(len(tone), 0.01, 0.12, 0.55, 0.1)
            add(buf, int((t0 + k * beat) * SR),
                [v * e for v, e in zip(tone, env)], 0.55)

        # 鼓
        add(buf, int(t0 * SR), kick(), 0.85)
        add(buf, int((t0 + 2 * beat) * SR), kick(), 0.75)
        for k in (1, 3):
            add(buf, int((t0 + k * beat) * SR), snare(), 0.55)
        for k in range(8):
            add(buf, int((t0 + k * beat / 2) * SR), hat(), 0.22)

        # 钟琴琶音
        for k in range(4):
            f = note_freq(arp[k] + 12)
            add(buf, int((t0 + k * beat + beat * 0.5) * SR), bell(f, beat * 0.9), 0.3)

    buf = echo(buf, beat * 0.75, 0.35, 0.8)
    return soft_clip(buf, 1.15)


# ---------------- 2. 像素心跳：chiptune 132 BPM ----------------
def track_pixel_heartbeat() -> list[float]:
    bpm = 132
    beat = 60 / bpm
    bar = beat * 4
    bars = 16
    total = bar * bars
    buf = [0.0] * int(total * SR)

    progression = [
        [midi("C", 4), midi("E", 4), midi("G", 4)],
        [midi("A", 3), midi("C", 4), midi("E", 4)],
        [midi("F", 3), midi("A", 3), midi("C", 4)],
        [midi("G", 3), midi("B", 3), midi("D", 4)],
    ]
    roots = [midi("C", 2), midi("A", 1), midi("F", 2), midi("G", 2)]
    melody = [
        [midi("E", 5), midi("G", 5), midi("E", 5), midi("C", 5)],
        [midi("A", 4), midi("C", 5), midi("E", 5), midi("C", 5)],
        [midi("F", 4), midi("A", 4), midi("C", 5), midi("A", 4)],
        [midi("G", 4), midi("B", 4), midi("D", 5), midi("B", 4)],
    ]

    for b in range(bars):
        t0 = b * bar
        root = roots[b % 4]
        chord = progression[b % 4]
        mel = melody[b % 4]

        # 和弦铺底（很轻）
        add(buf, int(t0 * SR),
            pad([note_freq(n) for n in chord], bar), 0.35)

        # 八分音符贝斯
        for k in range(8):
            f = note_freq(root + (12 if k % 4 == 3 else 0))
            tone = square(f, beat * 0.42, 0.25)
            env = adsr(len(tone), 0.005, 0.08, 0.5, 0.06)
            add(buf, int((t0 + k * beat / 2) * SR),
                [v * e for v, e in zip(tone, env)], 0.32)

        # 主旋律：每拍一个音
        for k in range(4):
            f = note_freq(mel[k])
            tone = triangle(f, beat * 0.8)
            env = adsr(len(tone), 0.01, 0.1, 0.6, 0.12)
            add(buf, int((t0 + k * beat) * SR),
                [v * e for v, e in zip(tone, env)], 0.42)

        # 鼓
        add(buf, int(t0 * SR), kick(0.26, 150, 50), 0.8)
        add(buf, int((t0 + 2 * beat) * SR), kick(0.26, 150, 50), 0.7)
        for k in (1, 3):
            add(buf, int((t0 + k * beat) * SR), snare(0.14), 0.42)
        for k in range(8):
            add(buf, int((t0 + k * beat / 2) * SR), hat(0.045), 0.18)

    buf = echo(buf, beat * 0.5, 0.28, 0.7)
    return soft_clip(buf, 1.2)


# ---------------- 3. 晚风电台：lo-fi 76 BPM ----------------
def track_night_breeze() -> list[float]:
    bpm = 76
    beat = 60 / bpm
    bar = beat * 4
    bars = 8
    total = bar * bars
    buf = [0.0] * int(total * SR)

    chords = [
        [midi("D", 3), midi("F", 3), midi("A", 3), midi("C", 4)],
        [midi("G", 3), midi("B", 3), midi("D", 4), midi("F", 4)],
        [midi("C", 3), midi("E", 3), midi("G", 3), midi("B", 3)],
        [midi("A", 2), midi("C", 4), midi("E", 4), midi("G", 4)],
    ]
    roots = [midi("D", 2), midi("G", 2), midi("C", 2), midi("A", 1)]

    for b in range(bars):
        t0 = b * bar
        chord = chords[b % 4]
        root = roots[b % 4]

        add(buf, int(t0 * SR),
            pad([note_freq(n) for n in chord], bar), 0.75)

        # 懒散贝斯：1、3 拍
        for k in (0, 2):
            tone = sine(note_freq(root), beat * 1.6)
            env = adsr(len(tone), 0.04, 0.25, 0.6, 0.3)
            add(buf, int((t0 + k * beat) * SR),
                [v * e for v, e in zip(tone, env)], 0.5)

        # 轻鼓：kick 1、3；snare 2、4 压低；hat 四分
        add(buf, int(t0 * SR), kick(0.3, 110, 42), 0.55)
        add(buf, int((t0 + 2 * beat) * SR), kick(0.3, 110, 42), 0.45)
        for k in (1, 3):
            add(buf, int((t0 + k * beat) * SR), snare(0.16), 0.3)
        for k in range(4):
            add(buf, int((t0 + k * beat) * SR), hat(0.05), 0.1)

    # 黑胶底噪
    n = len(buf)
    hiss = 0.006
    for i in range(n):
        buf[i] += random.uniform(-hiss, hiss)

    buf = echo(buf, beat * 0.66, 0.3, 0.6)
    return soft_clip(buf, 1.05)


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    write_wav(os.path.join(OUT_DIR, "neon_bubbles.wav"), track_neon_bubbles(), 0.82)
    write_wav(os.path.join(OUT_DIR, "pixel_heartbeat.wav"), track_pixel_heartbeat(), 0.82)
    write_wav(os.path.join(OUT_DIR, "night_breeze_radio.wav"), track_night_breeze(), 0.8)


if __name__ == "__main__":
    main()
