"""تنظیمات استراتژی و مدیریت ریسک. همه عددها را فقط از همین‌جا تغییر بده."""
import os
from dataclasses import dataclass, replace


@dataclass(frozen=True)
class Config:
    # --- بازار ---
    timeframe_minutes: int = 15

    # --- اندیکاتورها ---
    ema_fast: int = 20
    ema_slow: int = 50
    ema_trend: int = 200
    rsi_len: int = 14
    rsi_lookback: int = 8          # چند کندل اخیر برای پیدا کردن «پولبک»
    long_pullback_rsi: float = 42  # برای لانگ: RSI باید در این بازه زیر ۴۲ رفته باشد
    long_trigger_rsi: float = 45   # و حالا از ۴۵ به بالا عبور کند
    short_pullback_rsi: float = 58
    short_trigger_rsi: float = 55
    atr_len: int = 14

    # --- فیلتر نوسان ---
    min_atr_pct: float = 0.12      # بازار خیلی خواب: ورود نکن
    max_atr_pct: float = 1.5       # بازار خیلی هیجانی: ورود نکن

    # --- حد ضرر و اهداف ---
    atr_stop_mult: float = 1.5
    max_stop_pct: float = 1.5      # اگر فاصله حد ضرر بیشتر از این درصد بود، رد کن
    tp1_r: float = 1.5
    tp2_r: float = 3.0
    tp1_close_fraction: float = 0.5
    max_hold_candles: int = 64     # ۶۴ کندل ۱۵ دقیقه‌ای = ۱۶ ساعت
    cooldown_candles: int = 4      # بعد از ضرر چند کندل صبر کن

    # --- حساب کاغذی ---
    start_equity: float = 1000.0
    risk_per_trade_pct: float = 1.0
    max_leverage: float = 3.0
    fee_pct: float = 0.05          # کارمزد هر سمت (درصد)
    slippage_pct: float = 0.02     # لغزش قیمت هر ورود/خروج بازاری (درصد)

    # --- محدودیت روزانه ---
    daily_loss_limit_pct: float = 3.0
    max_losses_per_day: int = 3

    allow_long: bool = True
    allow_short: bool = True

    # off | advisory | veto
    ai_mode: str = "advisory"


def load_config() -> Config:
    cfg = Config()
    mode = os.environ.get("AI_MODE", "").strip().lower()
    if mode in ("off", "advisory", "veto"):
        cfg = replace(cfg, ai_mode=mode)
    return cfg
