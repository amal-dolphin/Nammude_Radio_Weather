# Loudness / pause / join analysis for MP3 clips (iteration 17: volume-decline bug). Usage: python audio_loudness.py file.mp3
import array
import math
import sys

import miniaudio

SR = 44100


def decode(path_or_bytes):
    data = open(path_or_bytes, "rb").read() if isinstance(path_or_bytes, str) else path_or_bytes
    return array.array("h", miniaudio.decode(data, output_format=miniaudio.SampleFormat.SIGNED16, nchannels=1, sample_rate=SR).samples)


def dbfs(vals):
    if not vals:
        return -120.0
    rms = math.sqrt(sum(x * x for x in vals) / len(vals))
    return 20 * math.log10(rms / 32768) if rms else -120.0


def windows(s, sec=10, thr=300):
    out = []
    n = SR * sec
    for i in range(0, len(s), n):
        w = s[i:i + n]
        voiced = [x for x in w if abs(x) > thr]
        out.append((i // SR, round(dbfs(w), 1), round(dbfs(voiced), 1), round(len(voiced) / max(len(w), 1), 2)))
    return out


def silences(s, min_sec=0.25, thr=200):
    """Runs of near-silence (10ms frames, peak < thr) longer than min_sec."""
    f = SR // 100
    runs, start = [], None
    for k in range(0, len(s) // f):
        quiet = max(abs(x) for x in s[k * f:(k + 1) * f]) < thr
        if quiet and start is None:
            start = k
        elif not quiet and start is not None:
            if (k - start) / 100 >= min_sec:
                runs.append((start / 100, (k - start) / 100))
            start = None
    if start is not None and (len(s) // f - start) / 100 >= min_sec:
        runs.append((start / 100, (len(s) // f - start) / 100))
    return runs


def jumps(s, thr=8000):
    """Sample-to-sample jumps larger than thr (click candidates) next to digital silence."""
    out = []
    for i in range(1, len(s)):
        if abs(s[i] - s[i - 1]) > thr and (abs(s[i - 1]) < 50 or abs(s[i]) < 50):
            out.append((round(i / SR, 3), s[i - 1], s[i]))
    return out


def report(path):
    s = decode(path)
    print(f"{path}: {len(s) / SR:.1f}s")
    for w in windows(s):
        print("  t=%3ds all=%6.1f voiced=%6.1f voiced_frac=%.2f" % w)
    sil = silences(s)
    print("  silences>=0.25s:", [(round(a, 2), round(b, 2)) for a, b in sil])
    print("  click candidates:", jumps(s)[:20])
    return s


if __name__ == "__main__":
    for p in sys.argv[1:]:
        report(p)
