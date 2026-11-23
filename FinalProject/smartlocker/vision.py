"""影像前處理 + DigitCNN 推論（ONNX Runtime）。

整條管線：畫布影像 → 二值化 → 切出每個數字 → 轉成 MNIST 格式 (28x28) → CNN → 機率
"""
import base64
import os
import threading
import time

import cv2
import numpy as np
import onnxruntime as ort

from .config import MODEL_DIR

MODEL_PATH = os.path.join(MODEL_DIR, "digit_cnn.onnx")


# ------------------------------------------------------------------ 前處理
def decode_image(data_url: str) -> np.ndarray:
    """把瀏覽器送來的 PNG dataURL 轉成灰階陣列（黑底白字，uint8）。"""
    b64 = data_url.split(",", 1)[-1]
    buf = np.frombuffer(base64.b64decode(b64), dtype=np.uint8)
    img = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise ValueError("影像解碼失敗")
    if max(img.shape) > 1200:  # 避免超大圖拖慢樹莓派
        s = 1200 / max(img.shape)
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return img


def segment(gray: np.ndarray, merge: bool = True) -> list:
    """用連通元件把一排手寫數字切開，回傳由左到右的外框 [x, y, w, h]。"""
    h, w = gray.shape
    _, binary = cv2.threshold(gray, 60, 255, cv2.THRESH_BINARY)
    n, _, stats, _ = cv2.connectedComponentsWithStats(binary, connectivity=8)
    min_area = max(12, h * w * 0.0004)
    boxes = [[int(s[0]), int(s[1]), int(s[2]), int(s[3])] for s in stats[1:n] if s[4] >= min_area]
    boxes.sort(key=lambda b: b[0])
    if not merge:
        return boxes
    # 同一個數字可能被寫成兩筆不相連（例如 5 的上橫、4 的直豎）：水平方向重疊夠多就合併
    changed = True
    while changed:
        changed = False
        for i in range(len(boxes) - 1):
            a, b = boxes[i], boxes[i + 1]
            overlap = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
            if overlap > 0.35 * min(a[2], b[2]):
                x0, y0 = min(a[0], b[0]), min(a[1], b[1])
                x1, y1 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
                boxes[i:i + 2] = [[x0, y0, x1 - x0, y1 - y0]]
                changed = True
                break
    # 濾掉相對太小的雜點（例如不小心點到）
    if boxes:
        max_h = max(b[3] for b in boxes)
        boxes = [b for b in boxes if b[3] >= 0.25 * max_h or b[2] >= 0.25 * max_h]
    return boxes


def to_mnist(gray: np.ndarray, box=None, mode: str = "full") -> np.ndarray:
    """把一個數字轉成 MNIST 格式的 28x28 float32 (0~1)。

    mode:
      full  裁切外框 → 長邊縮到 20px → 依「質心」置中（與 MNIST 製作方式相同）
      bbox  裁切外框 → 長邊縮到 20px → 依外框置中
      raw   不做任何處理，整張畫布直接縮成 28x28（用來示範前處理的重要性）
    """
    if mode == "raw" or box is None:
        return cv2.resize(gray, (28, 28), interpolation=cv2.INTER_AREA).astype(np.float32) / 255
    x, y, w, h = box
    crop = gray[y:y + h, x:x + w]
    s = 20.0 / max(w, h)
    nw, nh = max(1, round(w * s)), max(1, round(h * s))
    small = cv2.resize(crop, (nw, nh), interpolation=cv2.INTER_AREA).astype(np.float32)
    if small.max() > 0:
        small *= 255.0 / small.max()   # 細筆畫縮小後會變淡，拉回滿亮度
    out = np.zeros((28, 28), np.float32)
    if mode == "full" and small.sum() > 0:
        m = cv2.moments(small)
        cx, cy = m["m10"] / m["m00"], m["m01"] / m["m00"]
        ox, oy = round(14 - cx), round(14 - cy)
    else:
        ox, oy = (28 - nw) // 2, (28 - nh) // 2
    ox, oy = int(np.clip(ox, 0, 28 - nw)), int(np.clip(oy, 0, 28 - nh))
    out[oy:oy + nh, ox:ox + nw] = small
    return out / 255


def perturb(img28: np.ndarray, rotate: float = 0, noise: float = 0, shift: int = 0, seed: int = 0) -> np.ndarray:
    """對 28x28 輸入加上旋轉 / 雜訊 / 平移，讓使用者觀察模型有多耐操。"""
    out = img28
    if rotate or shift:
        M = cv2.getRotationMatrix2D((13.5, 13.5), -rotate, 1.0)
        M[0, 2] += shift
        out = cv2.warpAffine(out, M, (28, 28), flags=cv2.INTER_LINEAR)
    if noise > 0:
        rng = np.random.default_rng(seed)
        out = out + rng.normal(0, noise, out.shape).astype(np.float32)
    return np.clip(out, 0, 1).astype(np.float32)


