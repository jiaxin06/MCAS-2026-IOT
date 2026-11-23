"""智取櫃 SmartLocker — Flask 主程式

    python app.py            # http://<樹莓派IP>:3000

頁面：
    /            取件頁（手機開，手寫取件碼；外送員切到「寄放包裹」）
    /lab         AI 模型實驗室（互動展示：即時辨識、特徵圖、參數調整、微調）
    /dashboard   管理儀表板（數位分身、待取包裹、外送員、簡訊通知、AI 助理）
    /phone       模擬收件人手機（輸入電話看收到的簡訊；PHONE_SIM=0 可關閉）
"""
import atexit
import json
import os
import subprocess
import sys
import threading
import time
from functools import wraps

from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from flask_sock import Sock

from smartlocker import vision
from smartlocker.agent import Agent
from smartlocker.config import (ADMIN_PASSWORD, BCM_TO_PIN, HW_MODE, MODEL_DIR, PHONE_SIM, PINS, ROOT, SECRET_KEY,
                                SETTING_SPECS, settings)
from smartlocker.locker import clean_phone
from smartlocker.notify import telegram_ready
from smartlocker.hardware import Hardware
from smartlocker.locker import Locker, Store

app = Flask(__name__)
app.secret_key = SECRET_KEY
app.config["MAX_CONTENT_LENGTH"] = 4 * 1024 * 1024
sock = Sock(app)

hw = Hardware()
store = Store()
locker = Locker(hw, store)
model = vision.DigitModel()
agent = Agent(locker)
atexit.register(hw.close)

finetune = {"running": False, "log": [], "started": 0}


def is_admin():
    return session.get("admin") is True


def admin_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not is_admin():
            if request.path.startswith("/api/"):
                return jsonify({"error": "需要管理員登入"}), 401
            return redirect(url_for("login", next=request.path))
        return view(*a, **kw)
    return wrapped


@app.errorhandler(ValueError)
@app.errorhandler(RuntimeError)
def bad_request(e):
    return jsonify({"error": str(e)}), 400


# ---------------------------------------------------------------- 頁面
@app.context_processor
def inject():
    return {"admin": is_admin(), "hw_mode": HW_MODE, "phone_sim": PHONE_SIM}


@app.route("/")
def pickup_page():
    return render_template("pickup.html", page="pickup")


@app.route("/lab")
def lab_page():
    return render_template("lab.html", page="lab")


@app.route("/dashboard")
@admin_required
def dashboard_page():
    return render_template("dashboard.html", page="dashboard", specs=SETTING_SPECS, pins=PINS, phys=BCM_TO_PIN,
                           agent=agent.info(), telegram=telegram_ready(), phone_sim=PHONE_SIM)


@app.route("/phone")
def phone_page():
    if not PHONE_SIM:
        return "模擬手機頁已關閉（PHONE_SIM=0）", 404
    return render_template("phone.html", page="phone")


@app.get("/api/inbox")
def api_inbox():
    """模擬收件人手機：要給完整電話號碼才看得到，只回傳傳給這支電話的簡訊。"""
    if not PHONE_SIM:
        return jsonify({"error": "模擬手機頁已關閉"}), 404
    phone = clean_phone(request.args.get("phone", ""))
    if not phone:
        raise ValueError("請輸入手機號碼")
    return jsonify(store.inbox(phone))


@app.route("/login", methods=["GET", "POST"])
def login():
    msg = ""
    if request.method == "POST":
        if request.form.get("password", "") == ADMIN_PASSWORD:
            session["admin"] = True
            nxt = request.args.get("next", "")
            return redirect(nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("dashboard_page"))
        msg = "密碼不對，再試一次"
        time.sleep(0.5)
    return render_template("login.html", page="login", msg=msg)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("pickup_page"))


# ---------------------------------------------------------------- AI：辨識
@app.post("/api/recognize")
def api_recognize():
    d = request.get_json(force=True)
    return jsonify(vision.recognize(
        model, d["image"], mode=d.get("mode", "code"), prep=d.get("prep", "full"),
        rotate=float(d.get("rotate", 0)), noise=float(d.get("noise", 0)), shift=int(d.get("shift", 0)),
        maps=bool(d.get("maps")), saliency=bool(d.get("saliency"))))


