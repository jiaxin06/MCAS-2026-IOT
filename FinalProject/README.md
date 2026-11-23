# 智取櫃 SmartLocker

智慧物聯網期末專題：**用手寫取件碼開鎖的 AIoT 取物櫃**，整套跑在一台樹莓派 4 上。

外送員寄放 → 關門時自動產生取件碼、傳簡訊給收件人 → 收件人走到櫃子前，超音波發現他 → 用手機在網頁上手寫 4 位數取件碼 → 樹莓派上的 CNN 認字 → 對了就亮綠燈開鎖。

![情境](docs/img/fig_scenario.png)

## 一分鐘跑起來

```bash
./run.sh
```

第一次會自動建虛擬環境、裝套件、訓練模型（樹莓派 4 約 12 分鐘）。之後打開：

| 頁面 | 網址 | 做什麼 |
|---|---|---|
| 取件頁 | `http://<樹莓派IP>:3000/` | 手機開，手寫取件碼；外送員切到「寄放包裹」 |
| AI 實驗室 | `/lab` | 即時辨識、調參數、看特徵圖、微調模型 |
| 模擬手機 | `/phone` | 假裝是收件人的手機：輸入電話，看收到的取件碼簡訊 |
| 管理儀表板 | `/dashboard` | 數位分身、使用統計、待取包裹、外送員、簡訊、AI 助理（密碼預設 `1234`） |

**沒接任何硬體也能完整操作**：預設 `HW_MODE=sim`，超音波用網頁上的拉桿模擬，LED／七段顯示器／蜂鳴器會畫在儀表板的「數位分身」上。

## 包裹怎麼進來（取件碼從哪來）

![寄放流程](docs/img/fig_deposit.png)

1. 外送員在取件頁上方切到「寄放包裹」，填收件人姓名、手機
2. 手寫 4 位數**外送員代碼**。每位外送員各自一組，管理員在儀表板的「外送員」卡片新增／停用（第一次啟動會用 `.env` 的 `COURIER_CODE` 建一位預設外送員，`2468`）。寫錯算錯誤次數
3. 門開了放進包裹，按「包裹放好了，關門」或等倒數
4. **關門的那一刻**系統自動產生一次性取件碼，通知收件人。外送員看不到取件碼；事件紀錄會記下是哪位外送員放的

管理員也可以在儀表板或請 AI 助理手動發碼。

## 收件人怎麼拿到取件碼

| 方式 | 怎麼設定 | 適合 |
|---|---|---|
| **模擬手機頁** `/phone` | 預設開著（`PHONE_SIM=1`）。打開後輸入外送員填的電話，就看到傳給這支電話的簡訊 | 測試、Demo（手機開這頁當收件人） |
| **Telegram 推播** | 跟 @BotFather 開一個機器人拿 token → 傳一句話給它 → `./venv/bin/python -m smartlocker.notify` 查 chat id → 填進 `.env` 的 `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` | Demo 時讓你自己的手機真的「叮」一聲 |
| 真的簡訊 | 在 `Store.notify()` 接簡訊商的 API（要付費） | 正式上線 |

每則通知也都會記在儀表板的「簡訊通知」卡片，有推播的會標「已推播 Telegram」。正式上線記得把 `PHONE_SIM` 改成 `0`。

## 只有一顆綠色 LED

| 綠燈 | 意思 | 七段顯示器 |
|---|---|---|
| 熄滅 | 待機／等待輸入 | `----` |
| 恆亮 | 開鎖中 | `OPEN` |
| 快閃 | 輸入錯誤（1.5 秒） | `Err` |
| 慢閃 | 錯太多次，鎖定中 | `L 27` |

## 接上實體硬體

1. 照下表接線（BCM 編號，沿用課堂 Lab 的接法）
2. 把 `.env` 的 `HW_MODE` 改成 `auto`，重新啟動

