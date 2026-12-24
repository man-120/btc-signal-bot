import json
import os
import random
import tempfile
import unittest
from dataclasses import replace

from btcbot import ai_review, backtest, data, engine, indicators, notify
from btcbot import main as bot_main
from btcbot.config import Config
from btcbot.indicators import Indicators
from btcbot.models import Candle
from btcbot.strategy import Signal, signal_at

CFG = Config()
T0 = 1_700_000_000 - (1_700_000_000 % 900)


# ---------- ابزار ساخت داده ----------
def long_candle(i, **kw):
    d = dict(o=99.9, h=100.3, l=99.8, c=100.2)
    d.update(kw)
    return Candle(T0 + i * 900, d["o"], d["h"], d["l"], d["c"], 1.0)


def short_candle(i, **kw):
    d = dict(o=100.1, h=100.2, l=99.7, c=99.8)
    d.update(kw)
    return Candle(T0 + i * 900, d["o"], d["h"], d["l"], d["c"], 1.0)


def make_ind(n, trend="up"):
    if trend == "up":
        return Indicators([100.0] * n, [99.0] * n, [90.0] * n, [50.0] * n, [0.5] * n)
    return Indicators([100.0] * n, [101.0] * n, [110.0] * n, [50.0] * n, [0.5] * n)


def long_setup(n=20, k=10):
    candles = [long_candle(i) for i in range(n)]
    ind = make_ind(n, "up")
    ind.rsi[k - 2], ind.rsi[k - 1], ind.rsi[k] = 40.0, 44.0, 46.0
    return candles, ind, k


def short_setup(n=20, k=10):
    candles = [short_candle(i) for i in range(n)]
    ind = make_ind(n, "down")
    ind.rsi[k - 2], ind.rsi[k - 1], ind.rsi[k] = 60.0, 56.0, 54.0
    return candles, ind, k


def run_steps(state, candles, ind, idxs, cfg=CFG, hook=None):
    evs = []
    for i in idxs:
        evs += engine.step(state, candles, ind, i, cfg, hook)
    return evs


def random_walk(n, seed=1):
    rnd = random.Random(seed)
    price, out = 40000.0, []
    for i in range(n):
        o = price
        c = o * (1 + rnd.gauss(0, 0.002))
        h = max(o, c) * (1 + abs(rnd.gauss(0, 0.0007)))
        l = min(o, c) * (1 - abs(rnd.gauss(0, 0.0007)))
        out.append(Candle(T0 + i * 900, o, h, l, c, 10.0))
        price = c
    return out


# ---------- اندیکاتورها ----------
class TestIndicators(unittest.TestCase):
    def test_ema_constant(self):
        out = indicators.ema([5.0] * 30, 10)
        self.assertIsNone(out[8])
        self.assertAlmostEqual(out[9], 5.0)
        self.assertAlmostEqual(out[-1], 5.0)

    def test_ema_known_value(self):
        # seed = میانگین ۳ مقدار اول = 2 ؛ k = 0.5 ؛ بعدی = 4*0.5 + 2*0.5 = 3
        out = indicators.ema([1, 2, 3, 4], 3)
        self.assertAlmostEqual(out[2], 2.0)
        self.assertAlmostEqual(out[3], 3.0)

    def test_rsi_extremes(self):
        up = indicators.rsi([float(i) for i in range(1, 40)], 14)
        down = indicators.rsi([float(i) for i in range(40, 1, -1)], 14)
        self.assertAlmostEqual(up[-1], 100.0)
        self.assertAlmostEqual(down[-1], 0.0)

    def test_rsi_flat_is_50(self):
        self.assertAlmostEqual(indicators.rsi([10.0] * 30, 14)[-1], 50.0)

    def test_atr_constant_range(self):
        n = 40
        out = indicators.atr([101.0] * n, [99.0] * n, [100.0] * n, 14)
        self.assertAlmostEqual(out[-1], 2.0)
        self.assertIsNone(out[12])


