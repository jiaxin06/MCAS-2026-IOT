"""取物櫃的大腦：資料儲存 (SQLite) + 狀態機。

狀態：
  idle      待機，螢幕關閉省電
  awake     超音波偵測到有人靠近，等待手寫取件碼（或外送員代碼）
  unlocked  開鎖中（倒數後自動上鎖）。opened_for 說明是誰開的：pickup 取件 / deposit 寄放 / admin 管理員
  lockout   連續錯太多次，暫時鎖定

寄放流程（外送員）：
  手寫外送員代碼 + 填收件人 → 開門放包裹 → 關門上鎖的那一刻
  → 系統自動產生一次性取件碼 → 傳（模擬）簡訊給收件人
"""
import random
import re
import sqlite3
import threading
import time
from collections import deque

from . import notify as delivery
from .config import COURIER_CODE, DATA_DIR, settings


def mask_phone(phone):
    """0912345678 → 0912***678（給外送員看的畫面不要露出完整電話）"""
    return phone[:4] + "***" + phone[-3:] if len(phone) >= 8 else phone


def clean_phone(phone):
    p = re.sub(r"\D", "", str(phone or ""))
    if p and not 8 <= len(p) <= 15:
        raise ValueError("電話號碼格式不對（例如 0912345678）")
    return p


def fmt_wait(sec):
    sec = max(0, int(sec))
    if sec < 60:
        return f"{sec} 秒"
    if sec < 3600:
        return f"{sec // 60} 分鐘"
    return f"{sec // 3600} 小時 {sec % 3600 // 60} 分"


