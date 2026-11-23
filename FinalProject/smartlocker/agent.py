"""AI Agent：讓管理員用一句話管包裹、查安全紀錄、看辨識狀況、控制取物櫃。

做法是 LLM 的「工具呼叫」(tool calling)：
  1. 把使用者的話 + 可用工具清單送給 LLM
  2. LLM 決定要呼叫哪個工具（例如 get_status）
  3. 我們在樹莓派上真的執行，把結果丟回給 LLM
  4. LLM 用白話文回答

用 OpenAI 相容介面，所以雲端 (Groq) 與樹莓派本地模型 (Ollama) 只差 .env 裡的網址。
"""
import json
import time

from .config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, SETTING_SPECS, settings
from .locker import mask_phone

SYSTEM_PROMPT = """你是「智取櫃」的管理助理，跑在一台樹莓派上，幫管理員管包裹、顧安全、照顧 AI 辨識模型。
- 一律用繁體中文、口語、簡短回答（三句話以內，除非對方要報告）。
- 需要即時資料或要操作設備時，一定要呼叫工具，不可以自己編數字或取件碼。
- 你能做的事：
  1. 包裹管家：查還沒被領的包裹、幫收件人產生取件碼並傳簡訊、對逾期的包裹寫提醒簡訊（send_message）。
  2. 安全警衛：從事件紀錄找出有人亂試取件碼（連續 fail、lockout），說明時間點，必要時建議調 max_fails / lockout_seconds。
  3. 辨識健康度：看 low_conf（信心不足要重寫）佔多少，比例高就建議到 AI 實驗室蒐集筆跡微調，或微調 conf_threshold。
  4. 營運報告：寄放幾件、取件幾件、平均放多久才被領走、哪個時段最忙。
  5. 遠端操作：開鎖、重設、調參數、測試蜂鳴器。
- 寫簡訊時自然有禮貌，開頭用【智取櫃】，一則 70 字以內，可以附上取件碼與取件期限（pickup_hours），
  不要編造系統沒有的規則（例如退回、罰款、營業時間）。
- 調整參數或開鎖之後，簡單回報做了什麼、現在的值是多少。
- 取物櫃狀態請講中文：idle=待機、awake=有人在櫃前等待輸入、unlocked=開鎖中、lockout=鎖定中。
- 回覆是純文字，不要用 Markdown（不要 ** 或 # 或表格）。"""


def _fn(name, desc, props=None, required=None):
    return {"type": "function", "function": {
        "name": name, "description": desc,
        "parameters": {"type": "object", "properties": props or {}, "required": required or []}}}


EVENT_TYPES = ["pickup", "deposit", "unlock", "fail", "lockout", "low_conf", "wake", "notify", "code_new", "setting"]

TOOLS = [
    _fn("get_status", "讀取取物櫃現在的狀態、超音波距離、櫃裡有幾件待取包裹、錯誤次數與目前所有參數"),
    _fn("get_events", "查詢最近的事件紀錄。pickup=取件成功、deposit=外送員寄放、unlock=開門、fail=輸入錯誤、"
        "lockout=鎖定、low_conf=字寫不清楚要重寫、notify=傳簡訊",
        {"limit": {"type": "integer", "description": "最多幾筆，預設 15"},
         "type": {"type": "string", "enum": EVENT_TYPES, "description": "只看某一種事件（可省略）"}}),
    _fn("get_statistics", "統計一段時間內：寄放件數、取件件數、平均等多久被領、待取與逾期件數、錯誤與鎖定次數、"
        "辨識信心不足的比例、各時段使用量",
        {"minutes": {"type": "integer", "description": "往回看幾分鐘，預設 1440（一天）"}}),
    _fn("list_packages", "列出還沒被領走的包裹（取件碼、收件人、電話、放了幾小時、有沒有逾期、哪位外送員放的）"),
    _fn("list_couriers", "列出目前有效的外送員與他們的 4 位數外送員代碼"),
    _fn("create_pickup_code", "幫收件人產生一組新的一次性 4 位數取件碼；有電話會自動傳簡訊給他",
        {"recipient": {"type": "string", "description": "收件人姓名或包裹備註"},
         "phone": {"type": "string", "description": "收件人手機（可省略）"}}),
    _fn("send_message", "傳一則（模擬）簡訊給某個待取包裹的收件人，例如逾期提醒。內容由你撰寫",
        {"code": {"type": "string", "description": "那個包裹的取件碼"},
         "message": {"type": "string", "description": "簡訊內容"}}, ["code", "message"]),
    _fn("cancel_pickup_code", "作廢一組還沒用過的取件碼（例如包裹已經退回）",
        {"code": {"type": "string"}}, ["code"]),
    _fn("set_setting", "調整一個系統參數。可調參數：" +
        "；".join(f"{k}（{v[3]}，範圍 {v[1]}~{v[2]}）" for k, v in SETTING_SPECS.items()),
        {"name": {"type": "string", "enum": list(SETTING_SPECS)}, "value": {"type": "number"}},
        ["name", "value"]),
    _fn("unlock_locker", "管理員遠端開鎖", {"seconds": {"type": "integer", "description": "開幾秒，預設用系統設定"}}),
    _fn("reset_locker", "解除鎖定並把取物櫃重設回待機狀態"),
    _fn("beep", "讓蜂鳴器響一段聲音（測試用）",
        {"melody": {"type": "string", "enum": ["success", "fail", "alarm", "wake"]}}, ["melody"]),
]


