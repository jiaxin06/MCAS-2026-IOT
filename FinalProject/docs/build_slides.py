"""產生期末簡報 docs/智取櫃_期末簡報.pptx（python-pptx）。
    python docs/build_slides.py
圖片來自 docs/img（render_figures.py 與 tests/e2e.py 產生）。
"""
import json
import os

from PIL import Image
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

HERE = os.path.dirname(os.path.abspath(__file__))
IMG = os.path.join(HERE, "img")
M = json.load(open(os.path.join(os.path.dirname(HERE), "models", "metrics.json")))

BG, INK, MUTED, ACCENT, SOFT = "F4F3EE", "1B2126", "6A737B", "0B6E69", "DFF0EE"
OK, DANGER, DARK, WHITE, LINE = "1F8A4C", "C2371C", "20262B", "FFFFFF", "D9D6CB"
FONT = "Microsoft JhengHei"
W, H = 13.333, 7.5

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(W), Inches(H)
BLANK = prs.slide_layouts[6]


def rgb(h):
    return RGBColor.from_string(h)


def new_slide(notes, bg=BG):
    s = prs.slides.add_slide(BLANK)
    s.background.fill.solid()
    s.background.fill.fore_color.rgb = rgb(bg)
    s.notes_slide.notes_text_frame.text = notes
    return s


def text(s, x, y, w, h, content, size=18, color=INK, bold=False, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP, spacing=1.15):
    """content 可以是字串或 [字串, ...]（多段）。"""
    tb = s.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = anchor
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    for i, line in enumerate([content] if isinstance(content, str) else content):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.line_spacing = spacing
        r = p.add_run()
        r.text = line
        f = r.font
        f.size, f.bold, f.name = Pt(size), bold, FONT
        f.color.rgb = rgb(color)
        rpr = r._r.get_or_add_rPr()
        ea = rpr.find(qn("a:ea"))
        if ea is None:
            ea = rpr.makeelement(qn("a:ea"), {})
            rpr.append(ea)
        ea.set("typeface", FONT)
    return tb


def card(s, x, y, w, h, fill=WHITE, line=LINE):
    sh = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.adjustments[0] = min(0.08, 0.18 / min(w, h))
    sh.fill.solid()
    sh.fill.fore_color.rgb = rgb(fill)
    if line:
        sh.line.color.rgb = rgb(line)
        sh.line.width = Pt(1)
    else:
        sh.line.fill.background()
    sh.shadow.inherit = False
    return sh


def picture(s, name, x, y, w=None, h=None, alt=""):
    """等比例放進 (w,h) 的框內並置中。"""
    path = os.path.join(IMG, name)
    iw, ih = Image.open(path).size
    if w and h:
        k = min(w / iw, h / ih)
        pw, ph = iw * k, ih * k
        x, y = x + (w - pw) / 2, y + (h - ph) / 2
    elif w:
        pw, ph = w, w * ih / iw
    else:
        pw, ph = h * iw / ih, h
    pic = s.shapes.add_picture(path, Inches(x), Inches(y), Inches(pw), Inches(ph))
    pic._element.nvPicPr.cNvPr.set("descr", alt or name)
    return pic


def title(s, t, sub=None):
    text(s, 0.6, 0.45, 12.1, 0.8, t, size=34, bold=True)
    if sub:
        text(s, 0.6, 1.2, 12.1, 0.5, sub, size=18, color=MUTED)


def figure(name, alt, notes):
    """整頁的示意圖（圖本身已含標題）。"""
    s = new_slide(notes)
    picture(s, name, 0, 0, w=W, alt=alt)
    return s


def stat(s, x, y, w, big, small, color=ACCENT):
    card(s, x, y, w, 1.75)
    text(s, x + 0.3, y + 0.22, w - 0.6, 0.9, big, size=38, bold=True, color=color)
    text(s, x + 0.3, y + 1.12, w - 0.6, 0.5, small, size=15, color=MUTED)