class Store:
    def __init__(self, path=None):
        self._db = sqlite3.connect(path or f"{DATA_DIR}/locker.db", check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript("""
            CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, ts REAL, type TEXT, detail TEXT);
            CREATE TABLE IF NOT EXISTS codes(code TEXT PRIMARY KEY, label TEXT, created REAL, used REAL);
            CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY, ts REAL, code TEXT, name TEXT,
                                                     phone TEXT, message TEXT, kind TEXT);
            CREATE TABLE IF NOT EXISTS samples(id INTEGER PRIMARY KEY, ts REAL, label INTEGER, pixels BLOB);
            CREATE TABLE IF NOT EXISTS couriers(code TEXT PRIMARY KEY, name TEXT, created REAL);
            DROP TABLE IF EXISTS sensor_log;
            """)
            # 舊版資料庫沒有這些欄位就補上
            #   codes.phone=收件人電話、codes.source=誰建立的(admin/courier/ai)、codes.courier=哪位外送員放的
            #   notifications.delivered=實際送到哪裡（空白=只有模擬、telegram=已推播、或失敗原因）
            for table, cols in (("codes", ("phone", "source", "courier")), ("notifications", ("delivered",))):
                have = {r["name"] for r in self._db.execute(f"PRAGMA table_info({table})")}
                for col in cols:
                    if col not in have:
                        self._db.execute(f"ALTER TABLE {table} ADD COLUMN {col} TEXT DEFAULT ''")
            # 第一次啟動：用 .env 的 COURIER_CODE 建一位預設外送員
            if not self._db.execute("SELECT 1 FROM couriers LIMIT 1").fetchone():
                self._db.execute("INSERT INTO couriers VALUES(?,?,?)", (COURIER_CODE, "預設外送員", time.time()))
            self._db.commit()

    def _q(self, sql, args=(), commit=False):
        with self._lock:
            cur = self._db.execute(sql, args)
            rows = cur.fetchall()
            if commit:
                self._db.commit()
            return rows, cur

    # ---- 事件紀錄
    def log(self, type_, detail=""):
        self._q("INSERT INTO events(ts,type,detail) VALUES(?,?,?)", (time.time(), type_, detail), True)

    def events(self, limit=50, type_=None, after_id=0):
        sql, args = "SELECT * FROM events WHERE id>?", [after_id]
        if type_:
            sql += " AND type=?"
            args.append(type_)
        rows, _ = self._q(sql + " ORDER BY id DESC LIMIT ?", args + [int(limit)])
        return [dict(r) for r in rows]

    def event_counts(self, since):
        rows, _ = self._q("SELECT type, COUNT(*) n FROM events WHERE ts>=? GROUP BY type", (since,))
        return {r["type"]: r["n"] for r in rows}

    # ---- 取件碼（一次性）
    def _free_code(self):
        """挑一組沒被「待取的取件碼」也沒被「外送員」用掉的 4 位數。"""
        taken = {c["code"] for c in self.codes()} | {c["code"] for c in self.couriers()}
        while True:
            code = f"{random.randint(0, 9999):04d}"
            if code not in taken:
                return code

    def new_code(self, label="", phone="", source="admin", courier=""):
        code = self._free_code()
        self._q("INSERT OR REPLACE INTO codes(code,label,created,used,phone,source,courier) VALUES(?,?,?,NULL,?,?,?)",
                (code, label[:40], time.time(), phone, source, courier), True)
        return code

    def codes(self, include_used=False):
        sql = "SELECT * FROM codes" + ("" if include_used else " WHERE used IS NULL") + " ORDER BY created DESC LIMIT 50"
        out = []
        for r in self._q(sql)[0]:
            c = dict(r)
            c["age_h"] = round((time.time() - c["created"]) / 3600, 1)
            c["overdue"] = c["used"] is None and c["age_h"] > settings["pickup_hours"]
            out.append(c)
        return out

    def get_code(self, code):
        rows, _ = self._q("SELECT * FROM codes WHERE code=? AND used IS NULL", (code,))
        return dict(rows[0]) if rows else None

    def use_code(self, code):
        """取件碼正確就作廢並回傳那一列（含收件人、建立時間），錯誤回傳 None。"""
        row = self.get_code(code)
        if row:
            self._q("UPDATE codes SET used=? WHERE code=?", (time.time(), code), True)
        return row

    def delete_code(self, code):
        return self._q("DELETE FROM codes WHERE code=? AND used IS NULL", (code,), True)[1].rowcount > 0

    def pending_count(self):
        return self._q("SELECT COUNT(*) n FROM codes WHERE used IS NULL")[0][0]["n"]

    # ---- 外送員（每人一組 4 位數代碼，寄放時手寫）
    def couriers(self):
        rows, _ = self._q("SELECT * FROM couriers ORDER BY created")
        return [dict(r) for r in rows]

    def courier_by_code(self, code):
        rows, _ = self._q("SELECT * FROM couriers WHERE code=?", (code,))
        return dict(rows[0]) if rows else None

    def add_courier(self, name):
        name = (name or "").strip()[:20]
        if not name:
            raise ValueError("請填外送員名字")
        code = self._free_code()
        self._q("INSERT INTO couriers VALUES(?,?,?)", (code, name, time.time()), True)
        return code

    def delete_courier(self, code):
        return self._q("DELETE FROM couriers WHERE code=?", (code,), True)[1].rowcount > 0

    # ---- 通知：一律存進資料庫（儀表板、模擬手機看得到）；有設定 Telegram 就同時推播
    def notify(self, code, name, phone, message, kind="code"):
        _, cur = self._q("INSERT INTO notifications(ts,code,name,phone,message,kind) VALUES(?,?,?,?,?,?)",
                         (time.time(), code, name, phone, message, kind), True)
        if delivery.telegram_ready():
            nid = cur.lastrowid
            text = f"📦 給 {name or '收件人'}（{mask_phone(phone)}）\n{message}"

            def send():
                err = delivery.send_telegram(text)
                self._q("UPDATE notifications SET delivered=? WHERE id=?",
                        ("telegram" if err is None else "telegram 失敗：" + err, nid), True)
                if err:
                    self.log("notify_fail", f"Telegram 推播失敗：{err}")
            threading.Thread(target=send, daemon=True).start()

    def notifications(self, limit=30):
        rows, _ = self._q("SELECT * FROM notifications ORDER BY id DESC LIMIT ?", (int(limit),))
        return [dict(r) for r in rows]

    def inbox(self, phone, days=7, limit=20):
        """模擬收件人手機：只回傳「這支電話」最近幾天收到的簡訊，還附上取件碼是不是已經被用掉。"""
        rows, _ = self._q("""SELECT n.ts, n.message, n.code, n.kind, c.used FROM notifications n
                             LEFT JOIN codes c ON c.code = n.code AND c.created <= n.ts
                             WHERE n.phone=? AND n.ts>=? ORDER BY n.id DESC LIMIT ?""",
                          (phone, time.time() - days * 86400, int(limit)))
        return [{"ts": r["ts"], "message": r["message"], "code": r["code"], "kind": r["kind"],
                 "picked_up": r["used"] is not None} for r in rows]

    # ---- 統計（儀表板與 AI 助理共用）
    def stats(self, minutes=1440):
        since = time.time() - minutes * 60
        ev = self.event_counts(since)
        rows, _ = self._q("SELECT created, used FROM codes WHERE used>=?", (since,))
        waits = [r["used"] - r["created"] for r in rows]
        hours = {}
        for r in self._q("SELECT ts FROM events WHERE ts>=? AND type IN ('pickup','deposit')", (since,))[0]:
            h = time.localtime(r["ts"]).tm_hour
            hours[h] = hours.get(h, 0) + 1
        pend = self.codes()
        attempts = ev.get("pickup", 0) + ev.get("fail", 0) + ev.get("low_conf", 0)
        return {
            "minutes": minutes,
            "deposits": ev.get("deposit", 0),
            "pickups": len(waits),
            "fails": ev.get("fail", 0),
            "lockouts": ev.get("lockout", 0),
            "low_conf": ev.get("low_conf", 0),
            "low_conf_rate": round(ev.get("low_conf", 0) / attempts, 2) if attempts else None,
            "avg_wait_min": round(sum(waits) / len(waits) / 60, 1) if waits else None,
            "pending": len(pend),
            "overdue": sum(c["overdue"] for c in pend),
            "busy_hours": dict(sorted(hours.items())),
            "event_counts": ev,
        }

    # ---- 使用者自己蒐集的手寫樣本（微調用）
    def add_sample(self, label, pixels: bytes):
        self._q("INSERT INTO samples(ts,label,pixels) VALUES(?,?,?)", (time.time(), int(label), pixels), True)

    def sample_counts(self):
        rows, _ = self._q("SELECT label, COUNT(*) n FROM samples GROUP BY label")
        c = [0] * 10
        for r in rows:
            c[r["label"]] = r["n"]
        return c

    def recent_samples(self, limit=30):
        rows, _ = self._q("SELECT id,label,pixels FROM samples ORDER BY id DESC LIMIT ?", (limit,))
        return [{"id": r["id"], "label": r["label"], "pixels": list(r["pixels"])} for r in rows]

    def delete_sample(self, sid=None):
        if sid is None:
            self._q("DELETE FROM samples", commit=True)
        else:
            self._q("DELETE FROM samples WHERE id=?", (sid,), True)


class Locker:
    def __init__(self, hw, store):
        self.hw, self.store = hw, store
        self.state = "idle"
        self.opened_for = ""        # unlocked 時：pickup / deposit / admin
        self.fails = 0
        self.until = 0.0            # unlocked / lockout 的結束時間
        self.entry = ""             # 最近一次辨識到的數字（顯示在七段顯示器）
        self.flash = ("", 0.0)      # 暫時顯示的文字，例如 Err（這段時間 LED 快閃）
        self.presence = False
        self.last_attempt = 0.0
        self.deposit_for = None     # 寄放中：{'name','phone','courier'}，關門時才產生取件碼
        self.notice = {"ts": 0, "text": ""}   # 給取件頁顯示的最新通知（例如「已通知收件人」）
        self.history = deque(maxlen=900)      # 每秒一筆，保留 15 分鐘給折線圖
        self._near = 0
        self._far_since = None
        self._lock = threading.RLock()
        self._tick_n = 0
        threading.Thread(target=self._loop, daemon=True).start()

    # ------------------------------------------------------------ 主迴圈 (5 Hz)
    def _loop(self):
        while True:
            try:
                with self._lock:
                    self._tick()
            except Exception as e:  # 主迴圈不能死
                print("locker tick error:", e)
            time.sleep(0.2)

    def _set_state(self, s):
        self.state = s

    def _tick(self):
        now = time.time()
        d = self.hw.readings["distance"]
        self._tick_n += 1

        # --- 有沒有人：連續 2 次小於門檻才算靠近，離開 3 秒才算走掉（避免抖動）
        near = d is not None and d < settings["wake_distance_cm"]
        self._near = self._near + 1 if near else 0
        if near:
            self._far_since = None
        elif self._far_since is None:
            self._far_since = now
        self.presence = self._near >= 2 or (self.presence and (self._far_since is None or now - self._far_since < 3))

        # --- 狀態轉移
        if self.state == "idle" and self.presence:
            self._set_state("awake")
            self.entry = ""
            self._beep("wake")
            self.store.log("wake", f"有人靠近（{d} cm）")
        elif self.state == "awake" and not self.presence and settings["require_presence"]:
            self._set_state("idle")
        elif self.state == "unlocked" and now >= self.until:
            self._lock_door()
        elif self.state == "lockout" and now >= self.until:
            self._set_state("awake" if self.presence else "idle")
            self.fails, self.entry = 0, ""
            self.store.log("lockout_end", "鎖定解除")
        if self.fails and self.state in ("idle", "awake") and now - self.last_attempt > 120:
            self.fails = 0

        self._render(now)

        # --- 每秒存一筆給折線圖
        if self._tick_n % 5 == 0:
            self.history.append({"ts": round(now, 1), "distance": d})

    def _render(self, now=None):
        """依照目前狀態更新 LED 與七段顯示器（狀態一變就立刻呼叫，不用等下一輪）。

        只有一顆綠色 LED，用「亮法」區分：
          恆亮 = 開鎖中　　快閃 = 輸入錯誤（1.5 秒）　　慢閃 = 鎖定中　　熄滅 = 待機／等待輸入
        搭配七段顯示器（OPEN / Err / L 倒數）和蜂鳴器不同的聲音，一顆燈也不會搞混。
        """
        now = now or time.time()
        n = self._tick_n
        if self.state == "unlocked":
            self.hw.led(True, "on")
        elif self.flash[1] > now:
            self.hw.led(n % 2 == 0, "fast")              # 0.2 秒亮 / 0.2 秒暗
        elif self.state == "lockout":
            self.hw.led((n // 3) % 2 == 0, "slow")       # 0.6 秒亮 / 0.6 秒暗
        else:
            self.hw.led(False, "off")

        if self.flash[1] > now:
            self.hw.display(self.flash[0])
        elif self.state == "lockout":
            self.hw.display(f"L{int(self.until - now) + 1:>3}")
        elif self.state == "unlocked":
            self.hw.display("OPEN")
        elif self.state == "awake":
            self.hw.display(self.entry.ljust(4, "-") if self.entry else "----")
        else:
            self.hw.display("    ")

    def _beep(self, name):
        if settings["buzzer_enabled"]:
            self.hw.beep(name)

    # ------------------------------------------------------------ 開門 / 關門
    def _open(self, seconds, why):
        self._set_state("unlocked")
        self.opened_for = why
        self.until = time.time() + seconds
        self._beep("success")

    def _lock_door(self, who="自動"):
        """上鎖。如果剛剛是外送員寄放，就在這一刻產生取件碼並通知收件人。"""
        self._set_state("awake" if self.presence else "idle")
        self.entry = ""
        self._beep("lock")
        self.store.log("lock", f"{who}上鎖")
        if self.deposit_for:
            r, self.deposit_for = self.deposit_for, None
            self.create_code(r["name"], r["phone"], source="courier", courier=r["courier"])
            self.store.log("deposit", f"{r['courier']} 把 {r['name']} 的包裹放入櫃中" +
                           (f"，取件碼已傳簡訊到 {mask_phone(r['phone'])}" if r["phone"] else ""))
            self.notice = {"ts": time.time(), "text": f"已上鎖，取件碼已通知 {r['name']}" +
                           (f"（{mask_phone(r['phone'])}）" if r["phone"] else "")}
        self.opened_for = ""

    def close_now(self):
        """取件頁的「我好了，關門」按鈕：不用等倒數。"""
        with self._lock:
            if self.state == "unlocked":
                self._lock_door("手動")
                self._render()
            return self.snapshot()

    def create_code(self, name="", phone="", source="admin", notify=True, courier=""):
        """產生一次性取件碼；有電話就順便傳（模擬）簡訊給收件人。"""
        phone = clean_phone(phone)
        code = self.store.new_code(name, phone, source, courier)
        who = {"admin": "管理員", "courier": "外送員寄放", "ai": "AI 助理"}.get(source, source)
        self.store.log("code_new", f"{who}建立取件碼 {code}" + (f"（{name}）" if name else ""))
        if notify and phone:
            msg = (f"【智取櫃】{name + ' ' if name else ''}您好，您的包裹已放進智取櫃，取件碼 {code}。"
                   f"請在 {settings['pickup_hours']} 小時內到櫃前手寫取件碼取件。")
            self.store.notify(code, name, phone, msg, "code")
            self.store.log("notify", f"簡訊通知 {name or mask_phone(phone)}（{mask_phone(phone)}）")
        return code

    # ------------------------------------------------------------ 手寫輸入的共同檢查
    def _check_input(self, digits, now):
        """lockout / 沒人 / 位數不對 / 信心不足 → 回傳錯誤訊息；都沒問題回傳 None。"""
        if self.state == "lockout":
            return {"ok": False, "reason": "lockout", "remaining": int(self.until - now) + 1,
                    "message": f"系統鎖定中，請 {int(self.until - now) + 1} 秒後再試"}
        if self.state == "unlocked":
            return {"ok": False, "reason": "already_open", "message": "櫃門已經開著囉"}
        if self.state == "idle" and settings["require_presence"]:
            return {"ok": False, "reason": "no_presence", "message": "請先站到取物櫃前面（超音波沒偵測到人）"}
        if len(digits) != 4:
            return {"ok": False, "reason": "length",
                    "message": f"我看到 {len(digits)} 個數字，請寫 4 個數字再試一次"}
        thr = settings["conf_threshold"]
        low = [i for i, d in enumerate(digits) if d["conf"] < thr]
        self.entry = "".join(str(d["digit"]) for d in digits)
        if low:
            pos = "、".join(str(i + 1) for i in low)
            confs = "、".join(f"{digits[i]['digit']}:{digits[i]['conf']:.0%}" for i in low)
            self.store.log("low_conf", f"第 {pos} 個數字信心不足（{confs}）")
            return {"ok": False, "reason": "low_conf", "low": low, "code": self.entry,
                    "message": f"第 {pos} 個數字我不太確定，請寫清楚一點再試（不算錯誤次數）"}
        return None

    def _wrong(self, code, now, what):
        """輸入錯誤：記次數，錯太多就鎖定。取件碼和外送員代碼共用同一個計數，防止亂猜。"""
        self.fails += 1
        left = settings["max_fails"] - self.fails
        self.store.log("fail", f"輸入 {code}，{what}錯誤（第 {self.fails} 次）")
        if left <= 0:
            self._set_state("lockout")
            self.until = now + settings["lockout_seconds"]
            self._beep("alarm")
            self.store.log("lockout", f"連續錯誤 {self.fails} 次，鎖定 {settings['lockout_seconds']} 秒")
            return {"ok": False, "reason": "lockout", "code": code, "remaining": settings["lockout_seconds"],
                    "message": f"錯誤次數過多，鎖定 {settings['lockout_seconds']} 秒"}
        self.flash = ("Err ", now + 1.5)
        self._beep("fail")
        return {"ok": False, "reason": "wrong", "code": code, "left": left,
                "message": f"{what} {code} 不正確，還可以再試 {left} 次"}

    # ------------------------------------------------------------ 取件
    def submit(self, digits):
        """digits: [{'digit': int, 'conf': float}, ...]（由左到右）。回傳結果給網頁顯示。"""
        with self._lock:
            try:
                return self._submit(digits)
            finally:
                self._render()

    def _submit(self, digits):
        now = time.time()
        err = self._check_input(digits, now)
        if err:
            return err
        code = self.entry
        self.last_attempt = now
        if self.store.courier_by_code(code):
            return {"ok": False, "reason": "courier", "code": code,
                    "message": "這是外送員代碼，要寄放包裹請切到上方的「寄放包裹」"}
        row = self.store.use_code(code)
        if row is None:
            return self._wrong(code, now, "取件碼")
        self.fails = 0
        name = row["label"] or ""
        self._open(settings["open_seconds"], "pickup")
        self.store.log("pickup", f"取件碼 {code} 正確" + (f"（{name}）" if name else "") +
                       f"，包裹放了 {fmt_wait(now - row['created'])}")
        return {"ok": True, "code": code, "label": name, "seconds": settings["open_seconds"],
                "message": f"{name + '，' if name else ''}開鎖成功，請取件！"}

    # ------------------------------------------------------------ 寄放（外送員）
    def deposit(self, digits, name, phone):
        with self._lock:
            try:
                return self._deposit(digits, name, phone)
            finally:
                self._render()

    def _deposit(self, digits, name, phone):
        now = time.time()
        name = (name or "").strip()[:20]
        if not name:
            return {"ok": False, "reason": "form", "message": "請先填收件人姓名"}
        try:
            phone = clean_phone(phone)
        except ValueError as e:
            return {"ok": False, "reason": "form", "message": str(e)}
        if not phone:
            return {"ok": False, "reason": "form", "message": "請填收件人電話，系統才能把取件碼傳給他"}
        err = self._check_input(digits, now)
        if err:
            return err
        code = self.entry
        self.last_attempt = now
        courier = self.store.courier_by_code(code)
        if courier is None:
            return self._wrong(code, now, "外送員代碼")
        self.fails = 0
        self.deposit_for = {"name": name, "phone": phone, "courier": courier["name"]}
        self._open(settings["open_seconds"], "deposit")
        self.store.log("unlock", f"外送員 {courier['name']} 開門寄放（收件人 {name}）")
        return {"ok": True, "seconds": settings["open_seconds"], "name": name, "phone": mask_phone(phone),
                "courier": courier["name"],
                "message": f"{courier['name']} 您好，門開了！請把 {name} 的包裹放進去，關門後系統會自動傳取件碼給收件人"}

    # ------------------------------------------------------------ 管理操作
    def admin_unlock(self, seconds=None, who="管理員"):
        with self._lock:
            self.fails = 0
            self._open(seconds or settings["open_seconds"], "admin")
            self.store.log("unlock", f"{who}手動開鎖")
            self._render()

    def admin_reset(self, who="管理員"):
        with self._lock:
            if self.state == "unlocked":
                self._lock_door(who)
            self.fails, self.entry, self.until = 0, "", 0
            self._set_state("idle")
            self.store.log("reset", f"{who}重設系統狀態")
            self._render()

    def snapshot(self):
        now = time.time()
        return {
            "state": self.state, "opened_for": self.opened_for, "presence": self.presence, "fails": self.fails,
            "remaining": max(0, round(self.until - now, 1)) if self.state in ("unlocked", "lockout") else 0,
            "entry": self.entry, "pending": self.store.pending_count(),
            "notice": self.notice if now - self.notice["ts"] < 15 else None,
            "sensors": {"distance": self.hw.readings["distance"]},
            "source": self.hw.source, "sim": self.hw.sim, "twin": self.hw.twin,
            "settings": settings.all(), "hw_errors": self.hw.errors[-3:], "ts": round(now, 2),
        }
