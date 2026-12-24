"""دریافت کندل ۱۵ دقیقه‌ای بیت‌کوین از چند صرافی با API عمومی و رایگان (بدون کلید).
اگر یکی بلاک بود (مثلاً خطای ۴۰۳ یا ۴۵۱)، خودکار سراغ بعدی می‌رود."""
import time
from datetime import datetime, timezone

from .models import Candle
from .net import get_json

TF = 900  # ثانیه


# ---------- تبدیل پاسخ هر صرافی به لیست Candle ----------
def parse_kraken(payload):
    if payload.get("error"):
        raise RuntimeError("kraken: " + str(payload["error"])[:80])
    res = payload["result"]
    key = [k for k in res if k != "last"][0]
    return [Candle(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[6])) for r in res[key]]


def parse_bitstamp(payload):
    return [
        Candle(int(r["timestamp"]), float(r["open"]), float(r["high"]), float(r["low"]), float(r["close"]), float(r["volume"]))
        for r in payload["data"]["ohlc"]
    ]


def parse_okx(payload):
    return [
        Candle(int(r[0]) // 1000, float(r[1]), float(r[2]), float(r[3]), float(r[4]), float(r[5]))
        for r in payload["data"]
    ]


def parse_coinbase(rows):
    # فرمت: [time, low, high, open, close, volume]
    return [Candle(int(r[0]), float(r[3]), float(r[2]), float(r[1]), float(r[4]), float(r[5])) for r in rows]


# ---------- دریافت آخرین کندل‌ها ----------
def _kraken():
    return parse_kraken(get_json("https://api.kraken.com/0/public/OHLC", {"pair": "XBTUSD", "interval": 15}))


def _bitstamp():
    return parse_bitstamp(get_json("https://www.bitstamp.net/api/v2/ohlc/btcusd/", {"step": TF, "limit": 1000}))


def _okx():
    return parse_okx(get_json("https://www.okx.com/api/v5/market/candles", {"instId": "BTC-USDT", "bar": "15m", "limit": 300}))


def _coinbase():
    return parse_coinbase(get_json("https://api.exchange.coinbase.com/products/BTC-USD/candles", {"granularity": TF}))


SOURCES = [("kraken", _kraken), ("bitstamp", _bitstamp), ("okx", _okx), ("coinbase", _coinbase)]


def _clean(candles, now):
    """حذف تکراری‌ها، مرتب‌سازی و حذف کندلی که هنوز بسته نشده."""
    d = {c.ts: c for c in candles}
    return [d[k] for k in sorted(d) if k + TF <= now]


def fetch_candles(min_needed=260, now=None, sources=None):
    now = now or int(time.time())
    errors = []
    for name, fn in (sources or SOURCES):
        try:
            cs = _clean(fn(), now)
            if len(cs) >= min_needed:
                return cs, name
            errors.append(f"{name}: only {len(cs)} candles")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")
    raise RuntimeError("همه منابع داده شکست خوردند: " + " | ".join(errors))


# ---------- دریافت تاریخچه برای بک‌تست ----------
def _hist_bitstamp(start, end):
    out, cur = [], start
    while cur < end:
        rows = parse_bitstamp(get_json("https://www.bitstamp.net/api/v2/ohlc/btcusd/", {"step": TF, "limit": 1000, "start": cur}))
        if not rows:
            break
        out += rows
        nxt = max(r.ts for r in rows) + TF
        if nxt <= cur or len(rows) < 1000:
            break
        cur = nxt
        time.sleep(0.3)
    return out


def _iso(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hist_coinbase(start, end):
    out, step = [], 300 * TF
    for s in range(start, end, step):
        e = min(s + step, end)
        out += parse_coinbase(get_json(
            "https://api.exchange.coinbase.com/products/BTC-USD/candles",
            {"granularity": TF, "start": _iso(s), "end": _iso(e)}))
        time.sleep(0.3)
    return out


def fetch_history(days, now=None):
    now = now or int(time.time())
    start = now - days * 86400
    errors = []
    for name, fn in (("bitstamp", _hist_bitstamp), ("coinbase", _hist_coinbase)):
        try:
            cs = _clean(fn(start, now), now)
            if len(cs) > 300:
                return cs, name
            errors.append(f"{name}: only {len(cs)} candles")
        except Exception as e:  # noqa: BLE001
            errors.append(f"{name}: {e}")
    raise RuntimeError("دریافت تاریخچه ناموفق بود: " + " | ".join(errors))