# ============================================================ 1 封面
s = new_slide("開場：大家好，我這次的期末專題叫『智取櫃』，是一個用手寫數字開鎖的取物櫃。整套系統只用一台樹莓派 4。", bg=DARK)
text(s, 0.9, 1.5, 7.2, 0.5, "智慧物聯網　期末專題", size=20, color="8FD3CE")
text(s, 0.9, 2.2, 7.4, 1.4, "智取櫃 SmartLocker", size=60, bold=True, color=WHITE)
text(s, 0.9, 3.7, 7.2, 1.2, ["用手寫取件碼開鎖的 AIoT 取物櫃", "AI 辨識 × 感測器 × 網站 × AI 助理，全部跑在樹莓派 4"], size=22, color="CFD6DA", spacing=1.4)
text(s, 0.9, 6.2, 7, 0.5, "N97141085", size=18, color="8D979D")
picture(s, "pickup_success.png", 9.1, 0.55, h=6.4, alt="取件頁開鎖成功的手機畫面")

# ============================================================ 2 情境
figure("fig_scenario.png", "情境示意：外送員放進櫃子、走到櫃前、手寫取件碼開鎖",
       "情境很簡單：外送員把包裹放進櫃子、關上門，系統自動產生一組一次性的取件碼，用簡訊傳給收件人。你走到櫃子前，超音波發現你，螢幕亮起來。你用手機在網頁上寫 4 個數字，樹莓派上的 AI 認出來，對了就開鎖。")

# ============================================================ 3 為什麼
s = new_slide("為什麼做這個題目。三個理由：實體按鍵容易壞又要多買硬體；每個人都有手機；最重要的是，這個題目可以把這學期學的每一塊都串起來。上學期我做手套穿戴辨識，只有訓練模型；這次想把模型放進一個真的會動的系統。")
title(s, "為什麼做這個")
items = [("1", "不想要實體按鍵", "按鍵會壞、會髒，還要多一塊硬體。"),
         ("2", "大家都有手機", "掃個 QR code 就能寫，不用裝 App。"),
         ("3", "把整學期串起來", "感測器、輸出、網站、AI、Agent 一次用上。")]
for i, (n, h, d) in enumerate(items):
    x = 0.6 + i * 4.1
    card(s, x, 1.9, 3.85, 3.3)
    c = s.shapes.add_shape(MSO_SHAPE.OVAL, Inches(x + 0.35), Inches(2.25), Inches(0.8), Inches(0.8))
    c.fill.solid(); c.fill.fore_color.rgb = rgb(ACCENT); c.line.fill.background()
    text(s, x + 0.35, 2.25, 0.8, 0.8, n, size=26, bold=True, color=WHITE, align=PP_ALIGN.CENTER, anchor=MSO_ANCHOR.MIDDLE)
    text(s, x + 0.35, 3.3, 3.2, 0.6, h, size=24, bold=True)
    text(s, x + 0.35, 4.0, 3.2, 1.0, d, size=17, color=MUTED, spacing=1.3)
card(s, 0.6, 5.55, 12.1, 1.3, fill=SOFT, line=None)
text(s, 0.95, 5.55, 11.4, 1.3, "上學期：手套穿戴辨識（只訓練模型）　→　這學期：把 AI 模型放進一個會動的 IoT 系統",
     size=20, bold=True, color=ACCENT, anchor=MSO_ANCHOR.MIDDLE)

# ============================================================ 4-7 架構、流程、AI
figure("fig_architecture.png", "系統架構圖：瀏覽器、樹莓派、硬體與 LLM",
       "架構分三塊。左邊是瀏覽器，負責畫面和手寫板。中間是樹莓派，網站、AI 模型、狀態機、資料庫、AI 助理都在這裡。右邊是接在樹莓派上的感測器和燈。網頁跟樹莓派之間用 HTTP 送筆跡、用 WebSocket 即時更新狀態。")
