"""DigitCNN — 手寫數字辨識模型定義（訓練、微調、匯出共用）。

架構刻意維持在課程 Week 12「手寫數字辨識」的範圍內：
兩層卷積 + 兩層全連接，約 10 萬個參數，樹莓派 4 上單張推論 < 5 ms。
"""
import torch
import torch.nn as nn
import torch.nn.functional as F

MNIST_MEAN, MNIST_STD = 0.1307, 0.3081


class DigitCNN(nn.Module):
    def __init__(self, dropout: float = 0.3):
        super().__init__()
        self.conv1 = nn.Conv2d(1, 16, 3, padding=1)   # 28x28 -> 28x28
        self.conv2 = nn.Conv2d(16, 32, 3, padding=1)  # 14x14 -> 14x14
        self.fc1 = nn.Linear(32 * 7 * 7, 64)
        self.drop = nn.Dropout(dropout)
        self.fc2 = nn.Linear(64, 10)

    def features(self, x):
        """回傳 (logits, conv1 特徵圖, conv2 特徵圖)，特徵圖給網頁視覺化用。"""
        f1 = F.relu(self.conv1(x))
        x = F.max_pool2d(f1, 2)
        f2 = F.relu(self.conv2(x))
        x = F.max_pool2d(f2, 2)
        x = self.drop(F.relu(self.fc1(x.flatten(1))))
        return self.fc2(x), f1, f2

    def forward(self, x):
        return self.features(x)[0]


class ExportWrapper(nn.Module):
    """匯出 ONNX 時把正規化包進模型：輸入為 0~1 的 28x28 灰階（黑底白字）。"""

    def __init__(self, model: DigitCNN):
        super().__init__()
        self.model = model

    def forward(self, x):
        logits, f1, f2 = self.model.features((x - MNIST_MEAN) / MNIST_STD)
        return F.softmax(logits, dim=1), f1, f2


def export_onnx(model: DigitCNN, path: str):
    model.eval()
    dummy = torch.zeros(1, 1, 28, 28)
    torch.onnx.export(
        ExportWrapper(model), dummy, path,
        input_names=["image"], output_names=["probs", "conv1", "conv2"],
        dynamic_axes={"image": {0: "n"}, "probs": {0: "n"}, "conv1": {0: "n"}, "conv2": {0: "n"}},
        opset_version=17, dynamo=False,
    )


def augment(x: torch.Tensor, strength: float = 1.0) -> torch.Tensor:
    """整批隨機仿射 + 筆畫粗細變化。x: (N,1,28,28)，值域 0~1。

    MNIST 是筆寫掃描，網頁畫布是觸控/滑鼠筆畫；用增強縮小兩者的差距。
    """
    n = x.shape[0]
    ang = (torch.rand(n) - 0.5) * 2 * 0.26 * strength          # ±15°
    scale = 1 + (torch.rand(n) - 0.5) * 2 * 0.15 * strength    # 0.85~1.15
    shear = (torch.rand(n) - 0.5) * 2 * 0.20 * strength
    tx = (torch.rand(n) - 0.5) * 2 * 0.12 * strength           # 約 ±1.7 px
    ty = (torch.rand(n) - 0.5) * 2 * 0.12 * strength
    cos, sin = torch.cos(ang) / scale, torch.sin(ang) / scale
    theta = torch.stack([
        torch.stack([cos, -sin + shear, tx], 1),
        torch.stack([sin, cos, ty], 1),
    ], 1)
    grid = F.affine_grid(theta, x.shape, align_corners=False)
    x = F.grid_sample(x, grid, align_corners=False, padding_mode="zeros")
    # 筆畫粗細：1/4 變粗（膨脹）、1/4 變細（侵蝕）、其餘不變
    r = torch.rand(n)
    thick = F.max_pool2d(x, 3, 1, 1)
    thin = -F.max_pool2d(-x, 2, 1, 0)
    thin = F.pad(thin, (0, 1, 0, 1))
    x = torch.where((r < 0.25).view(-1, 1, 1, 1), thick, x)
    x = torch.where((r > 0.75).view(-1, 1, 1, 1), thin, x)
    return x.clamp(0, 1)
