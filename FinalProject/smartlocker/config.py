"""集中管理腳位、路徑與可調參數。腳位可用 .env 覆寫。"""
import json
import os
import threading

from dotenv import load_dotenv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
load_dotenv(os.path.join(ROOT, ".env"))

DATA_DIR = os.path.join(ROOT, "data")
MODEL_DIR = os.path.join(ROOT, "models")
os.makedirs(DATA_DIR, exist_ok=True)


def _int(name, default):
    return int(os.getenv(name, default))


# ---- 硬體模式：sim=全部模擬（預設，不碰 GPIO）；auto=接了就用實體，超音波沒回應就自動改模擬
HW_MODE = os.getenv("HW_MODE", "sim").lower()

# ---- 腳位（BCM 編號），預設沿用課堂 Lab 的接法
PINS = {
    "led": _int("PIN_LED", _int("PIN_LED_GREEN", 18)),   # Lab3 LED（只有一顆綠燈，用閃法區分狀態）
    "buzzer": _int("PIN_BUZZER", 12),         # 無源蜂鳴器（PWM）
    "tm_clk": _int("PIN_TM_CLK", 23),         # Lab3 七段顯示器
    "tm_dio": _int("PIN_TM_DIO", 24),
    "trig": _int("PIN_TRIG", 5),              # Lab4 HC-SR04
    "echo": _int("PIN_ECHO", 6),
}

ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "1234")
SECRET_KEY = os.getenv("SECRET_KEY", "smartlocker-dev-key")
# 外送員代碼：每位外送員各自一組，在儀表板新增／停用。
# 這裡的值只是「第一次啟動時」幫你建立的預設外送員，之後以資料庫為準。
COURIER_CODE = os.getenv("COURIER_CODE", "2468")

# ---- 通知收件人
# PHONE_SIM=1：開放 /phone「模擬收件人手機」頁，輸入電話就能看到傳給這支電話的簡訊（Demo／測試用，正式上線請關掉）
PHONE_SIM = os.getenv("PHONE_SIM", "1") == "1"
# Telegram：兩個都填，每則通知會同時推播到這個聊天室（Demo 時用自己的手機收）
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "")

# ---- LLM（OpenAI 相容介面：Groq 雲端，或樹莓派上的 Ollama 本地模型）
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.groq.com/openai/v1")
LLM_API_KEY = os.getenv("LLM_API_KEY") or os.getenv("GROQ_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL") or os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")

# ---- 可在網頁上即時調整的參數：(預設值, 最小, 最大, 說明)
SETTING_SPECS = {
    "conf_threshold": (0.80, 0.30, 0.99, "辨識信心門檻，低於這個值就請使用者重寫"),
    "wake_distance_cm": (50, 10, 200, "超音波小於這個距離就視為有人靠近"),
    "pickup_hours": (48, 1, 168, "取件期限（小時），超過就算逾期、可以提醒收件人"),
    "open_seconds": (8, 3, 60, "開鎖後維持幾秒自動上鎖"),
    "max_fails": (3, 1, 10, "連續輸入錯誤幾次後鎖定"),
    "lockout_seconds": (30, 5, 600, "鎖定持續秒數"),
    "require_presence": (1, 0, 1, "是否必須有人站在櫃前才能輸入（1=是）"),
    "buzzer_enabled": (1, 0, 1, "蜂鳴器開關（1=開）"),
}
INT_SETTINGS = {"wake_distance_cm", "pickup_hours", "open_seconds", "max_fails", "lockout_seconds",
                "require_presence", "buzzer_enabled"}


class Settings:
    """執行期參數，存成 data/settings.json，重開機後仍保留。"""

    def __init__(self):
        self._path = os.path.join(DATA_DIR, "settings.json")
        self._lock = threading.Lock()
        self._v = {k: s[0] for k, s in SETTING_SPECS.items()}
        try:
            with open(self._path) as f:
                for k, v in json.load(f).items():
                    if k in self._v:
                        self._v[k] = v
        except (OSError, ValueError):
            pass

    def __getitem__(self, k):
        return self._v[k]

    def all(self):
        return dict(self._v)

    def set(self, name, value):
        """回傳實際寫入的值；名稱錯誤或格式不對會丟 ValueError。"""
        if name not in SETTING_SPECS:
            raise ValueError(f"沒有這個參數：{name}")
        _, lo, hi, _ = SETTING_SPECS[name]
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{name} 需要數字")
        v = min(max(v, lo), hi)
        v = int(round(v)) if name in INT_SETTINGS else round(v, 2)
        with self._lock:
            self._v[name] = v
            with open(self._path, "w") as f:
                json.dump(self._v, f, indent=1)
        return v


settings = Settings()

# BCM 編號 → 排針上的實體 pin 編號（儀表板接線表用）
BCM_TO_PIN = {2: 3, 3: 5, 4: 7, 17: 11, 27: 13, 22: 15, 10: 19, 9: 21, 11: 23, 5: 29, 6: 31, 13: 33, 19: 35,
              26: 37, 14: 8, 15: 10, 18: 12, 23: 16, 24: 18, 25: 22, 8: 24, 7: 26, 12: 32, 16: 36, 20: 38, 21: 40}