@app.post("/api/pickup")
def api_pickup():
    """取件：辨識手寫的 4 位數 → 交給狀態機判斷要不要開鎖。"""
    rec = vision.recognize(model, request.get_json(force=True)["image"], mode="code")
    result = locker.submit([{"digit": x["digit"], "conf": x["conf"]} for x in rec["digits"]])
    result["digits"] = [{"digit": x["digit"], "conf": x["conf"], "box": x["box"]} for x in rec["digits"]]
    result["size"] = [rec["width"], rec["height"]]
    result["threshold"] = settings["conf_threshold"]
    result["ms"] = rec["total_ms"]
    return jsonify(result)


@app.post("/api/deposit")
def api_deposit():
    """外送員寄放：手寫外送員代碼 + 收件人資料 → 開門；關門時自動產生取件碼並通知收件人。"""
    d = request.get_json(force=True)
    rec = vision.recognize(model, d["image"], mode="code")
    result = locker.deposit([{"digit": x["digit"], "conf": x["conf"]} for x in rec["digits"]],
                            d.get("name", ""), d.get("phone", ""))
    result["digits"] = [{"digit": x["digit"], "conf": x["conf"], "box": x["box"]} for x in rec["digits"]]
    result["threshold"] = settings["conf_threshold"]
    return jsonify(result)


@app.post("/api/close")
def api_close():
    """「我好了，關門」：不用等倒數直接上鎖。"""
    return jsonify(locker.close_now())


@app.get("/api/model")
def api_model():
    model.reload()
    out = {"ready": model.ready, "samples": store.sample_counts(), "finetune": None, "metrics": None}
    for key, name in (("metrics", "metrics.json"), ("finetune", "finetune_report.json")):
        try:
            with open(os.path.join(MODEL_DIR, name)) as f:
                out[key] = json.load(f)
        except (OSError, ValueError):
            pass
    if model.ready:
        out["benchmark"] = model.benchmark(60)
        out["size_kb"] = round(os.path.getsize(vision.MODEL_PATH) / 1024, 1)
    return jsonify(out)


# ---------------------------------------------------------------- AI：樣本蒐集與微調
@app.route("/api/samples", methods=["GET", "POST", "DELETE"])
def api_samples():
    if request.method == "GET":
        return jsonify({"counts": store.sample_counts(), "recent": store.recent_samples(40)})
    if not is_admin():
        return jsonify({"error": "需要管理員登入"}), 401
    if request.method == "DELETE":
        store.delete_sample(request.args.get("id", type=int))
        return jsonify({"counts": store.sample_counts()})
    d = request.get_json(force=True)
    px, label = d["pixels"], int(d["label"])
    if len(px) != 784 or not 0 <= label <= 9:
        raise ValueError("樣本格式不對")
    store.add_sample(label, bytes(bytearray(int(v) & 255 for v in px)))
    return jsonify({"counts": store.sample_counts()})


def _run_finetune(cmd):
    finetune.update(running=True, log=[], started=time.time())
    try:
        p = subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for line in p.stdout:
            line = line.strip()
            if line.startswith("{"):
                try:
                    finetune["log"].append(json.loads(line))
                except ValueError:
                    pass
        if p.wait() != 0 and not any(x.get("stage") in ("error", "done") for x in finetune["log"]):
            finetune["log"].append({"stage": "error", "message": "微調程式異常結束"})
        if model.reload():
            store.log("finetune", "模型已更新")
    finally:
        finetune["running"] = False


@app.route("/api/finetune", methods=["GET", "POST"])
def api_finetune():
    if request.method == "POST":
        if not is_admin():
            return jsonify({"error": "需要管理員登入"}), 401
        if finetune["running"]:
            raise ValueError("微調已經在跑了")
        d = request.get_json(silent=True) or {}
        cmd = [sys.executable, os.path.join(ROOT, "training", "finetune.py")]
        cmd += ["--reset"] if d.get("reset") else ["--epochs", str(min(max(int(d.get("epochs", 4)), 1), 10))]
        threading.Thread(target=_run_finetune, args=(cmd,), daemon=True).start()
        time.sleep(0.1)
    return jsonify({"running": finetune["running"], "log": finetune["log"],
                    "elapsed": round(time.time() - finetune["started"], 1) if finetune["running"] else 0})


