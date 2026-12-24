"""قوانین سیگنال: «پولبک در جهت روند، سپس بازگشت».

لانگ: قیمت بالای EMA200، EMA20 بالای EMA50، اخیراً RSI زیر ۴۲ رفته و حالا از ۴۵ رد شده،
      کندل صعودی است و بالای EMA20 بسته شده.
شورت: دقیقاً برعکس (RSI بالای ۵۸ رفته و از ۵۵ به پایین رد شده).
سیگنال فقط روی «کندل بسته‌شده» صادر می‌شود، نه وسط کندل.
"""
from typing import NamedTuple, Optional


class Signal(NamedTuple):
    side: str      # "long" | "short"
    price: float   # قیمت بسته شدن کندل سیگنال
    stop: float
    reason: str


def signal_at(ind, candles, i, cfg) -> Optional[Signal]:
    if i < 1 or i < cfg.rsi_lookback:
        return None
    c = candles[i]
    vals = (ind.ema_f[i], ind.ema_s[i], ind.ema_t[i], ind.rsi[i], ind.rsi[i - 1], ind.atr[i])
    if any(v is None for v in vals):
        return None
    f, s, t, r, rp, a = vals
    window = ind.rsi[i - cfg.rsi_lookback + 1:i + 1]
    if any(v is None for v in window):
        return None

    atr_pct = a / c.c * 100
    if not (cfg.min_atr_pct <= atr_pct <= cfg.max_atr_pct):
        return None
    stop_dist = cfg.atr_stop_mult * a
    if stop_dist / c.c * 100 > cfg.max_stop_pct:
        return None

    if (cfg.allow_long and c.c > t and f > s and c.c > f and c.c > c.o
            and min(window) < cfg.long_pullback_rsi and rp <= cfg.long_trigger_rsi < r):
        return Signal("long", c.c, c.c - stop_dist, "روند صعودی + پولبک و بازگشت RSI")

    if (cfg.allow_short and c.c < t and f < s and c.c < f and c.c < c.o
            and max(window) > cfg.short_pullback_rsi and rp >= cfg.short_trigger_rsi > r):
        return Signal("short", c.c, c.c + stop_dist, "روند نزولی + پولبک و بازگشت RSI")
    return None
