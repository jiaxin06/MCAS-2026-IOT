"""端到端測試：用真的瀏覽器（Chromium）操作網站，順便拍下截圖給報告用。

    python tests/e2e.py            # 網站要先跑起來（python app.py）

會測：畫布手寫 → 模型辨識、取件成功 / 失敗 / 鎖定、單顆 LED 的亮法、
      每位外送員各自的代碼 → 寄放 → 自動產生取件碼 → 收件人在「模擬手機」收到 → 取件、AI 助理。
"""
import os
import random
import sys
import time

import requests
from playwright.sync_api import sync_playwright

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strokes import digit_strokes, draw  # noqa: E402

BASE = os.getenv("BASE", "http://localhost:3000")
SHOTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "img")
os.makedirs(SHOTS, exist_ok=True)
rng = random.Random(7)
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail else ""), flush=True)


def write_code(page, code):
    """在取件頁的寬畫布上寫 4 個數字。"""
    box = page.locator("#pad").bounding_box()
    w, h = box["width"], box["height"]
    cw = w / 4
    for i, ch in enumerate(code):
        dw = cw * 0.6
        draw(page, "#pad", digit_strokes(int(ch), i * cw + (cw - dw) / 2, h * 0.14, dw, h * 0.68, rng=rng))
    page.wait_for_timeout(700)


def submit_code(page, code, tries=8):
    """寫字並送出；如果 AI 說「不太確定」、或螢幕上認出來的數字跟想寫的不一樣，就像真人一樣清掉重寫。"""
    for _ in range(tries):
        page.click("#clear")
        write_code(page, code)
        seen = "".join(page.locator("#slots .d").all_inner_texts())
        if seen != code:          # 送出前預覽就認錯了 → 重寫，不浪費錯誤次數
            continue
        page.click("#send")
        page.wait_for_function("!document.querySelector('#send').textContent.includes('辨識中')")
        page.wait_for_timeout(300)
        if "不太確定" not in page.inner_text("#result") and "我看到" not in page.inner_text("#result"):
            return