| 裝置 | 腳位 |
|---|---|
| 綠色 LED（唯一一顆） | GPIO 18（長腳接 GPIO，短腳串 220Ω 到 GND） |
| 無源蜂鳴器 | GPIO 12 |
| TM1637 七段顯示器 | CLK 23 / DIO 24 |
| HC-SR04 超音波 | TRIG 5 / ECHO 6（ECHO 要分壓到 3.3V） |

`auto` 模式下，超音波讀不到就自動退回模擬值，網頁上會標示「實體感測器／模擬值」。

### 接線

![接線圖](docs/img/fig_wiring.png)

| 裝置 | 裝置的腳 | 接到樹莓派 pin（實體編號） | GPIO（程式用） |
|---|---|---|---|
| 綠色 LED | 長腳 (+) | pin 12 | GPIO18 |
|  | 短腳 (−) → 220Ω 電阻 | pin 14 | GND |
| 無源蜂鳴器 | + | pin 32 | GPIO12 |
|  | − | pin 34 | GND |
| TM1637 七段顯示器 | VCC | pin 17 | 3.3V |
|  | GND | pin 20 | GND |
|  | CLK | pin 16 | GPIO23 |
|  | DIO | pin 18 | GPIO24 |
| HC-SR04 超音波 | VCC | pin 4 | 5V |
|  | GND | pin 39 | GND |
|  | TRIG | pin 29 | GPIO5 |
|  | ECHO → 1kΩ → ● ，● → 2kΩ → GND | ● 接 pin 31 | GPIO6 |

- **ECHO 一定要分壓**：HC-SR04 的 ECHO 輸出 5V，直接接會傷樹莓派。1kΩ＋2kΩ 分壓後約 3.3V。
- pin 1 是排針上**方形焊點**那顆，在遠離 USB 孔的那一端。
- 蜂鳴器如果是三腳模組：VCC → pin 1（3.3V）、I/O → pin 32、GND → pin 34。
- 腳位都能在 `.env` 改（填 GPIO 編號）。接好後用 `HW_MODE=auto ./run.sh` 啟動，儀表板上的感測器卡片會從「模擬值」變成「實體感測器」。

## 資料夾

```
app.py                  Flask 主程式（頁面、API、WebSocket）
smartlocker/
  config.py             腳位、可調參數
  hardware.py           LED / 蜂鳴器 / 七段顯示器 / 超音波（實體＋模擬）
  vision.py             前處理（切字、縮放、置中）＋ ONNX 推論
  locker.py             狀態機、寄放流程、取件碼、外送員、簡訊、統計（SQLite）
  notify.py             Telegram 推播（選用）
  agent.py              AI 助理（LLM 工具呼叫：包裹管家、安全警衛、辨識健檢、營運報告）
training/
  train_mnist.py        訓練 DigitCNN → 匯出 ONNX
  finetune.py           用自己蒐集的筆跡微調
  SmartLocker_MNIST_Colab.ipynb   同一份訓練流程的 Colab 版
templates/ static/      三個頁面
tests/e2e.py            用真的瀏覽器跑完整流程的自動化測試
docs/                   計畫書、簡報、報告用圖
```

## AI 助理（選用）

在 `.env` 填 `LLM_API_KEY`（Groq，Lab6 用過的那把）。它可以：

- **包裹管家**：「有哪些包裹還沒被領？超過期限的幫我發提醒」→ 自己寫簡訊送出
- **安全警衛**：「最近有沒有人在亂試取件碼？」
- **辨識健檢**：「辨識準不準？需要微調模型嗎？」（看字寫不清楚、要重寫的比例）
- **營運報告**：「整理一份今天的使用報告」
- 遠端開鎖、重設、調參數

想用樹莓派本地模型就把 `LLM_BASE_URL` 指到 Ollama：

```
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=qwen2.5:1.5b
```

## 測試

```bash
./venv/bin/pip install playwright requests
./venv/bin/python tests/e2e.py     # 網站要先跑起來
```

## 文件

- [專案開發計畫書](docs/專案開發計畫書.md)
- [期末簡報](docs/智取櫃_期末簡報.pptx)