figure("fig_flow.png", "狀態機：待機、等待輸入、開鎖、鎖定",
       "取物櫃只有四種狀態。沒人的時候待機；超音波量到有人靠近就亮起來等輸入；取件碼或外送員代碼對了就開鎖，8 秒後自動鎖回去；連錯三次就鎖定 30 秒。另外有個小設計：AI 沒把握的時候會請你重寫，不算錯誤次數。")
figure("fig_deposit.png", "外送員寄放流程：填收件人、手寫外送員代碼、放包裹、關門自動發碼",
       "取件碼從哪裡來？外送員在同一個網頁切到『寄放包裹』，填收件人和手機，手寫外送員代碼。門開了放進包裹，關門的那一刻系統才自動產生取件碼、傳簡訊給收件人。外送員畫面看不到取件碼，只會看到已經通知誰。外送員代碼寫錯一樣算錯誤次數，防止有人亂試。")
figure("fig_led.png", "一顆綠燈的四種亮法：熄滅、恆亮、快閃、慢閃",
       "我手邊只有一顆綠色 LED，所以用亮法區分狀態：熄滅是待機，恆亮是開鎖，快閃是輸入錯誤，慢閃是鎖定中。再搭配七段顯示器的文字和蜂鳴器不同的聲音，一顆燈也不會搞混。")
figure("fig_pipeline.png", "AI 辨識的五個步驟",
       "AI 怎麼認字？五步：手寫、把每個數字切開、縮成 28 乘 28 並置中、丟進 CNN、最後用信心門檻把關。第三步最關鍵，因為模型是用 MNIST 訓練的，輸入一定要整理成跟 MNIST 一樣的格式。")
figure("fig_model.png", "CNN 模型架構",
       "模型就是課堂上教的 CNN：兩層卷積、兩層全連接，大約十萬個參數。很小，所以樹莓派辨識一個數字只要一毫秒左右。")

# ============================================================ 8 訓練結果
s = new_slide(f"這是訓練曲線。我直接在樹莓派上訓練 8 回合，大約 12 分鐘。測試準確率 {M['test_acc']*100:.2f}%。訓練準確率看起來比測試低，是因為訓練時我故意把圖轉歪、改粗細，讓題目變難，模型才會更耐操。")
title(s, "訓練結果：直接在樹莓派上練")
picture(s, "fig_training.png", 0.6, 1.45, w=8.6, alt="訓練曲線：準確率與 loss")
stat(s, 9.5, 1.45, 3.2, f"{M['test_acc']*100:.2f}%", "測試準確率（1 萬張）")
stat(s, 9.5, 3.4, 3.2, "約 1 ms", "樹莓派辨識一個數字", color=OK)
stat(s, 9.5, 5.35, 3.2, "415 KB", f"模型檔案 · {M['params']/10000:.1f} 萬個參數", color=INK)
text(s, 0.6, 5.2, 8.6, 1.6, ["訓練時把圖片隨機旋轉、縮放、改筆畫粗細，", "讓模型更適應「用手指在螢幕上寫的字」。"], size=18, color=MUTED, spacing=1.4)

# ============================================================ 9 混淆矩陣
s = new_slide("混淆矩陣可以看出模型容易搞混哪些數字。對角線是答對的。右邊這些是模型錯得最有把握的圖，其實很多連人都看不懂。所以系統才要設信心門檻：沒把握就請使用者重寫。")
title(s, "它會搞混哪些數字？")
picture(s, "fig_confusion.png", 0.6, 1.4, h=5.7, alt="混淆矩陣")
card(s, 7.3, 1.6, 5.4, 2.3)
text(s, 7.65, 1.85, 4.7, 0.5, "怎麼看", size=22, bold=True)
text(s, 7.65, 2.45, 4.7, 1.3, ["綠色對角線＝答對", "紅色格子＝搞混的組合，例如 4↔9、3↔5"], size=18, color=MUTED, spacing=1.4)
card(s, 7.3, 4.2, 5.4, 2.7, fill=SOFT, line=None)
text(s, 7.65, 4.45, 4.7, 0.5, "所以系統這樣設計", size=22, bold=True, color=ACCENT)
text(s, 7.65, 5.05, 4.7, 1.7, ["信心不到 80% → 請使用者重寫", "寧可多寫一次，也不要認錯開錯門"], size=18, color=INK, spacing=1.4)

