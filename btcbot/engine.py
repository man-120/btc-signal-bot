"""موتور معامله «کاغذی» (شبیه‌سازی): هیچ سفارش واقعی ثبت نمی‌شود.
یک تابع step برای هر کندل بسته‌شده؛ هم در اجرای زنده و هم در بک‌تست استفاده می‌شود.

فرض‌های محافظه‌کارانه:
- اگر در یک کندل هم حد ضرر و هم هدف لمس شد، حد ضرر اول حساب می‌شود.
- حد ضرر و خروج بازاری با لغزش قیمت و کارمزد محاسبه می‌شوند.
- بعد از هدف اول، نیمی از حجم بسته می‌شود و حد ضرر به نقطه ورود می‌رود.
"""
import json
import os
from datetime import datetime, timezone

from .strategy import signal_at

TF = 900


def new_state(cfg):
    return {
        "equity": cfg.start_equity,
        "position": None,
        "last_ts": None,
        "cooldown_until_ts": 0,
        "day": None,
        "day_start_equity": cfg.start_equity,
        "day_losses": 0,
        "stats": {"trades": 0, "wins": 0, "net_pnl": 0.0, "sum_r": 0.0},
        "last_summary_day": None,
        "last_error_day": None,
    }


def load_state(path, cfg):
    st = new_state(cfg)
    try:
        with open(path, encoding="utf-8") as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            st.update(saved)
    except (FileNotFoundError, json.JSONDecodeError):
        pass
    return st