# ---------- استراتژی ----------
class TestStrategy(unittest.TestCase):
    def test_long_signal(self):
        candles, ind, k = long_setup()
        sig = signal_at(ind, candles, k, CFG)
        self.assertEqual(sig.side, "long")
        self.assertAlmostEqual(sig.stop, 100.2 - 1.5 * 0.5)

    def test_short_signal(self):
        candles, ind, k = short_setup()
        sig = signal_at(ind, candles, k, CFG)
        self.assertEqual(sig.side, "short")
        self.assertAlmostEqual(sig.stop, 99.8 + 0.75)

    def test_no_signal_without_pullback(self):
        candles, ind, k = long_setup()
        ind.rsi[k - 2] = 50.0  # هیچ‌وقت زیر ۴۲ نرفته
        self.assertIsNone(signal_at(ind, candles, k, CFG))

    def test_no_signal_against_trend(self):
        candles, ind, k = long_setup()
        ind.ema_t[k] = 150.0  # قیمت زیر EMA200
        self.assertIsNone(signal_at(ind, candles, k, CFG))

    def test_no_signal_bearish_candle(self):
        candles, ind, k = long_setup()
        candles[k] = long_candle(k, o=100.5, c=100.2)
        self.assertIsNone(signal_at(ind, candles, k, CFG))

    def test_volatility_filters(self):
        candles, ind, k = long_setup()
        ind.atr[k] = 0.05  # ۰٫۰۵٪ < حداقل
        self.assertIsNone(signal_at(ind, candles, k, CFG))
        ind.atr[k] = 3.0   # ۳٪ > حداکثر
        self.assertIsNone(signal_at(ind, candles, k, CFG))

    def test_warmup_none(self):
        candles, ind, k = long_setup()
        ind.ema_t[k] = None
        self.assertIsNone(signal_at(ind, candles, k, CFG))

    def test_disable_sides(self):
        candles, ind, k = long_setup()
        self.assertIsNone(signal_at(ind, candles, k, replace(CFG, allow_long=False)))


