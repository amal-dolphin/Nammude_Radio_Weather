# Iteration 18 helper: compare click candidates (big sample jumps) in new clip vs user's original clip; joins only.
import sys
sys.path.insert(0, "/app/backend/tests")
from audio_loudness import SR, decode, jumps  # noqa: E402
from test_iter18_agc_level import digital_gaps  # noqa: E402

for p in sys.argv[1:]:
    s = decode(p)
    j = jumps(s)
    gaps = digital_gaps(s)
    edges = [e for st, ln in gaps for e in (st, st + ln)]
    near = [x for x in j if any(abs(x[0] - e) < 0.02 for e in edges)]
    edge_peaks = []
    for st, ln in gaps:
        a, b = int(st * SR), int((st + ln) * SR)
        edge_peaks.append((st, max(abs(x) for x in s[max(0, a - 220):a]), max(abs(x) for x in s[b:b + 220])))
    peak_hi = sum(1 for x in s if abs(x) >= 32000)
    print(f"{p}: {len(s)/SR:.1f}s jumps={len(j)} per_min={len(j)/(len(s)/SR)*60:.1f} near_joins={near} >=32000 samples={peak_hi}")
    print("  5ms edge peaks at joins (t, before, after):", edge_peaks)
