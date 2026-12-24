"""نظر دوم هوش مصنوعی (Gemini یا Groq با پلن رایگان) روی هر سیگنال.

مهم: AI فقط وقتی صدا زده می‌شود که قوانین استراتژی سیگنال داده‌اند (چند بار در هفته)، پس از سهمیه رایگان نمی‌گذرد.
- advisory: نظر AI فقط در پیام تلگرام نمایش داده می‌شود (پیش‌فرض برای مرحله تست)
- veto: اگر AI «REJECT» بگوید، سیگنال نادیده گرفته می‌شود
- off: AI خاموش
خروجی AI به‌عنوان «داده غیرقابل اعتماد» پردازش می‌شود: فقط سه مقدار مجاز برای verdict پذیرفته می‌شود.
"""
import json
import os
import re

from .net import post_json

# نام مدل‌های رایگان زود عوض می‌شود. اگر خطای ۴۰۴ دیدی، نام دقیق مدل را از AI Studio / کنسول Groq کپی کن
# و در GitHub بخش Variables با نام GEMINI_MODEL یا GROQ_MODEL ثبت کن (نیازی به تغییر کد نیست).
DEFAULT_GEMINI_MODEL = "gemini-flash-lite-latest"
DEFAULT_GROQ_MODEL = "openai/gpt-oss-120b"
VALID = {"CONFIRM", "REJECT", "NEUTRAL"}


def _model(env_name, default):
    return os.environ.get(env_name, "").strip() or default  # متغیر خالی یعنی پیش‌فرض


def build_prompt(side, plan, snap):
    return (
        "You are a cautious crypto risk reviewer. A rule-based bot produced a PAPER-TRADING signal on the "
        "Bitcoin 15-minute chart. Review it critically using ONLY the numbers below. Do not invent news.\n"
        f"Side: {side}\n"
        f"Entry: {plan['entry']:.0f}, Stop: {plan['stop']:.0f}, TP1: {plan['tp1']:.0f}, TP2: {plan['tp2']:.0f}\n"
        f"Price: {snap['price']:.0f}, EMA20: {snap['ema20']:.0f}, EMA50: {snap['ema50']:.0f}, EMA200: {snap['ema200']:.0f}\n"
        f"RSI14: {snap['rsi']:.1f}, ATR%: {snap['atr_pct']:.2f}\n"
        f"Last 12 closes (oldest first): {', '.join(f'{x:.0f}' for x in snap['closes'])}\n"
        'Reply with JSON only: {"verdict": "CONFIRM" | "REJECT" | "NEUTRAL", "reason": "<one short sentence in Persian>"}. '
        "Use REJECT only if there is a concrete reason in the numbers (e.g. entry is stretched far from EMA20, "
        "stop sits inside obvious noise, trend is weak)."
    )


def _gemini(prompt, key):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{_model('GEMINI_MODEL', DEFAULT_GEMINI_MODEL)}:generateContent"
    out = post_json(url, {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"},
    }, headers={"x-goog-api-key": key}, timeout=25)
    return out["candidates"][0]["content"]["parts"][0]["text"]


def _groq(prompt, key):
    out = post_json("https://api.groq.com/openai/v1/chat/completions", {
        "model": _model("GROQ_MODEL", DEFAULT_GROQ_MODEL),
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
    }, headers={"Authorization": f"Bearer {key}"}, timeout=25)
    return out["choices"][0]["message"]["content"]


def parse_reply(text):
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    verdict = str(obj.get("verdict", "")).strip().upper()
    if verdict not in VALID:
        return None
    reason = re.sub(r"\s+", " ", str(obj.get("reason", ""))).strip()[:300]
    return {"verdict": verdict, "reason": reason}


def review(side, plan, snap, ai_mode="advisory"):
    if ai_mode == "off":
        return None
    prompt = build_prompt(side, plan, snap)
    for name, fn, env in (("gemini", _gemini, "GEMINI_API_KEY"), ("groq", _groq, "GROQ_API_KEY")):
        key = os.environ.get(env, "").strip()
        if not key:
            continue
        try:
            res = parse_reply(fn(prompt, key))
            if res:
                res["provider"] = name
                return res
            print(f"[ai] {name}: پاسخ نامعتبر")
        except Exception as e:  # noqa: BLE001
            print(f"[ai] {name} خطا: {e}")
    return None
