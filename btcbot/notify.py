"""ارسال پیام تلگرام و ساخت متن پیام‌های فارسی."""
import os
from datetime import datetime, timezone

from .net import post_json

TEST_NOTE = "⚠️ حالت تست: هیچ معامله واقعی انجام نمی‌شود."


def send(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        print("[تلگرام غیرفعال — متن پیام:]\n" + text + "\n")
        return False
    try:
        post_json(f"https://api.telegram.org/bot{token}/sendMessage",
                  {"chat_id": chat, "text": text, "disable_web_page_preview": True})
        return True
    except Exception as e:  # noqa: BLE001
        print("خطا در ارسال تلگرام:", e)
        return False


def _p(x):
    return f"{x:,.0f}" if abs(x) >= 1000 else f"{x:,.2f}"


def _t(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


SIDE_FA = {"long": "لانگ 🟢", "short": "شورت 🔴"}
VERDICT_FA = {"CONFIRM": "تأیید ✅", "REJECT": "رد ❌", "NEUTRAL": "خنثی ⚪"}
EXIT_FA = {
    "tp1": "🎯 هدف اول لمس شد؛ نیمی از حجم بسته شد و حد ضرر روی نقطه ورود رفت",
    "tp2": "✅ هدف دوم لمس شد",
    "stop": "🛑 حد ضرر خورد",
    "breakeven_stop": "⚪ خروج در نقطه ورود (حد ضرر جابه‌جا شده)",
    "timeout": "⏱ خروج زمانی (معامله زیاد طول کشید)",
    "end_of_test": "پایان تست",
}
SKIP_FA = {"cooldown": "استراحت بعد از ضرر", "max_losses_today": "سقف ضرر تعدادی امروز",
           "daily_loss_limit": "سقف ضرر روزانه", "stop_too_wide": "حد ضرر خیلی دور"}


def _review_line(review):
    if not review:
        return "نظر AI: در دسترس نبود (کلید یا نام مدل را چک کن؛ جزئیات در لاگ Actions)"
    return f"نظر AI ({review.get('provider', '?')}): {VERDICT_FA[review['verdict']]} — {review['reason']}"


def entry_text(ev, stale=False):
    p = ev["plan"]
    lines = [
        f"🔔 سیگنال آزمایشی {SIDE_FA[ev['side']]} — بیت‌کوین ۱۵ دقیقه",
        f"کندل: {_t(ev['ts'])}" + ("  (کندل قدیمی؛ بعد از تأخیر اجرا)" if stale else ""),
        f"دلیل: {ev['reason']}",
        f"ورود: {_p(p['entry'])}",
        f"حد ضرر: {_p(p['stop'])}",
        f"هدف ۱: {_p(p['tp1'])} | هدف ۲: {_p(p['tp2'])}",
        f"حجم کاغذی: {p['qty']:.4f} BTC | ریسک: {p['risk_amount']:.2f}$",
        _review_line(ev.get("review")),
        TEST_NOTE,
    ]
    return "\n".join(lines)


def veto_text(ev):
    return (f"🚫 سیگنال {SIDE_FA[ev['side']]} توسط AI رد شد ({_t(ev['ts'])})\n"
            f"{_review_line(ev['review'])}\nورود پیشنهادی بود: {_p(ev['plan']['entry'])}")


def exit_text(ev):
    sign = "+" if ev["net"] >= 0 else ""
    lines = [f"{EXIT_FA.get(ev['type'], ev['type'])} — {SIDE_FA[ev['side']]}",
             f"قیمت: {_p(ev['price'])} | نتیجه این بخش: {sign}{ev['net']:.2f}$"]
    t = ev.get("trade")
    if t:
        s = "+" if t["pnl"] >= 0 else ""
        lines.append(f"نتیجه کل معامله: {s}{t['pnl']:.2f}$ ({t['r']:+.2f}R)")
    lines.append(f"سرمایه کاغذی: {ev['equity']:.2f}$")
    return "\n".join(lines)


def event_text(ev, stale=False):
    t = ev["type"]
    if t == "entry":
        return entry_text(ev, stale)
    if t == "ai_veto":
        return veto_text(ev)
    if t == "signal_skipped":
        return None  # فقط در لاگ؛ پیام نمی‌فرستیم تا شلوغ نشود
    return exit_text(ev)


def start_text(source, cfg):
    return (f"🤖 ربات سیگنال بیت‌کوین (حالت تست) شروع شد.\nمنبع داده: {source}\n"
            f"سرمایه کاغذی: {cfg.start_equity:.0f}$ | ریسک هر معامله: {cfg.risk_per_trade_pct}%\n"
            f"حالت AI: {cfg.ai_mode}\n{TEST_NOTE}")


def summary_text(state, price):
    st = state["stats"]
    wr = f"{st['wins'] / st['trades'] * 100:.0f}%" if st["trades"] else "—"
    pos = state["position"]
    pos_line = f"معامله باز: {SIDE_FA[pos['side']]} از {_p(pos['entry'])}" if pos else "معامله باز: ندارد"
    return (f"📊 گزارش روزانه (UTC)\nقیمت فعلی: {_p(price)}\nسرمایه کاغذی: {state['equity']:.2f}$\n"
            f"تعداد معاملات: {st['trades']} | برد: {wr} | مجموع R: {st['sum_r']:+.2f}\n{pos_line}")
