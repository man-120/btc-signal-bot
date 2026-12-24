"""درخواست‌های HTTP با کتابخانه استاندارد. پیام خطا هرگز آدرس کامل (که ممکن است توکن داشته باشد) را چاپ نمی‌کند."""
import json
import urllib.error
import urllib.parse
import urllib.request

UA = "btc-signal-bot/1.0 (paper-trading)"


def _open(req, timeout):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"network error: {type(e.reason).__name__}") from None
    except (TimeoutError, json.JSONDecodeError) as e:
        raise RuntimeError(type(e).__name__) from None


def get_json(url, params=None, headers=None, timeout=20):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    h = {"User-Agent": UA, "Accept": "application/json"}
    h.update(headers or {})
    return _open(urllib.request.Request(url, headers=h), timeout)


def post_json(url, payload, headers=None, timeout=20):
    h = {"User-Agent": UA, "Accept": "application/json", "Content-Type": "application/json"}
    h.update(headers or {})
    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=h, method="POST")
    return _open(req, timeout)