# ---------- موتور معامله کاغذی ----------
class TestEngine(unittest.TestCase):
    def test_plan_sizing_risk_is_one_percent(self):
        p = engine.build_plan(Signal("long", 100.2, 99.45, "x"), 1000.0, CFG)
        self.assertAlmostEqual(p["qty"] * abs(p["entry"] - p["stop"]), 10.0, places=6)
        self.assertGreater(p["tp1"], p["entry"])
        self.assertGreater(p["tp2"], p["tp1"])

    def test_plan_short_geometry(self):
        p = engine.build_plan(Signal("short", 99.8, 100.55, "x"), 1000.0, CFG)
        self.assertLess(p["tp1"], p["entry"])
        self.assertLess(p["tp2"], p["tp1"])

    def test_leverage_cap(self):
        p = engine.build_plan(Signal("long", 100.0, 99.82, "x"), 1000.0, CFG)
        self.assertLessEqual(p["notional"], 1000.0 * CFG.max_leverage + 1e-6)
        self.assertLess(p["risk_amount"], 10.0)

    def test_stop_too_wide_rejected(self):
        self.assertIsNone(engine.build_plan(Signal("long", 100.0, 97.0, "x"), 1000.0, CFG))

    def test_long_tp1_then_tp2(self):
        candles, ind, k = long_setup(n=30)
        st = engine.new_state(CFG)
        evs = run_steps(st, candles, ind, range(0, k + 1))
        self.assertEqual([e["type"] for e in evs], ["entry"])
        plan = evs[0]["plan"]
        self.assertIsNotNone(st["position"])
        eq_after_entry = st["equity"]
        self.assertLess(eq_after_entry, 1000.0)  # کارمزد ورود

        candles[k + 1] = long_candle(k + 1, h=plan["tp1"] + 0.05, l=100.0, c=101.0)
        evs = run_steps(st, candles, ind, [k + 1])
        self.assertEqual([e["type"] for e in evs], ["tp1"])
        self.assertTrue(st["position"]["tp1_hit"])
        self.assertAlmostEqual(st["position"]["stop"], plan["entry"])
        self.assertAlmostEqual(st["position"]["qty"], plan["qty"] * 0.5, places=9)

        candles[k + 2] = long_candle(k + 2, h=plan["tp2"] + 0.05, l=plan["entry"] + 0.1, c=102.0)
        evs = run_steps(st, candles, ind, [k + 2])
        self.assertEqual([e["type"] for e in evs], ["tp2"])
        self.assertIsNone(st["position"])
        t = evs[0]["trade"]
        self.assertGreater(t["pnl"], 0)
        self.assertGreater(t["r"], 1.5)
        self.assertEqual(st["stats"]["wins"], 1)
        self.assertGreater(st["equity"], 1000.0)

    def test_long_stop_loss_and_cooldown(self):
        candles, ind, k = long_setup(n=30)
        st = engine.new_state(CFG)
        run_steps(st, candles, ind, range(0, k + 1))
        stop = st["position"]["stop"]
        candles[k + 1] = long_candle(k + 1, l=stop - 0.2, c=99.0)
        evs = run_steps(st, candles, ind, [k + 1])
        self.assertEqual(evs[0]["type"], "stop")
        self.assertLess(evs[0]["trade"]["pnl"], 0)
        self.assertAlmostEqual(evs[0]["trade"]["r"], -1.0, delta=0.2)
        self.assertEqual(st["day_losses"], 1)
        self.assertGreater(st["cooldown_until_ts"], candles[k + 1].ts)
        self.assertLess(st["equity"], 1000.0)

    def test_stop_wins_when_both_touched_same_candle(self):
        candles, ind, k = long_setup(n=30)
        st = engine.new_state(CFG)
        run_steps(st, candles, ind, range(0, k + 1))
        p = st["position"]
        candles[k + 1] = long_candle(k + 1, h=p["tp1"] + 1, l=p["stop"] - 1)
        evs = run_steps(st, candles, ind, [k + 1])
        self.assertEqual([e["type"] for e in evs], ["stop"])

    def test_gap_through_stop_fills_at_open(self):
        candles, ind, k = long_setup(n=30)
        st = engine.new_state(CFG)
        run_steps(st, candles, ind, range(0, k + 1))
        stop = st["position"]["stop"]
        candles[k + 1] = long_candle(k + 1, o=stop - 2.0, h=stop - 1.5, l=stop - 3.0, c=stop - 2.5)
        evs = run_steps(st, candles, ind, [k + 1])
        self.assertLess(evs[0]["price"], stop - 1.9)

    def test_breakeven_after_tp1(self):
        candles, ind, k = long_setup(n=30)
        st = engine.new_state(CFG)
        run_steps(st, candles, ind, range(0, k + 1))
        p = st["position"]
        candles[k + 1] = long_candle(k + 1, h=p["tp1"] + 0.01, l=100.0, c=101.0)
        run_steps(st, candles, ind, [k + 1])
        candles[k + 2] = long_candle(k + 2, h=101.0, l=p["entry"] - 0.5, c=100.0)
        evs = run_steps(st, candles, ind, [k + 2])
        self.assertEqual(evs[0]["type"], "breakeven_stop")
        self.assertAlmostEqual(evs[0]["trade"]["r"], 0.75 * 1.0, delta=0.5)  # نیمی از 1.5R تقریباً حفظ می‌شود

    def test_short_flow(self):
        candles, ind, k = short_setup(n=30)
        st = engine.new_state(CFG)
        evs = run_steps(st, candles, ind, range(0, k + 1))
        self.assertEqual(evs[0]["side"], "short")
        p = evs[0]["plan"]
        candles[k + 1] = short_candle(k + 1, l=p["tp1"] - 0.05, h=99.9, c=99.0)
        evs = run_steps(st, candles, ind, [k + 1])
        self.assertEqual(evs[0]["type"], "tp1")
        candles[k + 2] = short_candle(k + 2, l=p["tp2"] - 0.05, h=p["entry"] - 0.1, c=98.0)
        evs = run_steps(st, candles, ind, [k + 2])
        self.assertEqual(evs[0]["type"], "tp2")
        self.assertGreater(evs[0]["trade"]["pnl"], 0)

    def test_short_stop(self):
        candles, ind, k = short_setup(n=30)
        st = engine.new_state(CFG)
        run_steps(st, candles, ind, range(0, k + 1))
        candles[k + 1] = short_candle(k + 1, h=st["position"]["stop"] + 0.3)
        evs = run_steps(st, candles, ind, [k + 1])
        self.assertEqual(evs[0]["type"], "stop")
        self.assertLess(evs[0]["trade"]["pnl"], 0)

    def test_timeout_exit(self):
        cfg = replace(CFG, max_hold_candles=3)
        candles, ind, k = long_setup(n=30)
        st = engine.new_state(cfg)
        run_steps(st, candles, ind, range(0, k + 1), cfg)
        evs = run_steps(st, candles, ind, range(k + 1, k + 4), cfg)
        self.assertEqual(evs[-1]["type"], "timeout")
        self.assertIsNone(st["position"])

    def test_daily_loss_limit_blocks_entry(self):
        candles, ind, k = long_setup()
        st = engine.new_state(CFG)
        st["day"] = engine.day_of(candles[k].ts)
        st["day_start_equity"] = 1000.0
        st["equity"] = 960.0
        evs = run_steps(st, candles, ind, [k])
        self.assertEqual(evs[0]["type"], "signal_skipped")
        self.assertEqual(evs[0]["reason"], "daily_loss_limit")
        self.assertIsNone(st["position"])

    def test_max_losses_blocks_entry(self):
        candles, ind, k = long_setup()
        st = engine.new_state(CFG)
        st["day"] = engine.day_of(candles[k].ts)
        st["day_losses"] = CFG.max_losses_per_day
        evs = run_steps(st, candles, ind, [k])
        self.assertEqual(evs[0]["reason"], "max_losses_today")

    def test_new_day_resets_counters(self):
        candles, ind, k = long_setup()
        st = engine.new_state(CFG)
        st["day"] = "1999-01-01"
        st["day_losses"] = 5
        run_steps(st, candles, ind, [0])
        self.assertEqual(st["day_losses"], 0)

    def test_ai_veto_blocks_trade(self):
        cfg = replace(CFG, ai_mode="veto")
        candles, ind, k = long_setup()
        st = engine.new_state(cfg)
        hook = lambda sig, plan, i: {"verdict": "REJECT", "reason": "تست", "provider": "x"}  # noqa: E731
        evs = run_steps(st, candles, ind, [k], cfg, hook)
        self.assertEqual(evs[0]["type"], "ai_veto")
        self.assertIsNone(st["position"])

    def test_ai_advisory_does_not_block(self):
        candles, ind, k = long_setup()
        st = engine.new_state(CFG)
        hook = lambda sig, plan, i: {"verdict": "REJECT", "reason": "تست", "provider": "x"}  # noqa: E731
        evs = run_steps(st, candles, ind, [k], CFG, hook)
        self.assertEqual(evs[0]["type"], "entry")
        self.assertEqual(evs[0]["review"]["verdict"], "REJECT")

    def test_state_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "s.json")
            st = engine.new_state(CFG)
            st["equity"] = 1234.5
            engine.save_state(p, st)
            self.assertEqual(engine.load_state(p, CFG)["equity"], 1234.5)
            with open(p, "w") as f:
                f.write("not json")
            self.assertEqual(engine.load_state(p, CFG)["equity"], CFG.start_equity)