def save_state(path, state):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def day_of(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")


def _roll_day(state, ts):
    d = day_of(ts)
    if state["day"] != d:
        state["day"] = d
        state["day_start_equity"] = state["equity"]
        state["day_losses"] = 0


def can_trade(state, candle, cfg):
    if candle.ts < state["cooldown_until_ts"]:
        return False, "cooldown"
    if state["day_losses"] >= cfg.max_losses_per_day:
        return False, "max_losses_today"
    base = state["day_start_equity"]
    if base > 0 and (state["equity"] - base) / base * 100 <= -cfg.daily_loss_limit_pct:
        return False, "daily_loss_limit"
    return True, ""


def build_plan(sig, equity, cfg):
    if equity <= 0:
        return None
    slip = cfg.slippage_pct / 100
    is_long = sig.side == "long"
    fill = sig.price * (1 + slip) if is_long else sig.price * (1 - slip)
    risk_unit = abs(fill - sig.stop)
    if risk_unit <= 0 or risk_unit / fill * 100 > cfg.max_stop_pct:
        return None
    risk_amount = equity * cfg.risk_per_trade_pct / 100
    qty = risk_amount / risk_unit
    max_qty = equity * cfg.max_leverage / fill
    if qty > max_qty:
        qty = max_qty
        risk_amount = qty * risk_unit
    if qty <= 0:
        return None
    sgn = 1 if is_long else -1
    return {
        "side": sig.side,
        "signal_price": sig.price,
        "entry": fill,
        "stop": sig.stop,
        "tp1": fill + sgn * cfg.tp1_r * risk_unit,
        "tp2": fill + sgn * cfg.tp2_r * risk_unit,
        "qty": qty,
        "risk_amount": risk_amount,
        "notional": qty * fill,
    }


def _open(state, candle, plan, sig, review, cfg):
    fee = plan["qty"] * plan["entry"] * cfg.fee_pct / 100
    state["equity"] -= fee
    state["position"] = {
        "side": plan["side"], "entry_ts": candle.ts, "entry": plan["entry"],
        "stop": plan["stop"], "stop0": plan["stop"], "tp1": plan["tp1"], "tp2": plan["tp2"],
        "qty": plan["qty"], "qty0": plan["qty"], "tp1_hit": False,
        "risk_amount": plan["risk_amount"], "realized": -fee, "held": 0,
    }
    return {"type": "entry", "ts": candle.ts, "side": plan["side"], "plan": plan,
            "reason": sig.reason, "review": review, "equity": state["equity"]}


def _adverse(price, closing_long, cfg):
    slip = cfg.slippage_pct / 100
    return price * (1 - slip) if closing_long else price * (1 + slip)


def _exit(state, candle, price, qty, kind, cfg):
    pos = state["position"]
    qty = min(qty, pos["qty"])
    is_long = pos["side"] == "long"
    gross = (price - pos["entry"]) * qty if is_long else (pos["entry"] - price) * qty
    fee = qty * price * cfg.fee_pct / 100
    net = gross - fee
    state["equity"] += net
    pos["realized"] += net
    pos["qty"] -= qty
    ev = {"type": kind, "ts": candle.ts, "side": pos["side"], "price": price,
          "qty": qty, "net": net, "equity": state["equity"]}
    if pos["qty"] <= pos["qty0"] * 1e-9:
        total = pos["realized"]
        r = total / pos["risk_amount"] if pos["risk_amount"] > 0 else 0.0
        trade = {"open_ts": pos["entry_ts"], "close_ts": candle.ts, "side": pos["side"],
                 "entry": pos["entry"], "qty": pos["qty0"], "pnl": total, "r": r,
                 "exit_kind": kind, "held": pos["held"]}
        st = state["stats"]
        st["trades"] += 1
        st["net_pnl"] += total
        st["sum_r"] += r
        if total > 0:
            st["wins"] += 1
        if total < 0:
            state["day_losses"] += 1
            state["cooldown_until_ts"] = candle.ts + cfg.cooldown_candles * TF
        state["position"] = None
        ev["trade"] = trade
    return ev


def _manage(state, c, cfg):
    pos = state["position"]
    ev = []
    is_long = pos["side"] == "long"
    pos["held"] += 1

    stop_hit = c.l <= pos["stop"] if is_long else c.h >= pos["stop"]
    if stop_hit:
        gap = (c.o < pos["stop"]) if is_long else (c.o > pos["stop"])
        base = c.o if gap else pos["stop"]
        kind = "breakeven_stop" if pos["tp1_hit"] else "stop"
        ev.append(_exit(state, c, _adverse(base, is_long, cfg), pos["qty"], kind, cfg))
        return ev

    if not pos["tp1_hit"] and (c.h >= pos["tp1"] if is_long else c.l <= pos["tp1"]):
        ev.append(_exit(state, c, pos["tp1"], pos["qty0"] * cfg.tp1_close_fraction, "tp1", cfg))
        pos["tp1_hit"] = True
        pos["stop"] = pos["entry"]

    if pos["tp1_hit"] and (c.h >= pos["tp2"] if is_long else c.l <= pos["tp2"]):
        ev.append(_exit(state, c, pos["tp2"], pos["qty"], "tp2", cfg))
        return ev

    if pos["held"] >= cfg.max_hold_candles:
        ev.append(_exit(state, c, _adverse(c.c, is_long, cfg), pos["qty"], "timeout", cfg))
    return ev


def step(state, candles, ind, i, cfg, ai_hook=None):
    """یک کندل بسته‌شده را پردازش می‌کند و لیست رویدادها را برمی‌گرداند."""
    c = candles[i]
    events = []
    _roll_day(state, c.ts)
    if state["position"] is not None:
        events.extend(_manage(state, c, cfg))
    if state["position"] is None:
        sig = signal_at(ind, candles, i, cfg)
        if sig is not None:
            ok, why = can_trade(state, c, cfg)
            if not ok:
                events.append({"type": "signal_skipped", "ts": c.ts, "side": sig.side, "reason": why})
            else:
                plan = build_plan(sig, state["equity"], cfg)
                if plan is None:
                    events.append({"type": "signal_skipped", "ts": c.ts, "side": sig.side, "reason": "stop_too_wide"})
                else:
                    review = ai_hook(sig, plan, i) if ai_hook else None
                    if cfg.ai_mode == "veto" and review and review.get("verdict") == "REJECT":
                        events.append({"type": "ai_veto", "ts": c.ts, "side": sig.side, "plan": plan, "review": review})
                    else:
                        events.append(_open(state, c, plan, sig, review, cfg))
    state["last_ts"] = c.ts
    return events


def force_close(state, candle, cfg):
    """برای پایان بک‌تست: معامله باز را با قیمت بسته شدن آخرین کندل می‌بندد."""
    pos = state["position"]
    if pos is None:
        return None
    return _exit(state, candle, _adverse(candle.c, pos["side"] == "long", cfg), pos["qty"], "end_of_test", cfg)