def main():
    admin = requests.Session()
    admin.post(BASE + "/login", data={"password": os.getenv("ADMIN_PASSWORD", "1234")})
    api = lambda path, body=None: (admin.post(BASE + path, json=body) if body is not None else admin.get(BASE + path)).json()
    for k, v in (("conf_threshold", 0.8), ("max_fails", 3), ("lockout_seconds", 8), ("open_seconds", 6),
                 ("pickup_hours", 48), ("require_presence", 1)):
        api("/api/settings", {"name": k, "value": v})
    api("/api/sim", {"distance": 150})
    api("/api/action", {"action": "reset"})

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])

        # ---------- 1. AI 實驗室：0~9 各寫 3 次
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.on("pageerror", lambda e: check("lab 頁面沒有 JS 錯誤", False, str(e)))
        page.goto(BASE + "/lab")
        page.wait_for_selector("#stats .stat")
        size = page.locator("#pad").bounding_box()["width"]
        correct, total, wrong = 0, 0, []
        for rep in range(3):
            for d in range(10):
                page.click("#clear")
                m = size * 0.2
                draw(page, "#pad", digit_strokes(d, m + size * 0.08, m, size * 0.44, size * 0.6, rng=rng))
                page.wait_for_function("document.querySelector('#big').textContent !== '?'", timeout=5000)
                page.wait_for_timeout(350)
                got = page.inner_text("#big")
                total += 1
                correct += got == str(d)
                if got != str(d):
                    wrong.append(f"{d}->{got}")
        check("實驗室：畫布手寫辨識", correct / total >= 0.85, f"{correct}/{total} 錯誤={wrong}")
        page.click("#clear")
        draw(page, "#pad", digit_strokes(8, size * 0.28, size * 0.2, size * 0.44, size * 0.6, rng=rng))
        page.wait_for_timeout(900)
        page.screenshot(path=f"{SHOTS}/lab_top.png")
        page.locator("#maps1").scroll_into_view_if_needed()
        page.evaluate("window.scrollBy(0, -330)")
        page.wait_for_timeout(300)
        page.screenshot(path=f"{SHOTS}/lab_features.png")
        page.locator("#cm").scroll_into_view_if_needed()
        page.evaluate("window.scrollBy(0, 120)")
        page.wait_for_timeout(300)
        page.screenshot(path=f"{SHOTS}/lab_report.png")
        # 旋轉 60 度後信心應該明顯下降（確認參數真的有作用）
        base_conf = page.inner_text("#conf2")
        page.evaluate("(() => { const s = document.querySelector('#sRot'); s.value = 60; s.oninput({target: s}); })()")
        page.wait_for_timeout(900)
        check("實驗室：旋轉拉桿會改變結果", page.inner_text("#conf2") != base_conf, f"{base_conf} -> {page.inner_text('#conf2')}")
        page.close()

        # ---------- 2. 取件流程（手機尺寸）
        phone = browser.new_context(viewport={"width": 400, "height": 860}, device_scale_factor=2, has_touch=True)
        page = phone.new_page()
        page.on("pageerror", lambda e: check("取件頁沒有 JS 錯誤", False, str(e)))
        page.goto(BASE + "/")
        page.wait_for_function("document.querySelector('#stateText').textContent.includes('待機')")
        page.screenshot(path=f"{SHOTS}/pickup_idle.png")

        code = api("/api/codes", {"label": "王小明的包裹"})[0]["code"]
        write_code(page, code)
        page.click("#send")
        page.wait_for_selector("#result:not([hidden])")
        check("沒人靠近時不能取件", "超音波" in page.inner_text("#result"), page.inner_text("#result"))

        api("/api/sim", {"distance": 30})
        page.wait_for_function("document.querySelector('#stateText').textContent.includes('請輸入')")
        check("超音波 30cm → 喚醒", api("/api/state")["twin"]["display"] == "----")
        page.click("#clear")
        write_code(page, code)
        page.screenshot(path=f"{SHOTS}/pickup_written.png")
        submit_code(page, code)
        page.wait_for_function("document.querySelector('#stateText').textContent.includes('開鎖')", timeout=6000)
        st = api("/api/state")
        check("正確取件碼 → 開鎖、綠燈恆亮", st["state"] == "unlocked" and st["twin"]["led"] and st["twin"]["led_mode"] == "on"
              and st["twin"]["display"] == "OPEN",
              f"code={code} state={st['state']} display={st['twin']['display']}")
        page.screenshot(path=f"{SHOTS}/pickup_success.png")
        page.wait_for_timeout(7000)
        check("時間到自動上鎖", api("/api/state")["state"] == "awake")
        submit_code(page, code)
        check("取件碼只能用一次", "不正確" in page.inner_text("#result"), page.inner_text("#result"))
        modes = set()
        for _ in range(6):
            t = api("/api/state")["twin"]
            modes.add((t["led_mode"], t["led"]))
            time.sleep(0.12)
        check("輸入錯誤 → 綠燈快閃", ("fast", True) in modes and ("fast", False) in modes, str(modes))

        # ---------- 3. 錯三次 → 鎖定
        bad = "1470" if code != "1470" else "2581"
        for i in range(2):
            page.wait_for_timeout(1800)
            submit_code(page, bad)
        st = api("/api/state")
        check("連錯 3 次 → 鎖定、綠燈慢閃", st["state"] == "lockout" and st["twin"]["display"].startswith("L")
              and st["twin"]["led_mode"] == "slow", f"{st['state']} {st['twin']['display']!r} {st['twin']['led_mode']}")
        page.screenshot(path=f"{SHOTS}/pickup_lockout.png")

        # ---------- 4. 新增外送員 → 用他的代碼寄放 → 關門自動產生取件碼 → 模擬手機收到 → 收件人取件
        couriers = api("/api/couriers", {"name": "黑貓 王大哥"})
        mine = [c for c in couriers if c["name"] == "黑貓 王大哥"]
        COURIER = mine[-1]["code"] if mine else ""
        check("新增外送員 → 拿到自己的代碼", len(COURIER) == 4 and len({c["code"] for c in couriers}) == len(couriers),
              str(couriers))
        taken = {c["code"] for c in couriers} | {c["code"] for c in api("/api/codes")}
        wrong = next(x for x in ("1357", "8024", "6935") if x not in taken)
        page.wait_for_function("document.querySelector('#stateText').textContent.includes('請輸入')", timeout=15000)
        page.click("[data-mode=deposit]")
        page.fill("#rName", "林小美")
        page.fill("#rPhone", "0912345678")
        before = {c["code"] for c in api("/api/codes")}
        submit_code(page, wrong)
        check("外送員代碼寫錯 → 不開門", api("/api/state")["state"] != "unlocked" and "外送員代碼" in page.inner_text("#result"),
              page.inner_text("#result"))
        page.wait_for_timeout(1800)
        page.fill("#rName", "林小美")
        page.fill("#rPhone", "0912345678")
        submit_code(page, COURIER)
        page.screenshot(path=f"{SHOTS}/pickup_deposit.png")
        st = api("/api/state")
        check("外送員代碼正確 → 開門寄放，認得是誰", st["state"] == "unlocked" and st["opened_for"] == "deposit"
              and "王大哥" in page.inner_text("#result"), f"{st['state']} {st['opened_for']} {page.inner_text('#result')!r}")
        check("關門前還沒產生取件碼", {c["code"] for c in api("/api/codes")} == before)
        page.click("#closeBtn")
        page.wait_for_function("document.querySelector('#result').textContent.includes('已通知')", timeout=5000)
        page.screenshot(path=f"{SHOTS}/pickup_deposited.png")
        new = [c for c in api("/api/codes") if c["code"] not in before]
        sms = api("/api/notifications")
        check("關門 → 自動產生取件碼並傳簡訊，記下是哪位外送員放的", len(new) == 1 and new[0]["label"] == "林小美"
              and new[0]["source"] == "courier" and new[0]["courier"] == "黑貓 王大哥"
              and sms and new[0]["code"] in sms[0]["message"] and sms[0]["phone"] == "0912345678",
              f"new={new} sms={sms[:1]}")

        # 收件人：打開「模擬手機」輸入電話，從簡訊裡讀取件碼（不經過管理頁）
        mobile = browser.new_page(viewport={"width": 420, "height": 860}, device_scale_factor=2)
        mobile.on("pageerror", lambda e: check("模擬手機頁沒有 JS 錯誤", False, str(e)))
        mobile.goto(BASE + "/phone")
        mobile.fill("#phoneNo", "0912345678")
        mobile.click("#phoneForm button")
        mobile.wait_for_selector(".sms-code", timeout=5000)
        got = mobile.locator(".sms-code").last.inner_text()
        other = requests.get(BASE + "/api/inbox", params={"phone": "0900000000"}).json()
        check("模擬手機：輸入電話就收到取件碼，別支電話看不到", new and got == new[0]["code"]
              and all(new[0]["code"] not in m["message"] for m in other), f"got={got} other={len(other)}")
        mobile.screenshot(path=f"{SHOTS}/phone_inbox.png")

        page.click("[data-mode=pickup]")
        submit_code(page, got)
        st = api("/api/state")
        check("收件人用手機收到的取件碼取件", st["state"] == "unlocked" and st["opened_for"] == "pickup"
              and "林小美" in page.inner_text("#result"), page.inner_text("#result"))
        page.click("#closeBtn")
        try:   # 最新那則（最下面）要在下一次自動更新後變成「已取件」
            mobile.wait_for_function("[...document.querySelectorAll('.bubble')].pop()?.querySelector('.chip.ok')", timeout=6000)
            ok = True
        except Exception:
            ok = False
        check("取完件，手機上的簡訊標成「已取件」", ok)
        mobile.close()
        phone.close()

        # ---------- 5. 儀表板、AI 助理
        ctx = browser.new_context(viewport={"width": 1280, "height": 900})
        ctx.add_cookies([{"name": c.name, "value": c.value, "url": BASE} for c in admin.cookies])
        page = ctx.new_page()
        page.on("pageerror", lambda e: check("儀表板沒有 JS 錯誤", False, str(e)))
        page.goto(BASE + "/dashboard")
        page.wait_for_selector("#fsm .on")
        page.wait_for_timeout(1500)
        api("/api/codes", {"label": "陳同學的午餐", "phone": "0987654321"})
        page.wait_for_timeout(2500)
        page.screenshot(path=f"{SHOTS}/dashboard_main.png")
        page.locator("#codes").scroll_into_view_if_needed()
        page.evaluate("window.scrollBy(0, -120)")
        page.wait_for_timeout(400)
        page.screenshot(path=f"{SHOTS}/dashboard_packages.png")
        ev = [e["type"] for e in api("/api/events")]
        check("事件都有記錄", all(t in ev for t in ("wake", "pickup", "deposit", "fail", "lockout", "notify", "courier_new")), str(ev[:14]))
        dep = api("/api/events?limit=200")
        check("寄放事件記下外送員名字", any(e["type"] == "deposit" and "王大哥" in e["detail"] for e in dep))
        k = api("/api/stats")
        check("使用統計", k["deposits"] >= 1 and k["pickups"] >= 2 and k["pending"] >= 1, str({x: k[x] for x in ("deposits", "pickups", "pending", "fails")}))
        api("/api/sim", {"distance": 150})

        if "尚未設定 LLM" not in page.content():
            n_sms = len(api("/api/notifications"))
            page.fill("#chatIn", "有哪些包裹還沒被領？幫陳同學寫一則提醒簡訊傳給他")
            page.click("#chatForm button")
            try:
                page.wait_for_function("document.querySelectorAll('#chat .msg.bot:not(.muted)').length >= 1", timeout=90000)
                tools = page.locator("#chat .trace b").all_inner_texts()
                sms = api("/api/notifications")
                check("AI 助理：查包裹＋自己寫提醒簡訊", "list_packages" in tools and "send_message" in tools
                      and len(sms) > n_sms and sms[0]["kind"] == "ai" and sms[0]["name"].startswith("陳同學"),
                      f"tools={tools} sms={sms[0]['message'][:50] if sms else None!r}")
            except Exception as e:
                check("AI 助理：查包裹＋自己寫提醒簡訊", False, str(e)[:120])
            page.locator("#chat").scroll_into_view_if_needed()
            page.wait_for_timeout(800)
            page.screenshot(path=f"{SHOTS}/dashboard_agent.png")
        for c in api("/api/couriers"):      # 測試用的外送員用完就停用，不留在系統裡
            if c["name"] == "黑貓 王大哥":
                admin.delete(BASE + "/api/couriers/" + c["code"])
        api("/api/settings", {"name": "lockout_seconds", "value": 30})
        api("/api/settings", {"name": "open_seconds", "value": 8})
        browser.close()

    print(f"\n{sum(results)}/{len(results)} 項通過")
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()