# ---------- داده ----------
class TestData(unittest.TestCase):
    def test_parse_kraken(self):
        payload = {"error": [], "result": {"XXBTZUSD": [[1700000100, "10", "12", "9", "11", "10.5", "3.2", 7]], "last": 1}}
        c = data.parse_kraken(payload)[0]
        self.assertEqual((c.ts, c.o, c.h, c.l, c.c, c.v), (1700000100, 10.0, 12.0, 9.0, 11.0, 3.2))

    def test_parse_kraken_error(self):
        with self.assertRaises(RuntimeError):
            data.parse_kraken({"error": ["EGeneral:Invalid"], "result": {}})

    def test_parse_bitstamp(self):
        payload = {"data": {"pair": "BTC/USD", "ohlc": [
            {"timestamp": "1700000100", "open": "10", "high": "12", "low": "9", "close": "11", "volume": "2"}]}}
        self.assertEqual(data.parse_bitstamp(payload)[0].h, 12.0)

    def test_parse_okx_ms(self):
        payload = {"data": [["1700000100000", "10", "12", "9", "11", "5", "0", "0", "1"]]}
        c = data.parse_okx(payload)[0]
        self.assertEqual(c.ts, 1700000100)
        self.assertEqual(c.l, 9.0)

    def test_parse_coinbase_order(self):
        c = data.parse_coinbase([[1700000100, 9, 12, 10, 11, 4]])[0]  # time, low, high, open, close, volume
        self.assertEqual((c.o, c.h, c.l, c.c), (10.0, 12.0, 9.0, 11.0))

    def test_clean_drops_unclosed_and_dupes(self):
        a = Candle(1000, 1, 1, 1, 1, 1)
        b = Candle(1900, 1, 1, 1, 1, 1)
        cur = Candle(2800, 1, 1, 1, 1, 1)
        out = data._clean([b, a, a, cur], now=2800 + 100)  # کندل ۲۸۰۰ تا ۳۷۰۰ هنوز باز است
        self.assertEqual([c.ts for c in out], [1000, 1900])

    def test_fetch_fallback(self):
        good = [Candle(T0 + i * 900, 1, 1, 1, 1, 1) for i in range(300)]

        def bad():
            raise RuntimeError("HTTP 403")

        cs, name = data.fetch_candles(260, now=T0 + 400 * 900, sources=[("a", bad), ("b", lambda: good)])
        self.assertEqual(name, "b")
        self.assertEqual(len(cs), 300)

    def test_fetch_all_fail(self):
        def bad():
            raise RuntimeError("HTTP 451")
        with self.assertRaises(RuntimeError):
            data.fetch_candles(260, now=T0, sources=[("a", bad)])

    def test_fetch_too_few_candles_falls_through(self):
        few = [Candle(T0 + i * 900, 1, 1, 1, 1, 1) for i in range(50)]
        many = [Candle(T0 + i * 900, 1, 1, 1, 1, 1) for i in range(300)]
        _, name = data.fetch_candles(260, now=T0 + 400 * 900, sources=[("few", lambda: few), ("many", lambda: many)])
        self.assertEqual(name, "many")