class Agent:
    def __init__(self, locker):
        self.locker = locker
        self._client = None

    @property
    def configured(self):
        return bool(LLM_API_KEY) or "localhost" in LLM_BASE_URL or "127.0.0.1" in LLM_BASE_URL

    def info(self):
        return {"configured": self.configured, "model": LLM_MODEL,
                "provider": "本地模型" if "localhost" in LLM_BASE_URL or "127.0.0.1" in LLM_BASE_URL else LLM_BASE_URL.split("/")[2]}

    # ------------------------------------------------------------ 工具實作
    def run_tool(self, name, args):
        lk, st = self.locker, self.locker.store
        if name == "get_status":
            s = lk.snapshot()
            return {k: s[k] for k in ("state", "opened_for", "presence", "fails", "remaining", "pending",
                                      "sensors", "source", "settings")}
        if name == "get_events":
            ev = st.events(min(int(args.get("limit") or 15), 40), args.get("type"))
            return [{"time": time.strftime("%m/%d %H:%M:%S", time.localtime(e["ts"])), "type": e["type"],
                     "detail": e["detail"]} for e in ev]
        if name == "get_statistics":
            return st.stats(int(args.get("minutes") or 1440))
        if name == "list_packages":
            return [{"code": c["code"], "recipient": c["label"], "phone": c["phone"], "hours": c["age_h"],
                     "overdue": c["overdue"], "from": c["source"] or "admin", "courier": c.get("courier") or ""}
                    for c in st.codes()]
        if name == "list_couriers":
            return [{"name": c["name"], "code": c["code"]} for c in st.couriers()]
        if name == "create_pickup_code":
            code = lk.create_code(args.get("recipient") or "", args.get("phone") or "", source="ai")
            return {"code": code, "recipient": args.get("recipient") or "", "sms_sent": bool(args.get("phone"))}
        if name == "send_message":
            c = st.get_code(str(args["code"]))
            if not c:
                raise ValueError("找不到這個還沒被領的取件碼")
            if not c["phone"]:
                raise ValueError("這個包裹沒有登記電話，沒辦法傳簡訊")
            msg = str(args["message"])[:120]
            st.notify(c["code"], c["label"], c["phone"], msg, "ai")
            st.log("notify", f"AI 助理傳簡訊給 {c['label'] or '收件人'}（{mask_phone(c['phone'])}）")
            return {"ok": True, "to": c["label"], "phone": mask_phone(c["phone"])}
        if name == "cancel_pickup_code":
            ok = st.delete_code(str(args["code"]))
            if ok:
                st.log("code_del", f"AI 助理作廢取件碼 {args['code']}")
            return {"ok": ok}
        if name == "set_setting":
            v = settings.set(args["name"], args["value"])
            st.log("setting", f"AI 助理把 {args['name']} 設為 {v}")
            return {"name": args["name"], "value": v}
        if name == "unlock_locker":
            lk.admin_unlock(args.get("seconds"), who="AI 助理")
            return {"ok": True, "state": lk.state}
        if name == "reset_locker":
            lk.admin_reset(who="AI 助理")
            return {"ok": True, "state": lk.state}
        if name == "beep":
            lk.hw.beep(args["melody"])
            return {"ok": True}
        raise ValueError(f"未知的工具：{name}")

    # ------------------------------------------------------------ 對話迴圈
    def chat(self, history):
        """history: [{'role': 'user'|'assistant', 'content': str}, ...]
        回傳 {'reply': str, 'trace': [{'tool','args','result'}]}，trace 會顯示在網頁上。"""
        if not self.configured:
            return {"reply": "還沒設定 LLM：請在 .env 填入 LLM_API_KEY（或把 LLM_BASE_URL 指到本地 Ollama）。", "trace": []}
        if self._client is None:
            from openai import OpenAI
            self._client = OpenAI(api_key=LLM_API_KEY or "local", base_url=LLM_BASE_URL, timeout=40)
        msgs = [{"role": "system", "content": SYSTEM_PROMPT}] + history[-12:]
        trace = []
        for _ in range(5):
            resp = self._client.chat.completions.create(
                model=LLM_MODEL, messages=msgs, tools=TOOLS, tool_choice="auto", temperature=0.3)
            m = resp.choices[0].message
            if not m.tool_calls:
                return {"reply": (m.content or "").strip() or "（模型沒有回覆文字）", "trace": trace}
            msgs.append({"role": "assistant", "content": m.content or "",
                         "tool_calls": [{"id": c.id, "type": "function",
                                         "function": {"name": c.function.name, "arguments": c.function.arguments}}
                                        for c in m.tool_calls]})
            for c in m.tool_calls:
                args = {}
                try:
                    args = json.loads(c.function.arguments or "{}") or {}
                    result = self.run_tool(c.function.name, args)
                except Exception as e:
                    result = {"error": str(e)}
                trace.append({"tool": c.function.name, "args": args, "result": result})
                msgs.append({"role": "tool", "tool_call_id": c.id,
                             "content": json.dumps(result, ensure_ascii=False, default=str)})
        return {"reply": "我試了好幾步還沒完成，請換個方式再問一次。", "trace": trace}
