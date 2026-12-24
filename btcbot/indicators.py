"""اندیکاتورها بدون هیچ کتابخانه‌ای (فقط پایتون ساده)."""
from dataclasses import dataclass


def ema(values, n):
    out = [None] * len(values)
    if len(values) < n:
        return out
    k = 2 / (n + 1)
    prev = sum(values[:n]) / n
    out[n - 1] = prev
    for i in range(n, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def rsi(closes, n=14):
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = [0.0] * len(closes)
    losses = [0.0] * len(closes)
    for i in range(1, len(closes)):
        ch = closes[i] - closes[i - 1]
        gains[i] = max(ch, 0.0)
        losses[i] = max(-ch, 0.0)
    ag = sum(gains[1:n + 1]) / n
    al = sum(losses[1:n + 1]) / n
    out[n] = _rsi_val(ag, al)
    for i in range(n + 1, len(closes)):
        ag = (ag * (n - 1) + gains[i]) / n
        al = (al * (n - 1) + losses[i]) / n
        out[i] = _rsi_val(ag, al)
    return out


def _rsi_val(ag, al):
    if al == 0:
        return 100.0 if ag > 0 else 50.0
    return 100.0 - 100.0 / (1.0 + ag / al)


def atr(highs, lows, closes, n=14):
    size = len(closes)
    out = [None] * size
    if size < n:
        return out
    tr = [highs[0] - lows[0]]
    for i in range(1, size):
        tr.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    prev = sum(tr[:n]) / n
    out[n - 1] = prev
    for i in range(n, size):
        prev = (prev * (n - 1) + tr[i]) / n
        out[i] = prev
    return out


@dataclass
class Indicators:
    ema_f: list
    ema_s: list
    ema_t: list
    rsi: list
    atr: list


def compute(candles, cfg):
    closes = [c.c for c in candles]
    highs = [c.h for c in candles]
    lows = [c.l for c in candles]
    return Indicators(
        ema_f=ema(closes, cfg.ema_fast),
        ema_s=ema(closes, cfg.ema_slow),
        ema_t=ema(closes, cfg.ema_trend),
        rsi=rsi(closes, cfg.rsi_len),
        atr=atr(highs, lows, closes, cfg.atr_len),
    )