# ---------- هوش مصنوعی ----------
class TestAI(unittest.TestCase):
    def test_parse_plain(self):
        r = ai_review.parse_reply('{"verdict": "confirm", "reason": "روند خوب است"}')
        self.assertEqual(r["verdict"], "CONFIRM")

    def test_parse_fenced(self):
        r = ai_review.parse_reply('```json\n{"verdict":"REJECT","reason":"x"}\n```')
        self.assertEqual(r["verdict"], "REJECT")

    def test_parse_invalid_verdict(self):
        self.assertIsNone(ai_review.parse_reply('{"verdict":"BUY NOW","reason":"x"}'))
        self.assertIsNone(ai_review.parse_reply("no json here"))
        self.assertIsNone(ai_review.parse_reply(""))

    def test_reason_truncated(self):
        r = ai_review.parse_reply(json.dumps({"verdict": "NEUTRAL", "reason": "a" * 1000}))
        self.assertEqual(len(r["reason"]), 300)

    def test_empty_model_env_uses_default(self):
        os.environ["GEMINI_MODEL"] = ""
        os.environ["GROQ_MODEL"] = "  "
        try:
            self.assertEqual(ai_review._model("GEMINI_MODEL", ai_review.DEFAULT_GEMINI_MODEL), ai_review.DEFAULT_GEMINI_MODEL)
            self.assertEqual(ai_review._model("GROQ_MODEL", ai_review.DEFAULT_GROQ_MODEL), ai_review.DEFAULT_GROQ_MODEL)
            os.environ["GROQ_MODEL"] = "my/model"
            self.assertEqual(ai_review._model("GROQ_MODEL", "x"), "my/model")
        finally:
            os.environ.pop("GEMINI_MODEL", None)
            os.environ.pop("GROQ_MODEL", None)

    def test_no_keys_returns_none(self):
        for k in ("GEMINI_API_KEY", "GROQ_API_KEY"):
            os.environ.pop(k, None)
        plan = {"entry": 1, "stop": 1, "tp1": 1, "tp2": 1}
        snap = {"price": 1, "ema20": 1, "ema50": 1, "ema200": 1, "rsi": 1, "atr_pct": 1, "closes": [1]}
        self.assertIsNone(ai_review.review("long", plan, snap, "advisory"))
        self.assertIsNone(ai_review.review("long", plan, snap, "off"))