# ============================================================ 10 取件頁
s = new_slide("這是手機上的取件頁，三張圖是實際截圖。左邊是待機；中間是寫完之後，上面會即時顯示 AI 認到的數字和信心；右邊是開鎖成功。")
title(s, "取件頁：手機打開就能寫")
for i, (f, cap) in enumerate([("pickup_idle.png", "① 還沒走到櫃前"), ("pickup_written.png", "② 寫完，AI 即時認字"), ("pickup_success.png", "③ 開鎖成功")]):
    x = 0.9 + i * 4.1
    picture(s, f, x, 1.5, w=3.4, h=5.0, alt=cap)
    text(s, x, 6.65, 3.4, 0.4, cap, size=17, bold=True, color=ACCENT, align=PP_ALIGN.CENTER)

# ============================================================ 10b 寄放頁
s = new_slide("外送員也是用同一個網頁，上面切到『寄放包裹』。每位外送員有自己的代碼，系統會記下是誰放的。填收件人、手寫代碼，門就開了。放好按關門，畫面只顯示已經通知收件人，看不到取件碼。收件人那邊，Demo 時用『模擬手機』頁輸入電話就收到取件碼；也可以接 Telegram，真的推播到手機。")
title(s, "寄放 → 收件人收到取件碼")
for i, (f, cap) in enumerate([("pickup_deposit.png", "① 外送員手寫自己的代碼"), ("pickup_deposited.png", "② 關門 → 自動發碼"),
                              ("phone_inbox.png", "③ 收件人手機收到")]):
    x = 0.5 + i * 3.05
    picture(s, f, x, 1.5, w=2.85, h=5.0, alt=cap)
    text(s, x - 0.2, 6.65, 3.25, 0.4, cap, size=16, bold=True, color=ACCENT, align=PP_ALIGN.CENTER)
card(s, 9.75, 1.5, 3.0, 5.4, fill=SOFT, line=None)
text(s, 10.0, 1.75, 2.5, 0.5, "為什麼這樣設計", size=20, bold=True, color=ACCENT)
text(s, 10.0, 2.4, 2.5, 4.3, ["關門後才發碼：確定東西真的放進去了", "每位外送員一組代碼，記得是誰放的", "外送員看不到取件碼", "代碼寫錯也算錯誤次數"], size=15, color=INK, spacing=1.45)

# ============================================================ 11-12 實驗室
s = new_slide("這是 AI 實驗室，也就是模型的成果展示頁。左邊寫數字，右邊馬上看到 0 到 9 各自的機率。紅線是信心門檻，可以拉。現場可以請老師或同學上來寫寫看。")
title(s, "AI 實驗室：寫一個數字，看模型怎麼想")
picture(s, "lab_top.png", 0.6, 1.45, w=8.4, alt="AI 實驗室頁面")
card(s, 9.3, 1.45, 3.4, 5.5)
text(s, 9.6, 1.7, 2.9, 0.5, "可以玩的", size=22, bold=True)
text(s, 9.6, 2.35, 2.9, 4.4, ["即時機率長條圖", "筆畫粗細拉桿", "信心門檻拉桿", "旋轉、雜訊、平移", "切換前處理方式", "模型成績單", "蒐集筆跡、現場微調"], size=17, color=MUTED, spacing=1.75)

