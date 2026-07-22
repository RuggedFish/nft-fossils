"""ETH/USD conversion: daily close history + spot from Binance public API (no key),
and block-number -> timestamp mapping (anchors + interpolation, exact 12s post-merge)."""
import bisect
import json
import os
import sys
import time

from .http import get_json

BINANCE = "https://api.binance.com/api/v3"
HISTORY_START_MS = 1502928000000  # 2017-08-17, first ETHUSDT candle on Binance

# (block, unix_ts) anchors for pre-merge interpolation
ANCHORS = [
    (4370000, 1508131331),   # 2017-10-16
    (7280000, 1551383524),   # 2019-02-28
    (9200000, 1577836800),   # 2020-01-01
    (10000000, 1588598533),  # 2020-05-04
    (11565019, 1609459200),  # 2021-01-01
    (12965000, 1628166822),  # 2021-08-05
    (13916166, 1640995200),  # 2022-01-01
    (15537394, 1663224179),  # 2022-09-15 merge
]
MERGE_BLOCK, MERGE_TS = ANCHORS[-1]


def block_at(ts):
    """Inverse of block_ts for post-merge timestamps (exact 12s slots)."""
    if ts <= MERGE_TS:
        raise ValueError("block_at supports post-merge timestamps only")
    return MERGE_BLOCK + int((ts - MERGE_TS) // 12)


def block_ts(block):
    if block >= MERGE_BLOCK:
        return MERGE_TS + (block - MERGE_BLOCK) * 12
    for i in range(len(ANCHORS) - 1):
        b0, t0 = ANCHORS[i]
        b1, t1 = ANCHORS[i + 1]
        if b0 <= block < b1:
            return t0 + (block - b0) * (t1 - t0) / (b1 - b0)
    return ANCHORS[0][1]


def fetch_history(path):
    """Download/refresh daily ETHUSDT closes into `path` as [[ms, close], ...]."""
    hist = []
    if os.path.exists(path):
        with open(path) as f:
            hist = json.load(f)
    start = hist[-1][0] + 1 if hist else HISTORY_START_MS
    while True:
        rows = get_json(f"{BINANCE}/klines?symbol=ETHUSDT&interval=1d"
                        f"&startTime={start}&limit=1000")
        if not rows:
            break
        hist.extend([[r[0], float(r[4])] for r in rows])
        start = rows[-1][0] + 1
        if len(rows) < 1000:
            break
        time.sleep(0.3)
    with open(path, "w") as f:
        json.dump(hist, f)
    print(f"eth/usd history: {len(hist)} days", file=sys.stderr)
    return hist


class EthUsd:
    def __init__(self, history):
        self.ts = [h[0] / 1000 for h in history]
        self.px = [h[1] for h in history]

    @classmethod
    def load(cls, path):
        with open(path) as f:
            return cls(json.load(f))

    def at(self, ts):
        i = bisect.bisect_right(self.ts, ts) - 1
        return self.px[max(0, i)]


def spot_price():
    d = get_json(f"{BINANCE}/ticker/price?symbol=ETHUSDT")
    return float(d["price"])
