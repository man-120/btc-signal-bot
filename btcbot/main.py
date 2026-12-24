"""اجرای زنده (هر ۱۵ دقیقه توسط GitHub Actions): کندل‌های جدید را پردازش می‌کند، وضعیت را ذخیره می‌کند و در تلگرام اطلاع می‌دهد.
اگر اجرا تأخیر داشت (GitHub گاهی ده‌ها دقیقه دیر اجرا می‌کند)، همه کندل‌های جاافتاده به ترتیب جبران می‌شوند."""
import csv
import os
import time

from . import ai_review, data, engine, notify
from .config import load_config
from .indicators import compute

STATE_PATH = os.environ.get("BTCBOT_STATE", "state.json")
TRADES_PATH = os.environ.get("BTCBOT_TRADES", "data/trades.csv")
FIELDS = ["open_ts", "close_ts", "side", "entry", "qty", "pnl", "r", "exit_kind", "held"]


def _append_trades(path, trades):
    if not trades:
        return
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    new_file = not os.path.exists(path) or os.path.getsize(path) == 0
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        for t in trades:
            w.writerow({k: (round(t[k], 6) if isinstance(t[k], float) else t[k]) for k in FIELDS})


def _snapshot(ind, candles, i):
    c = candles[i]
    return {"price": c.c, "ema20": ind.ema_f[i], "ema50": ind.ema_s[i], "ema200": ind.ema_t[i],
            "rsi": ind.rsi[i], "atr_pct": ind.atr[i] / c.c * 100,
            "closes": [x.c for x in candles[max(0, i - 11):i + 1]]}


def run(now=None, fetch=None, send=None, review=None, state_path=None, trades_path=None):
    cfg = load_config()
    now = now or int(time.time())
    fetch = fetch or data.fetch_candles
    send = send or notify.send
    review = review or ai_review.review
    state_path = state_path or STATE_PATH
    trades_path = trades_path or TRADES_PATH

    state = engine.load_state(state_path, cfg)
    today = engine.day_of(now)

    try:
        min_needed = cfg.ema_trend + cfg.rsi_lookback + 50
        candles, source = fetch(min_needed=min_needed, now=now)
    except Exception as e:  # noqa: BLE001
        print("ERROR:", e)
        if state.get("last_error_day") != today:  # روزی یک بار خبر بده، نه هر ۱۵ دقیقه
            state["last_error_day"] = today
            engine.save_state(state_path, state)
            send(f"⚠️ ربات نتوانست داده بگیرد:\n{str(e)[:600]}")
        return state

    # --- اولین اجرا ---
    if state["last_ts"] is None:
        state["last_ts"] = candles[-1].ts
        state["last_summary_day"] = today
        state["last_error_day"] = None
        engine.save_state(state_path, state)
        send(notify.start_text(source, cfg))
        return state

    new_idx = [i for i, c in enumerate(candles) if c.ts > state["last_ts"]]
    messages, closed_trades = [], []
    if new_idx:
        if candles[0].ts > state["last_ts"] + data.TF:
            messages.append("⚠️ فاصله در داده: چند کندل قدیمی‌تر از پنجره دریافتی بود و پردازش نشد.")
        ind = compute(candles, cfg)
        last_i = len(candles) - 1

        def ai_hook(sig, plan, i):
            if cfg.ai_mode == "off" or i != last_i:
                return None
            return review(sig.side, plan, _snapshot(ind, candles, i), cfg.ai_mode)

        for i in new_idx:
            for ev in engine.step(state, candles, ind, i, cfg, ai_hook):
                if "trade" in ev:
                    closed_trades.append(ev["trade"])
                print(f"[event] {ev['type']} {ev.get('side', '')} {engine.day_of(ev['ts'])}")
                stale = now - (ev["ts"] + data.TF) > 2 * data.TF
                text = notify.event_text(ev, stale)
                if text:
                    messages.append(text)

    if state.get("last_summary_day") != today:
        state["last_summary_day"] = today
        messages.append(notify.summary_text(state, candles[-1].c))

    state["last_error_day"] = None
    engine.save_state(state_path, state)       # اول ذخیره، بعد اعلان؛ تا اگر تلگرام خطا داد حالت گم نشود
    _append_trades(trades_path, closed_trades)
    for m in messages:
        send(m)
    return state


if __name__ == "__main__":
    run()
