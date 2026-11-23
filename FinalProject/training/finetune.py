"""用使用者在網頁上蒐集的手寫樣本微調 DigitCNN（在樹莓派上直接跑）。

重點：
  * 混入一部分 MNIST 一起訓練（replay），避免「學了新的、忘了舊的」。
  * 留 20% 使用者樣本不參與訓練，拿來比較微調前後的準確率。
  * 如果微調後 MNIST 準確率掉超過 1 個百分點，就放棄這次更新。
每個階段會印出一行 JSON，網頁用來顯示進度。
"""
import argparse
import json
import os
import shutil
import sqlite3
import sys
import time

import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from model_def import DigitCNN, augment, export_onnx  # noqa: E402
from train_mnist import ROOT, evaluate, load_mnist, norm  # noqa: E402

M = os.path.join(ROOT, "models")


def say(**kw):
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def publish(model):
    """先寫到暫存檔再改名，網站不會讀到寫一半的模型。"""
    torch.save(model.state_dict(), os.path.join(M, "digit_cnn.pt"))
    tmp = os.path.join(M, "digit_cnn.tmp.onnx")
    export_onnx(model, tmp)
    os.replace(tmp, os.path.join(M, "digit_cnn.onnx"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=4)
    ap.add_argument("--lr", type=float, default=5e-4)
    ap.add_argument("--replay", type=int, default=3000)
    ap.add_argument("--reset", action="store_true", help="還原成原始 MNIST 模型")
    args = ap.parse_args()
    report_path = os.path.join(M, "finetune_report.json")

    model = DigitCNN()
    if args.reset:
        model.load_state_dict(torch.load(os.path.join(M, "digit_cnn_base.pt")))
        publish(model)
        if os.path.exists(report_path):
            os.remove(report_path)
        say(stage="done", message="已還原成原始模型")
        return

    torch.manual_seed(0)
    db = sqlite3.connect(os.path.join(ROOT, "data", "locker.db"))
    rows = db.execute("SELECT label, pixels FROM samples").fetchall()
    if len(rows) < 10:
        say(stage="error", message=f"樣本只有 {len(rows)} 筆，至少要 10 筆才能微調")
        sys.exit(1)
    ux = torch.tensor(np.stack([np.frombuffer(r[1], np.uint8) for r in rows])).float().div(255).view(-1, 1, 28, 28)
    uy = torch.tensor([r[0] for r in rows]).long()
    perm = torch.randperm(len(ux))
    n_hold = len(ux) // 5 if len(ux) >= 20 else 0
    hold, tr = perm[:n_hold], perm[n_hold:]

    xtr, ytr, xte, yte = load_mnist()
    xte = torch.from_numpy(xte).float().div(255).unsqueeze(1)
    yte = torch.from_numpy(yte).long()
    model.load_state_dict(torch.load(os.path.join(M, "digit_cnn.pt")))

    eval_x, eval_y = (ux[hold], uy[hold]) if n_hold else (ux, uy)
    before = {"mnist": evaluate(model, xte, yte)[0], "user": evaluate(model, eval_x, eval_y)[0]}
    say(stage="before", **before, samples=len(ux), holdout=n_hold)

    ridx = np.random.default_rng(0).choice(len(xtr), args.replay, replace=False)
    rx = torch.from_numpy(xtr[ridx]).float().div(255).unsqueeze(1)
    ry = torch.from_numpy(ytr[ridx]).long()
    rep = max(1, args.replay // (2 * len(tr)))          # 使用者樣本重複到約佔 1/3
    X = torch.cat([rx] + [ux[tr]] * rep)
    Y = torch.cat([ry] + [uy[tr]] * rep)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    t0 = time.time()
    for ep in range(1, args.epochs + 1):
        model.train()
        p = torch.randperm(len(X))
        tot = 0.0
        for i in range(0, len(X), 64):
            idx = p[i:i + 64]
            loss = F.cross_entropy(model(norm(augment(X[idx], 0.7))), Y[idx])
            opt.zero_grad()
            loss.backward()
            opt.step()
            tot += loss.item() * len(idx)
        say(stage="epoch", epoch=ep, epochs=args.epochs, loss=round(tot / len(X), 4),
            user=round(evaluate(model, eval_x, eval_y)[0], 4))

    after = {"mnist": evaluate(model, xte, yte)[0], "user": evaluate(model, eval_x, eval_y)[0]}
    accepted = after["mnist"] >= before["mnist"] - 0.01
    if accepted:
        publish(model)
    report = {"before": before, "after": after, "accepted": accepted, "samples": len(ux),
              "holdout": n_hold, "epochs": args.epochs, "seconds": round(time.time() - t0, 1),
              "at": time.strftime("%Y-%m-%d %H:%M")}
    with open(report_path, "w") as f:
        json.dump(report, f)
    say(stage="done", **report,
        message="微調完成，新模型已上線" if accepted else "MNIST 準確率掉太多，這次不更新模型")


if __name__ == "__main__":
    main()
