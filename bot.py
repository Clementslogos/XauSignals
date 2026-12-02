#!/usr/bin/env python3
"""XAUUSD signal bot (paper alerts, no broker connection).

Runs once per call: downloads gold candles from Twelve Data, applies the
EMA50/EMA200 trend + RSI pullback strategy to the last closed candle and,
if a setup just formed, sends a Telegram message with entry, stop loss,
take profit and suggested lot size. Designed to be run hourly by GitHub
Actions. Standard library only.

Secrets (environment variables):
  TWELVE_DATA_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
Optional settings: TIMEFRAME (15min, 30min, 1h, 4h), ACCOUNT_BALANCE,
RISK_PERCENT, START_HOUR, END_HOUR (UTC), FAST_EMA, SLOW_EMA, RSI_PERIOD,
RSI_BUY, RSI_SELL, ATR_PERIOD, ATR_SL_MULT, RISK_REWARD, SPREAD, CONTRACT_OZ.
"""
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

TF_MIN = {"15min": 15, "30min": 30, "1h": 60, "4h": 240}
NAN = float("nan")


def num(name, default):
    raw = os.environ.get(name, "").strip()
    try:
        return float(raw) if raw else default
    except ValueError:
        return default


def config():
    tf = os.environ.get("TIMEFRAME", "").strip() or "1h"
    if tf not in TF_MIN:
        raise SystemExit("Unsupported TIMEFRAME: %s" % tf)
    return {
        "tf": tf,
        "fast": int(num("FAST_EMA", 50)),
        "slow": int(num("SLOW_EMA", 200)),
        "rsi": int(num("RSI_PERIOD", 14)),
        "buy": num("RSI_BUY", 40),
        "sell": num("RSI_SELL", 60),
        "atr": int(num("ATR_PERIOD", 14)),
        "slm": num("ATR_SL_MULT", 1.5),
        "rr": num("RISK_REWARD", 2),
        "sh": int(num("START_HOUR", 8)),
        "eh": int(num("END_HOUR", 20)),
        "spread": num("SPREAD", 0.3),
        "balance": num("ACCOUNT_BALANCE", 10000),
        "risk": num("RISK_PERCENT", 1),
        "contract": num("CONTRACT_OZ", 100),
    }


# ---------------------------------------------------------------- indicators
def ema(v, p):
    o = [NAN] * len(v)
    if len(v) < p:
        return o
    prev = sum(v[:p]) / p
    o[p - 1] = prev
    k = 2.0 / (p + 1)
    for i in range(p, len(v)):
        prev = v[i] * k + prev * (1 - k)
        o[i] = prev
    return o


def rsi(c, p):
    o = [NAN] * len(c)
    if len(c) <= p:
        return o
    ag = al = 0.0
    for i in range(1, p + 1):
        d = c[i] - c[i - 1]
        if d >= 0:
            ag += d
        else:
            al -= d
    ag /= p
    al /= p
    o[p] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(p + 1, len(c)):
        d = c[i] - c[i - 1]
        ag = (ag * (p - 1) + max(d, 0)) / p
        al = (al * (p - 1) + max(-d, 0)) / p
        o[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return o


def atr(h, l, c, p):
    n = len(c)
    o = [NAN] * n
    if n <= p:
        return o
    tr = [h[0] - l[0]] + [
        max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
        for i in range(1, n)
    ]
    a = sum(tr[1:p + 1]) / p
    o[p] = a
    for i in range(p + 1, n):
        a = (a * (p - 1) + tr[i]) / p
        o[i] = a
    return o


def indicators(cs, cfg):
    cl = [x["c"] for x in cs]
    hi = [x["h"] for x in cs]
    lo = [x["l"] for x in cs]
    return (ema(cl, cfg["fast"]), ema(cl, cfg["slow"]),
            rsi(cl, cfg["rsi"]), atr(hi, lo, cl, cfg["atr"]))


def min_bars(cfg):
    return max(cfg["slow"], cfg["rsi"], cfg["atr"]) + 2


def raw_signals(cs, cfg):
    """Every bar where the entry rule fires, ignoring time-of-day filters."""
    f, s, r, a = indicators(cs, cfg)
    out = []
    for i in range(min_bars(cfg), len(cs)):
        if f[i] > s[i] and r[i - 1] < cfg["buy"] and r[i] >= cfg["buy"]:
            out.append((i, 1))
        elif f[i] < s[i] and r[i - 1] > cfg["sell"] and r[i] <= cfg["sell"]:
            out.append((i, -1))
    return out


# ------------------------------------------------------------------ analysis
def utc(ms):
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)


