"""بک‌تست با همان موتور اجرای زنده.

نمونه‌ها:
  python -m btcbot.backtest --days 60            # دریافت تاریخچه از اینترنت
  python -m btcbot.backtest --csv btc_15m.csv    # فایل CSV خودت (ستون‌ها: time/open/high/low/close/volume)
"""
import argparse
import csv
from datetime import datetime, timezone

from . import data, engine
from .config import load_config
from .indicators import compute
from .models import Candle


def load_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        raise ValueError("فایل CSV خالی است")
    low = {k.lower().strip(): k for k in rows[0]}

    def col(*names):
        for n in names:
            if n in low:
                return low[n]
        raise ValueError(f"ستون {names[0]} در CSV پیدا نشد؛ ستون‌ها: {list(rows[0])}")

    kt = col("time", "timestamp", "date", "datetime", "open_time")
    ko, kh, kl, kc = col("open"), col("high"), col("low"), col("close")
    kv = low.get("volume") or low.get("vol")
    out = []
    for r in rows:
        out.append(Candle(_to_ts(r[kt]), float(r[ko]), float(r[kh]), float(r[kl]), float(r[kc]),
                          float(r[kv]) if kv and r[kv] else 0.0))
    d = {c.ts: c for c in out}
    return [d[k] for k in sorted(d)]


def _to_ts(s):
    s = str(s).strip()
    try:
        v = float(s)
        return int(v / 1000) if v > 1e11 else int(v)
    except ValueError:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())


def run_backtest(candles, cfg):
    ind = compute(candles, cfg)
    state = engine.new_state(cfg)
    trades, curve, skipped = [], [], 0
    start = cfg.ema_trend + cfg.rsi_lookback + 5
    for i in range(start, len(candles)):
        for ev in engine.step(state, candles, ind, i, cfg, None):
            if "trade" in ev:
                trades.append(ev["trade"])
            if ev["type"] == "signal_skipped":
                skipped += 1
        curve.append(state["equity"])
    ev = engine.force_close(state, candles[-1], cfg)
    if ev and "trade" in ev:
        trades.append(ev["trade"])
        curve.append(state["equity"])
    return summarize(trades, curve, cfg, skipped, len(candles) - start)


def summarize(trades, curve, cfg, skipped=0, n_candles=0):
    wins = [t for t in trades if t["pnl"] > 0]
    losses = [t for t in trades if t["pnl"] < 0]
    gw = sum(t["pnl"] for t in wins)
    gl = -sum(t["pnl"] for t in losses)
    peak, mdd = cfg.start_equity, 0.0
    for e in curve:
        peak = max(peak, e)
        mdd = max(mdd, (peak - e) / peak * 100)
    end = curve[-1] if curve else cfg.start_equity
    n = len(trades)
    by_side = {s: [t for t in trades if t["side"] == s] for s in ("long", "short")}
    return {
        "trades": n, "wins": len(wins), "win_rate": len(wins) / n * 100 if n else 0.0,
        "profit_factor": (gw / gl) if gl > 0 else (float("inf") if gw > 0 else 0.0),
        "net_pnl": end - cfg.start_equity, "return_pct": (end / cfg.start_equity - 1) * 100,
        "max_drawdown_pct": mdd, "avg_r": sum(t["r"] for t in trades) / n if n else 0.0,
        "avg_held": sum(t["held"] for t in trades) / n if n else 0.0,
        "long_trades": len(by_side["long"]), "short_trades": len(by_side["short"]),
        "long_pnl": sum(t["pnl"] for t in by_side["long"]), "short_pnl": sum(t["pnl"] for t in by_side["short"]),
        "skipped_signals": skipped, "candles": n_candles, "trade_list": trades,
    }


def print_report(s, cfg):
    days = s["candles"] * cfg.timeframe_minutes / 1440
    print(f"\n=== گزارش بک‌تست ({days:.0f} روز) ===")
    print(f"تعداد معاملات: {s['trades']} (لانگ {s['long_trades']} | شورت {s['short_trades']})")
    print(f"درصد برد: {s['win_rate']:.0f}%   میانگین R هر معامله: {s['avg_r']:+.2f}")
    pf = "∞" if s["profit_factor"] == float("inf") else f"{s['profit_factor']:.2f}"
    print(f"ضریب سود (Profit Factor): {pf}")
    print(f"سود/زیان خالص: {s['net_pnl']:+.2f}$ ({s['return_pct']:+.1f}%)  | بیشترین افت: {s['max_drawdown_pct']:.1f}%")
    print(f"سود لانگ: {s['long_pnl']:+.2f}$ | سود شورت: {s['short_pnl']:+.2f}$")
    print(f"میانگین مدت نگهداری: {s['avg_held']:.0f} کندل | سیگنال ردشده توسط قوانین ریسک: {s['skipped_signals']}")
    if s["trades"] < 30:
        print("⚠️ کمتر از ۳۰ معامله: نتیجه از نظر آماری قابل اتکا نیست؛ دوره طولانی‌تر تست کن.")
    print("یادآوری: بک‌تست گذشته است و سود آینده را تضمین نمی‌کند.")


def save_trades(path, trades):
    keys = ["open_ts", "close_ts", "side", "entry", "qty", "pnl", "r", "exit_kind", "held"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for t in trades:
            w.writerow({k: t[k] for k in keys})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--csv", help="مسیر فایل CSV کندل‌های ۱۵ دقیقه‌ای")
    a = ap.parse_args()
    cfg = load_config()
    if a.csv:
        candles, src = load_csv(a.csv), "csv"
    else:
        candles, src = data.fetch_history(a.days)
    print(f"منبع داده: {src} | تعداد کندل: {len(candles)}")
    s = run_backtest(candles, cfg)
    print_report(s, cfg)
    save_trades("backtest_trades.csv", s["trade_list"])
    print("جزئیات معاملات در backtest_trades.csv ذخیره شد.")


if __name__ == "__main__":
    main()