s = new_slide("往下捲可以調參數。把字轉歪、加雜訊，信心就會掉；把前處理關掉，模型就認不出來，這可以說明前處理為什麼重要。紅色熱區是『模型在看哪裡』。最下面是兩層卷積的特徵圖，第一層多半在找筆畫邊緣。")
title(s, "調參數、看模型裡面")
picture(s, "lab_features.png", 0.6, 1.45, w=8.4, alt="參數調整與卷積特徵圖")
card(s, 9.3, 1.45, 3.4, 2.55, fill=SOFT, line=None)
text(s, 9.6, 1.7, 2.9, 0.5, "紅色熱區", size=20, bold=True, color=ACCENT)
text(s, 9.6, 2.3, 2.9, 1.5, "拿一塊黑布到處遮，遮到哪裡信心掉最多，那裡就是模型最在意的地方。", size=16, color=INK, spacing=1.35)
card(s, 9.3, 4.3, 3.4, 2.65)
text(s, 9.6, 4.55, 2.9, 0.5, "特徵圖", size=20, bold=True)
text(s, 9.6, 5.15, 2.9, 1.6, "每一小格是一個濾鏡的反應。第一層找邊緣，第二層組合成轉角和圈圈。", size=16, color=MUTED, spacing=1.35)

# ============================================================ 13 儀表板
s = new_slide("管理儀表板。上面是狀態機和『數位分身』，就是把實體的七段顯示器、綠燈畫在網頁上，旁邊會標出現在的亮法代表什麼，沒接硬體也看得到系統在做什麼。中間是超音波的即時折線圖和最近 24 小時的使用統計：寄放幾件、取件幾件、平均放多久才被領走。往下是待取包裹和寄出去的簡訊。")
title(s, "管理儀表板：數位分身＋包裹管理")
picture(s, "dashboard_main.png", 0.6, 1.45, w=8.4, alt="管理儀表板")
for i, (h, d) in enumerate([("數位分身", "七段顯示器、綠燈亮法、蜂鳴器同步顯示"), ("使用統計", "寄放、取件、平均放多久、錯誤次數"), ("待取包裹＋簡訊", "誰的包裹、放多久、逾期提醒")]):
    y = 1.45 + i * 1.9
    card(s, 9.3, y, 3.4, 1.7)
    text(s, 9.6, y + 0.22, 2.9, 0.5, h, size=20, bold=True)
    text(s, 9.6, y + 0.8, 2.9, 0.8, d, size=16, color=MUTED, spacing=1.3)

# ============================================================ 14-15 Agent
figure("fig_agent.png", "AI 助理的工具呼叫流程",
       "AI 助理的原理是工具呼叫。我說一句話，LLM 自己決定要用哪些工具，樹莓派真的去查資料庫、傳簡訊、改參數，再把結果交給 LLM 用白話講給我聽。它有四種用途：包裹管家、安全警衛、辨識健康檢查、營運報告。")
s = new_slide("這是實際畫面。我問『有哪些包裹還沒被領？幫陳同學寫一則提醒簡訊』，它先呼叫 list_packages 查包裹，再自己寫好簡訊、呼叫 send_message 送出，右邊的簡訊紀錄就多了一則標示『AI 撰寫』的簡訊。其他問法像『最近有沒有人在亂試取件碼』『辨識準不準，需要微調嗎』也都可以。")
title(s, "AI 助理實際畫面")
picture(s, "dashboard_agent.png", 0.6, 1.45, w=8.4, alt="AI 助理對話與事件紀錄")
card(s, 9.3, 1.45, 3.4, 2.7, fill=SOFT, line=None)
text(s, 9.6, 1.7, 2.9, 0.5, "它能幫什麼忙", size=20, bold=True, color=ACCENT)
text(s, 9.6, 2.3, 2.9, 1.8, ["包裹管家：查待取、發提醒", "安全警衛：抓亂試取件碼", "辨識健檢：建議要不要微調", "營運報告：哪個時段最忙"], size=15, color=INK, spacing=1.35)
card(s, 9.3, 4.45, 3.4, 2.5)
text(s, 9.6, 4.7, 2.9, 0.5, "過程看得到", size=20, bold=True)
text(s, 9.6, 5.3, 2.9, 1.5, "藍色小字列出它呼叫的工具。雲端 Groq 或本地 Ollama，改一行設定就能換。", size=16, color=MUTED, spacing=1.35)