# ---------- اجرای زنده (با داده و تلگرام جعلی) ----------
class TestMain(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = os.path.join(self.tmp.name, "state.json")
        self.trades = os.path.join(self.tmp.name, "data", "trades.csv")
        self.sent = []

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, candles, now):
        return bot_main.run(now=now, fetch=lambda min_needed, now: (candles, "fake"), send=self.sent.append,
                            review=lambda *a, **k: None, state_path=self.state, trades_path=self.trades)

    def test_first_run_initializes_without_trading(self):
        cs = random_walk(400)
        st = self._run(cs, cs[-1].ts + 900 + 60)
        self.assertEqual(st["last_ts"], cs[-1].ts)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("شروع شد", self.sent[0])

    def test_second_run_processes_only_new_candles(self):
        cs = random_walk(500)
        self._run(cs[:400], cs[399].ts + 960)
        before = len(self.sent)
        st = self._run(cs[:420], cs[419].ts + 960)
        self.assertEqual(st["last_ts"], cs[419].ts)
        self.assertGreaterEqual(len(self.sent), before)
        # اجرای دوباره بدون کندل جدید نباید چیزی تغییر دهد
        n = len(self.sent)
        self._run(cs[:420], cs[419].ts + 1000)
        self.assertEqual(len(self.sent), n)

    def test_catch_up_many_candles_keeps_state_consistent(self):
        cs = random_walk(1500, seed=7)
        self._run(cs[:400], cs[399].ts + 960)
        st = self._run(cs[:1400], cs[1399].ts + 960)
        self.assertEqual(st["last_ts"], cs[1399].ts)
        with open(self.state, encoding="utf-8") as f:
            saved = json.load(f)
        self.assertEqual(saved["last_ts"], cs[1399].ts)
        if os.path.exists(self.trades):
            with open(self.trades, encoding="utf-8") as f:
                rows = f.read().strip().splitlines()
            self.assertEqual(len(rows) - 1, saved["stats"]["trades"])

    def test_fetch_failure_notifies_once_per_day(self):
        def boom(min_needed, now):
            raise RuntimeError("HTTP 403")
        now = T0 + 5 * 3600
        for _ in range(3):
            bot_main.run(now=now, fetch=boom, send=self.sent.append, state_path=self.state, trades_path=self.trades)
        self.assertEqual(len(self.sent), 1)
        self.assertIn("نتوانست داده بگیرد", self.sent[0])


# ---------- بک‌تست ----------
class TestBacktest(unittest.TestCase):
    def test_runs_on_random_walk_and_accounting_balances(self):
        cs = random_walk(4000, seed=3)
        s = backtest.run_backtest(cs, CFG)
        self.assertGreaterEqual(s["trades"], 1)
        total = sum(t["pnl"] for t in s["trade_list"])
        self.assertAlmostEqual(s["net_pnl"], total, places=6)  # همه معاملات بسته شده‌اند
        self.assertGreaterEqual(s["max_drawdown_pct"], 0)
        self.assertEqual(s["long_trades"] + s["short_trades"], s["trades"])

    def test_csv_loader_formats(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.csv")
            with open(p, "w") as f:
                f.write("Time,Open,High,Low,Close,Volume\n1700000100000,1,2,0.5,1.5,10\n1700001000000,1.5,2,1,1.8,11\n")
            cs = backtest.load_csv(p)
            self.assertEqual(cs[0].ts, 1700000100)
            self.assertEqual(len(cs), 2)
            with open(p, "w") as f:
                f.write("time,open,high,low,close\n2026-12-01T00:00:00Z,1,2,0.5,1.5\n")
            self.assertEqual(backtest.load_csv(p)[0].ts, 1796083200)

    def test_csv_missing_column(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.csv")
            with open(p, "w") as f:
                f.write("time,open,high,low\n1,1,1,1\n")
            with self.assertRaises(ValueError):
                backtest.load_csv(p)


# ---------- پیام‌ها ----------
class TestNotify(unittest.TestCase):
    def test_entry_text_contains_levels_and_test_note(self):
        candles, ind, k = long_setup()
        st = engine.new_state(CFG)
        ev = run_steps(st, candles, ind, [k], hook=lambda s, p, i: {"verdict": "CONFIRM", "reason": "ok", "provider": "g"})[0]
        text = notify.event_text(ev)
        self.assertIn("حد ضرر", text)
        self.assertIn("حالت تست", text)
        self.assertIn("تأیید", text)

    def test_skipped_is_silent(self):
        self.assertIsNone(notify.event_text({"type": "signal_skipped", "ts": T0, "side": "long", "reason": "cooldown"}))


if __name__ == "__main__":
    unittest.main()
