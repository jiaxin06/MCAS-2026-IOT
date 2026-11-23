"""訓練 DigitCNN（MNIST）並匯出 ONNX 給樹莓派推論。

用法：
    python training/train_mnist.py --epochs 6

同一份程式可在 Colab（GPU）或樹莓派（CPU）執行，輸出：
    models/digit_cnn.pt      PyTorch 權重（微調用）
    models/digit_cnn.onnx    部署用模型（ONNX Runtime 推論）
    models/metrics.json      訓練曲線、測試準確率、混淆矩陣（展示網頁讀取）
"""
import argparse
import json
import os
import sys
import time

import numpy as np
import torch
import torch.nn.functional as F

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from model_def import MNIST_MEAN, MNIST_STD, DigitCNN, augment, export_onnx  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load_mnist():
    """回傳 (x_train, y_train, x_test, y_test)，x 為 uint8 (N,28,28)。首次會自動下載並快取。"""
    cache = os.path.join(ROOT, "data", "mnist.npz")
    if os.path.exists(cache):
        d = np.load(cache)
        return d["xtr"], d["ytr"], d["xte"], d["yte"]
    from torchvision import datasets
    raw = os.path.join(ROOT, "data", "mnist_raw")
    tr = datasets.MNIST(raw, train=True, download=True)
    te = datasets.MNIST(raw, train=False, download=True)
    xtr, ytr = tr.data.numpy(), tr.targets.numpy()
    xte, yte = te.data.numpy(), te.targets.numpy()
    np.savez_compressed(cache, xtr=xtr, ytr=ytr, xte=xte, yte=yte)
    return xtr, ytr, xte, yte


def norm(x):
    return (x - MNIST_MEAN) / MNIST_STD


@torch.no_grad()
def evaluate(model, x, y, bs=1000):
    """x: float tensor (N,1,28,28) 0~1。回傳 (accuracy, 混淆矩陣 10x10)。"""
    model.eval()
    cm = np.zeros((10, 10), dtype=int)
    for i in range(0, len(x), bs):
        pred = model(norm(x[i:i + bs])).argmax(1)
        for t, p in zip(y[i:i + bs].tolist(), pred.tolist()):
            cm[t, p] += 1
    return float(np.trace(cm) / max(cm.sum(), 1)), cm


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=6)
    ap.add_argument("--batch", type=int, default=128)
    ap.add_argument("--lr", type=float, default=2e-3)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()

    torch.manual_seed(args.seed)
    np.random.seed(args.seed)
    xtr, ytr, xte, yte = load_mnist()
    xtr = torch.from_numpy(xtr).float().div(255).unsqueeze(1)
    xte = torch.from_numpy(xte).float().div(255).unsqueeze(1)
    ytr, yte = torch.from_numpy(ytr).long(), torch.from_numpy(yte).long()
    print(f"train={len(xtr)} test={len(xte)} threads={torch.get_num_threads()}", flush=True)

    model = DigitCNN()
    n_params = sum(p.numel() for p in model.parameters())
    steps = args.epochs * ((len(xtr) + args.batch - 1) // args.batch)
    opt = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.OneCycleLR(opt, max_lr=args.lr, total_steps=steps)

    history, t0 = [], time.time()
    for ep in range(1, args.epochs + 1):
        model.train()
        perm = torch.randperm(len(xtr))
        loss_sum = correct = seen = 0
        for i in range(0, len(xtr), args.batch):
            idx = perm[i:i + args.batch]
            xb, yb = augment(xtr[idx]), ytr[idx]
            out = model(norm(xb))
            loss = F.cross_entropy(out, yb, label_smoothing=0.05)
            opt.zero_grad()
            loss.backward()
            opt.step()
            sched.step()
            loss_sum += loss.item() * len(idx)
            correct += (out.argmax(1) == yb).sum().item()
            seen += len(idx)
        acc, cm = evaluate(model, xte, yte)
        history.append({"epoch": ep, "train_loss": round(loss_sum / seen, 4),
                        "train_acc": round(correct / seen, 4), "test_acc": round(acc, 4),
                        "elapsed_s": round(time.time() - t0, 1)})
        print(json.dumps(history[-1]), flush=True)

    os.makedirs(os.path.join(ROOT, "models"), exist_ok=True)
    torch.save(model.state_dict(), os.path.join(ROOT, "models", "digit_cnn.pt"))
    torch.save(model.state_dict(), os.path.join(ROOT, "models", "digit_cnn_base.pt"))
    export_onnx(model, os.path.join(ROOT, "models", "digit_cnn.onnx"))

    # 找出測試集中「錯得最有把握」的樣本，給展示網頁做錯誤分析
    model.eval()
    with torch.no_grad():
        probs = F.softmax(model(norm(xte)), 1)
    pred = probs.argmax(1)
    wrong = (pred != yte).nonzero().flatten()
    wrong = wrong[probs[wrong].max(1).values.argsort(descending=True)][:24]
    mistakes = [{"true": int(yte[i]), "pred": int(pred[i]), "conf": round(float(probs[i].max()), 3),
                 "pixels": (xte[i, 0] * 255).byte().flatten().tolist()} for i in wrong]

    metrics = {
        "model": "DigitCNN", "params": n_params, "dataset": "MNIST (60k train / 10k test)",
        "epochs": args.epochs, "batch": args.batch, "lr": args.lr,
        "test_acc": history[-1]["test_acc"], "train_time_s": history[-1]["elapsed_s"],
        "trained_on": "Raspberry Pi 4 (CPU)" if not torch.cuda.is_available() else "GPU",
        "history": history, "confusion": cm.tolist(), "mistakes": mistakes,
        "trained_at": time.strftime("%Y-%m-%d %H:%M"),
    }
    with open(os.path.join(ROOT, "models", "metrics.json"), "w") as f:
        json.dump(metrics, f)
    print(f"done: test_acc={metrics['test_acc']} params={n_params}", flush=True)


if __name__ == "__main__":
    main()