def analyse(cs, cfg, now_ms):
    """Return (signal or None, one-line status for the log)."""
    tf_ms = TF_MIN[cfg["tf"]] * 60000
    cs = [x for x in cs if x["t"] + tf_ms <= now_ms]  # closed candles only
    if len(cs) <= min_bars(cfg):
        return None, "Not enough candles (%d)." % len(cs)
    f, s, r, a = indicators(cs, cfg)
    L = len(cs) - 1
    last = cs[L]
    closed_at = last["t"] + tf_ms
    trend = "up" if f[L] > s[L] else "down"
    status = "Last closed bar %s UTC, close %.2f, trend %s, RSI %.1f, ATR %.2f." % (
        utc(closed_at).strftime("%Y-%m-%d %H:%M"), last["c"], trend, r[L], a[L])

    buy = f[L] > s[L] and r[L - 1] < cfg["buy"] and r[L] >= cfg["buy"]
    sell = f[L] < s[L] and r[L - 1] > cfg["sell"] and r[L] <= cfg["sell"]
    if not (buy or sell):
        return None, status + " No setup."
    if now_ms - closed_at > tf_ms * 1.5:
        return None, status + " Setup is stale (market closed or feed delayed), skipped."
    nxt = utc(closed_at)
    if nxt.weekday() >= 5 or not (cfg["sh"] <= nxt.hour < cfg["eh"]):
        return None, status + " Setup outside the trading window, skipped."

    d = 1 if buy else -1
    entry = last["c"] + (cfg["spread"] if d == 1 else 0)
    dist = a[L] * cfg["slm"]
    lots = int((cfg["balance"] * cfg["risk"] / 100.0) / (dist * cfg["contract"]) / 0.01 + 1e-9) / 100.0
    return {
        "dir": d,
        "entry": entry,
        "sl": entry - d * dist,
        "tp": entry + d * dist * cfg["rr"],
        "lots": lots,
        "closed_at": closed_at,
    }, status + " SETUP FOUND."


def format_message(sig, cfg):
    side = "BUY" if sig["dir"] == 1 else "SELL"
    icon = "\U0001F7E2" if sig["dir"] == 1 else "\U0001F534"
    lots = ("%.2f" % sig["lots"]) if sig["lots"] >= 0.01 else "below 0.01 (skip)"
    return (
        "%s %s XAUUSD (%s)\n"
        "Entry: about %.2f\n"
        "Stop loss: %.2f\n"
        "Take profit: %.2f\n"
        "Suggested lots: %s (%.1f%% of $%s)\n"
        "Candle closed: %s UTC\n\n"
        "Paper alert only. Place the trade yourself if you agree. Not financial advice."
        % (icon, side, cfg["tf"], sig["entry"], sig["sl"], sig["tp"], lots,
           cfg["risk"], format(cfg["balance"], ",.0f"),
           utc(sig["closed_at"]).strftime("%Y-%m-%d %H:%M"))
    )


# ------------------------------------------------------------------- network
def fetch_candles(key, cfg):
    q = urllib.parse.urlencode({
        "symbol": "XAU/USD", "interval": cfg["tf"], "outputsize": 1000,
        "order": "ASC", "timezone": "UTC", "apikey": key,
    })
    req = urllib.request.Request("https://api.twelvedata.com/time_series?" + q,
                                 headers={"User-Agent": "xau-signal-bot/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if data.get("status") == "error" or "values" not in data:
        raise RuntimeError("Twelve Data error: %s" % data.get("message", data))
    out = []
    for v in data["values"]:
        t = datetime.strptime(v["datetime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        out.append({"t": int(t.timestamp() * 1000), "o": float(v["open"]),
                    "h": float(v["high"]), "l": float(v["low"]), "c": float(v["close"])})
    return out


def send_telegram(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat:
        print("Telegram is not configured (missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID).")
        return False
    body = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode("utf-8")
    req = urllib.request.Request("https://api.telegram.org/bot%s/sendMessage" % token,
                                 data=body, headers={"User-Agent": "xau-signal-bot/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            ok = json.loads(resp.read().decode("utf-8")).get("ok", False)
    except Exception as exc:  # never print the URL: it contains the token
        print("Telegram send failed: %s" % type(exc).__name__)
        return False
    print("Telegram message sent." if ok else "Telegram rejected the message.")
    return bool(ok)


def main():
    cfg = config()
    if "--test" in sys.argv:
        return 0 if send_telegram("Test message from your XAUUSD signal bot. Telegram is working.") else 1
    key = os.environ.get("TWELVE_DATA_KEY", "").strip()
    if not key:
        print("Missing TWELVE_DATA_KEY secret.")
        return 1
    try:
        cs = fetch_candles(key, cfg)
    except Exception as exc:
        print("Could not load candles: %s" % exc)
        return 1
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    sig, status = analyse(cs, cfg, now_ms)
    print(status)
    if sig is None:
        return 0
    msg = format_message(sig, cfg)
    print(msg)
    return 0 if send_telegram(msg) else 1


if __name__ == "__main__":
    sys.exit(main())
