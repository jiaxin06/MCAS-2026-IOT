"""把通知真的送出去。目前支援 Telegram（免費、不用申請簡訊門號）。

設定（.env）：
    TELEGRAM_BOT_TOKEN=123456:ABC...   # 跟 @BotFather 說 /newbot 拿到
    TELEGRAM_CHAT_ID=987654321         # 先傳一句話給你的機器人，再跑下面的指令查

查 chat id：
    ./venv/bin/python -m smartlocker.notify
"""
import json
import sys
import urllib.parse
import urllib.request

from .config import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID


def telegram_ready():
    return bool(TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID)


def _call(method, params=None, timeout=8):
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/{method}"
    data = urllib.parse.urlencode(params).encode() if params else None
    with urllib.request.urlopen(url, data=data, timeout=timeout) as r:
        out = json.loads(r.read().decode())
    if not out.get("ok"):
        raise RuntimeError(out.get("description", "Telegram 回傳失敗"))
    return out["result"]


def send_telegram(text):
    """送出一則訊息；成功回傳 None，失敗回傳錯誤原因（不丟例外，避免卡住取物櫃）。"""
    try:
        _call("sendMessage", {"chat_id": TELEGRAM_CHAT_ID, "text": text})
        return None
    except Exception as e:
        return f"{type(e).__name__}: {str(e)[:120]}"


if __name__ == "__main__":
    if not TELEGRAM_BOT_TOKEN:
        sys.exit("請先在 .env 填 TELEGRAM_BOT_TOKEN")
    chats = {}
    for u in _call("getUpdates"):
        m = u.get("message") or u.get("channel_post") or {}
        c = m.get("chat")
        if c:
            chats[c["id"]] = c.get("title") or c.get("first_name") or c.get("username") or ""
    if not chats:
        print("還沒收到訊息：請先在 Telegram 打開你的機器人，傳一句話給它，再跑一次。")
    for cid, name in chats.items():
        print(f"TELEGRAM_CHAT_ID={cid}    # {name}")