# ---------------------------------------------------------------- IoT：狀態、參數、模擬
@app.get("/api/state")
def api_state():
    return jsonify(locker.snapshot())


@app.get("/api/history")
def api_history():
    return jsonify(list(locker.history))


@app.post("/api/sim")
def api_sim():
    d = request.get_json(force=True)
    hw.set_sim(distance=d.get("distance"))
    return jsonify(hw.sim)


@app.post("/api/settings")
@admin_required
def api_settings():
    d = request.get_json(force=True)
    v = settings.set(d["name"], d["value"])
    store.log("setting", f"{d['name']} 設為 {v}")
    return jsonify({"name": d["name"], "value": v})


@app.route("/api/codes", methods=["GET", "POST"])
@admin_required
def api_codes():
    if request.method == "POST":
        d = request.get_json(silent=True) or {}
        locker.create_code(d.get("label", ""), d.get("phone", ""), source="admin")
    return jsonify(store.codes())


@app.delete("/api/codes/<code>")
@admin_required
def api_code_delete(code):
    if store.delete_code(code):
        store.log("code_del", f"管理員作廢取件碼 {code}")
    return jsonify(store.codes())


@app.route("/api/couriers", methods=["GET", "POST"])
@admin_required
def api_couriers():
    if request.method == "POST":
        name = (request.get_json(silent=True) or {}).get("name", "")
        code = store.add_courier(name)
        store.log("courier_new", f"新增外送員 {name.strip()[:20]}，代碼 {code}")
    return jsonify(store.couriers())


@app.delete("/api/couriers/<code>")
@admin_required
def api_courier_delete(code):
    c = store.courier_by_code(code)
    if c and store.delete_courier(code):
        store.log("courier_del", f"停用外送員 {c['name']}（{code}）")
    return jsonify(store.couriers())


@app.get("/api/notifications")
@admin_required
def api_notifications():
    return jsonify(store.notifications(30))


@app.get("/api/stats")
@admin_required
def api_stats():
    return jsonify(store.stats(request.args.get("minutes", 1440, type=int)))


@app.post("/api/action")
@admin_required
def api_action():
    a = request.get_json(force=True).get("action")
    if a == "unlock":
        locker.admin_unlock()
    elif a == "reset":
        locker.admin_reset()
    elif a in ("success", "fail", "alarm", "wake"):
        hw.beep(a)
    else:
        raise ValueError("未知的動作")
    return jsonify(locker.snapshot())


@app.get("/api/events")
@admin_required
def api_events():
    return jsonify(store.events(request.args.get("limit", 60, type=int)))


@app.post("/api/agent")
@admin_required
def api_agent():
    hist = request.get_json(force=True).get("history", [])
    hist = [{"role": m["role"], "content": str(m["content"])[:2000]} for m in hist
            if m.get("role") in ("user", "assistant")]
    try:
        return jsonify(agent.chat(hist))
    except Exception as e:
        return jsonify({"reply": f"LLM 連線失敗：{type(e).__name__}: {str(e)[:200]}", "trace": [], "error": True})


# ---------------------------------------------------------------- WebSocket：即時推播
@sock.route("/ws")
def ws(conn):
    """每 0.25 秒把最新狀態推給瀏覽器；管理員另外會收到新事件。"""
    admin = is_admin()
    last_id = store.events(1)[0]["id"] if admin and store.events(1) else 0
    while True:
        msg = {"type": "state", "data": locker.snapshot()}
        if admin:
            new = store.events(20, after_id=last_id)
            if new:
                last_id = new[0]["id"]
                msg["events"] = new[::-1]
        conn.send(json.dumps(msg, ensure_ascii=False))
        time.sleep(0.25)


if __name__ == "__main__":
    port = int(os.getenv("PORT", 3000))
    print(f"智取櫃啟動：http://0.0.0.0:{port}  硬體模式={HW_MODE}  模型={'OK' if model.ready else '尚未訓練'}")
    app.run(host="0.0.0.0", port=port, threaded=True, debug=False)