# ============================================================ 16-17 課程對應、接線
figure("fig_mapping.png", "專題功能與課程週次對應",
       "這張是跟課程的對應。每一塊功能都對得到上課的週次，沒有超出課綱。YOLOv8 那一週我列為延伸選做，之後可以加相機偵測櫃前有沒有人。")
figure("fig_wiring.png", "硬體接線對照",
       "接線沿用上課 Lab 的接法。左邊是樹莓派的 40 pin 排針，有顏色的就是有用到的腳。綠色 LED 接 pin 12，記得串 220 歐姆電阻；蜂鳴器 pin 32；七段顯示器 pin 16、18，電源接 3.3V；超音波 TRIG pin 29、ECHO pin 31，ECHO 是 5V，一定要用 1k 和 2k 電阻分壓。沒接硬體的時候系統會自動用模擬值。")

# ============================================================ 18 測試
s = new_slide("測試的部分，我寫了一支自動化測試，用真的瀏覽器在畫布上寫字，跑完整個流程，包含外送員寄放、收件人在模擬手機收到取件碼、再去取件，21 項全部通過。要誠實說明的是：這些都是在模擬硬體模式下測的。GPIO 的程式已經寫好也跑得起來，但實體感測器還沒接線實測，這是接下來的重點。")
title(s, "測試：用真的瀏覽器跑完整流程")
stat(s, 0.6, 1.6, 3.7, "21 / 21", "自動化測試項目通過", color=OK)
stat(s, 0.6, 3.55, 3.7, "30 / 30", "網頁手寫 0～9 各 3 次辨識正確", color=OK)
card(s, 0.6, 5.5, 3.7, 1.45, fill="FBF0D9", line=None)
text(s, 0.9, 5.5, 3.1, 1.45, "還沒做：實體感測器接線實測", size=18, bold=True, color="7A4F10", anchor=MSO_ANCHOR.MIDDLE)
card(s, 4.6, 1.6, 8.1, 5.35)
rows = ["沒人靠近時不能取件", "正確取件碼 → 綠燈恆亮、顯示 OPEN", "輸入錯誤 → 綠燈快閃；錯 3 次 → 慢閃鎖定",
        "取件碼只能用一次、時間到自動上鎖", "外送員代碼寫錯不開門，寫對才開門寄放", "關門 → 自動產生取件碼、傳簡訊給收件人",
        "收件人在模擬手機收到取件碼、取件", "AI 助理查包裹、自己寫提醒簡訊送出"]
for i, r in enumerate(rows):
    y = 1.85 + i * 0.61
    text(s, 4.95, y, 0.5, 0.5, "✓", size=20, bold=True, color=OK)
    text(s, 5.5, y, 6.9, 0.5, r, size=19)

# ============================================================ 19 時程
figure("fig_timeline.png", "開發時程",
       "時程。軟體主體已經完成。接下來三週把實體硬體接起來、做櫃體外殼，並試試看樹莓派本地的 LLM。第 16 週整合測試，17、18 週 Demo。")

# ============================================================ 20 結尾
s = new_slide("最後，現場 Demo。請大家掃 QR code 或輸入網址，一起來寫寫看。謝謝大家。", bg=DARK)
text(s, 0.9, 2.2, 11.5, 1.2, "來寫寫看吧", size=60, bold=True, color=WHITE)
text(s, 0.9, 3.7, 11.5, 1.6, ["現場 Demo：http://<樹莓派 IP>:3000", "取件頁 /　　AI 實驗室 /lab　　管理儀表板 /dashboard"], size=24, color="CFD6DA", spacing=1.5)
text(s, 0.9, 6.2, 11.5, 0.5, "謝謝大家　Q & A", size=20, color="8FD3CE")

out = os.path.join(HERE, "智取櫃_期末簡報.pptx")
prs.save(out)
print("saved", out, len(prs.slides.__iter__.__self__._sldIdLst), "slides")