# ------------------------------------------------------------------ 推論
class DigitModel:
    def __init__(self):
        self._lock = threading.Lock()
        self._sess = None
        self._mtime = 0
        self.latencies = []
        self.reload()

    @property
    def ready(self):
        return self._sess is not None

    def reload(self):
        """模型檔有更新（例如微調完成）就重新載入。"""
        if not os.path.exists(MODEL_PATH):
            return False
        m = os.path.getmtime(MODEL_PATH)
        if m == self._mtime:
            return False
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        sess = ort.InferenceSession(MODEL_PATH, opts, providers=["CPUExecutionProvider"])
        with self._lock:
            self._sess, self._mtime = sess, m
        return True

    def infer(self, batch: np.ndarray, with_maps: bool = False):
        """batch: (N,28,28) float32 0~1。回傳 (probs, conv1, conv2, 毫秒)。"""
        self.reload()
        if not self.ready:
            raise RuntimeError("模型尚未訓練：請先執行 python training/train_mnist.py")
        x = np.ascontiguousarray(batch, dtype=np.float32).reshape(-1, 1, 28, 28)
        outs = ["probs", "conv1", "conv2"] if with_maps else ["probs"]
        t0 = time.perf_counter()
        with self._lock:
            res = self._sess.run(outs, {"image": x})
        ms = (time.perf_counter() - t0) * 1000
        self.latencies = (self.latencies + [ms / len(x)])[-200:]
        return (res[0], res[1], res[2], ms) if with_maps else (res[0], None, None, ms)

    def saliency(self, img28: np.ndarray, cls: int) -> np.ndarray:
        """遮擋法：拿一塊 6x6 的黑布到處遮，看哪裡被遮住時信心掉最多 → 模型最在意的區域。"""
        k, stride = 6, 2
        pos = [(y, x) for y in range(0, 28 - k + 1, stride) for x in range(0, 28 - k + 1, stride)]
        batch = np.repeat(img28[None], len(pos), 0)
        for i, (y, x) in enumerate(pos):
            batch[i, y:y + k, x:x + k] = 0
        base = self.infer(img28[None])[0][0, cls]
        probs = self.infer(batch)[0][:, cls]
        heat, cnt = np.zeros((28, 28), np.float32), np.zeros((28, 28), np.float32)
        for (y, x), p in zip(pos, probs):
            heat[y:y + k, x:x + k] += max(0.0, base - p)
            cnt[y:y + k, x:x + k] += 1
        heat /= np.maximum(cnt, 1)
        return heat / heat.max() if heat.max() > 1e-6 else heat

    def benchmark(self, n: int = 100):
        x = np.random.rand(1, 28, 28).astype(np.float32)
        self.infer(x)
        t = []
        for _ in range(n):
            t0 = time.perf_counter()
            self.infer(x)
            t.append((time.perf_counter() - t0) * 1000)
        t.sort()
        return {"mean_ms": round(sum(t) / n, 3), "p50_ms": round(t[n // 2], 3), "p95_ms": round(t[int(n * .95)], 3)}


def maps_to_b64(fm: np.ndarray) -> str:
    """特徵圖 (C,H,W) 各自正規化成 0~255 後打包成 base64，網頁再畫成小圖。"""
    c = fm.shape[0]
    flat = fm.reshape(c, -1)
    mx = flat.max(1, keepdims=True)
    q = (flat / np.maximum(mx, 1e-6) * 255).astype(np.uint8)
    return base64.b64encode(q.tobytes()).decode()


def recognize(model: DigitModel, data_url: str, mode: str = "code", prep: str = "full",
              rotate: float = 0, noise: float = 0, shift: int = 0,
              maps: bool = False, saliency: bool = False) -> dict:
    """辨識畫布內容。mode=code 會切成多個數字；mode=single 把整張畫布視為一個數字。"""
    t0 = time.perf_counter()
    gray = decode_image(data_url)
    boxes = segment(gray)
    if mode == "single" and boxes:
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)
        boxes = [[x0, y0, x1 - x0, y1 - y0]]
    boxes = boxes[:8]
    result = {"width": int(gray.shape[1]), "height": int(gray.shape[0]), "digits": [], "code": ""}
    if not boxes:
        result["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
        return result
    imgs = np.stack([perturb(to_mnist(gray, b, prep), rotate, noise, shift, seed=i) for i, b in enumerate(boxes)])
    probs, f1, f2, ms = model.infer(imgs, with_maps=maps)
    for i, b in enumerate(boxes):
        p = probs[i]
        order = np.argsort(p)[::-1]
        d = {"box": b, "digit": int(order[0]), "conf": round(float(p[order[0]]), 4),
             "second": int(order[1]), "probs": [round(float(v), 4) for v in p],
             "pixels": (imgs[i] * 255).astype(np.uint8).flatten().tolist()}
        if maps:
            d["conv1"], d["conv2"] = maps_to_b64(f1[i]), maps_to_b64(f2[i])
        if saliency:
            d["saliency"] = (model.saliency(imgs[i], int(order[0])) * 255).astype(np.uint8).flatten().tolist()
        result["digits"].append(d)
    result["code"] = "".join(str(d["digit"]) for d in result["digits"])
    result["infer_ms"] = round(ms, 2)
    result["total_ms"] = round((time.perf_counter() - t0) * 1000, 2)
    return result
