"""把 docs/figures.html 裡的每張圖輸出成 PNG，並用 metrics.json 畫訓練曲線。
    python docs/render_figures.py
"""
import json
import os

from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "img")
os.makedirs(OUT, exist_ok=True)

with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    page = b.new_page(viewport={"width": 1700, "height": 1000})
    page.goto("file://" + os.path.join(HERE, "figures.html"))
    page.wait_for_timeout(800)
    for el in page.locator("section.fig").all():
        name = el.get_attribute("id")
        el.screenshot(path=os.path.join(OUT, f"fig_{name}.png"))
        print("fig", name)
    b.close()

mpath = os.path.join(os.path.dirname(HERE), "models", "metrics.json")
if os.path.exists(mpath):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager
    f = os.path.join(os.path.dirname(HERE), "data", "NotoSansTC-Medium.ttf")   # 固定字重的中文字型
    if not os.path.exists(f):
        f = os.path.expanduser("~/.local/share/fonts/NotoSansTC.ttf")
    if os.path.exists(f):
        font_manager.fontManager.addfont(f)
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=f).get_name()
    plt.rcParams.update({"font.size": 15, "axes.spines.top": False, "axes.spines.right": False,
                         "figure.facecolor": "#f4f3ee", "axes.facecolor": "#ffffff"})
    m = json.load(open(mpath))
    ep = [h["epoch"] for h in m["history"]]
    fig, ax = plt.subplots(1, 2, figsize=(16, 6.2), dpi=100)
    ax[0].plot(ep, [h["train_acc"] * 100 for h in m["history"]], "o-", color="#b7791f", lw=3, label="訓練（有加擾動，所以比較低）")
    ax[0].plot(ep, [h["test_acc"] * 100 for h in m["history"]], "o-", color="#0b6e69", lw=3, label="測試（沒看過的 1 萬張）")
    ax[0].set_title("準確率 (%)：越高越好", loc="left", fontweight="bold")
    ax[0].set_xlabel("訓練回合"); ax[0].legend(frameon=False, loc="lower right"); ax[0].grid(alpha=.25)
    ax[0].set_ylim(min(90, min(h["train_acc"] for h in m["history"]) * 100 - 2), 100.3)
    ax[0].annotate(f"最後測試準確率 {m['test_acc'] * 100:.2f}%", (ep[-1], m["test_acc"] * 100), textcoords="offset points",
                   xytext=(-6, -95), ha="right", fontsize=24, fontweight="bold", color="#0b6e69")
    ax[1].plot(ep, [h["train_loss"] for h in m["history"]], "o-", color="#c2371c", lw=3)
    ax[1].set_title("Loss：越低代表錯得越少", loc="left", fontweight="bold")
    ax[1].set_xlabel("訓練回合"); ax[1].grid(alpha=.25)
    fig.tight_layout(pad=2)
    fig.savefig(os.path.join(OUT, "fig_training.png"))
    print("fig training")

    import numpy as np
    cm = np.array(m["confusion"])
    fig, ax = plt.subplots(figsize=(8, 7.4), dpi=100)
    off = cm.copy(); np.fill_diagonal(off, 0)
    ax.imshow(np.where(np.eye(10) > 0, 0, off), cmap="Reds", vmin=0, vmax=max(off.max(), 1))
    for i in range(10):
        ax.add_patch(plt.Rectangle((i - .5, i - .5), 1, 1, color="#0b6e69"))
        for j in range(10):
            if cm[i, j]:
                ax.text(j, i, cm[i, j], ha="center", va="center", fontsize=12,
                        color="white" if i == j or off[i, j] > off.max() * .5 else "#1b2126")
    ax.set_xticks(range(10)); ax.set_yticks(range(10))
    ax.set_xlabel("模型回答"); ax.set_ylabel("正確答案")
    ax.set_title("混淆矩陣：綠色是答對，紅色是搞混", loc="left", fontweight="bold")
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "fig_confusion.png"))
    print("fig confusion")
