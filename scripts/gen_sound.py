#!/usr/bin/env python3
"""Generate the bundled alarm sound (src/hencall/data/alarm.wav).

A soft bell: four rising notes, each a sine with two quiet overtones and a
smooth decay, then a short rest. Made from scratch so it carries no licence.
Run:  python3 scripts/gen_sound.py
"""

import math
import struct
import wave
from pathlib import Path

RATE = 22050
OUT = Path(__file__).resolve().parent.parent / "src" / "hencall" / "data" / "alarm.wav"

# (start second, frequency Hz): E5 G5 B5 E6, a gentle major arpeggio
NOTES = [(0.00, 659.25), (0.28, 783.99), (0.56, 987.77), (0.84, 1318.51)]
LENGTH = 2.6  # seconds, including the rest before the loop repeats


def bell(t: float, freq: float) -> float:
    if t < 0:
        return 0.0
    attack = min(1.0, t / 0.01)
    decay = math.exp(-t * 3.2)
    tone = (math.sin(2 * math.pi * freq * t)
            + 0.35 * math.sin(2 * math.pi * freq * 2.0 * t) * math.exp(-t * 2.0)
            + 0.15 * math.sin(2 * math.pi * freq * 3.01 * t) * math.exp(-t * 4.0))
    return attack * decay * tone


def main() -> None:
    frames = []
    for i in range(int(RATE * LENGTH)):
        t = i / RATE
        v = sum(bell(t - start, freq) for start, freq in NOTES) * 0.32
        frames.append(max(-1.0, min(1.0, v)))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(OUT), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<h", int(f * 32767)) for f in frames))
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KiB)")


if __name__ == "__main__":
    main()
