"""測試用的「機器手寫」：用折線近似 0~9 的筆畫，讓自動化測試可以在畫布上寫字。"""
import math
import random

DIGITS = {
    0: [[(0.5 + 0.3 * math.sin(t / 20 * 2 * math.pi), 0.5 - 0.44 * math.cos(t / 20 * 2 * math.pi)) for t in range(21)]],
    1: [[(0.36, 0.22), (0.52, 0.05), (0.52, 0.95)]],
    2: [[(0.2, 0.27), (0.33, 0.1), (0.55, 0.05), (0.75, 0.14), (0.8, 0.32), (0.66, 0.52), (0.2, 0.95), (0.85, 0.95)]],
    3: [[(0.22, 0.12), (0.5, 0.05), (0.76, 0.14), (0.76, 0.34), (0.45, 0.48), (0.76, 0.6), (0.8, 0.8), (0.55, 0.95), (0.2, 0.86)]],
    4: [[(0.3, 0.05), (0.18, 0.6), (0.9, 0.6)], [(0.68, 0.22), (0.68, 0.96)]],
    5: [[(0.8, 0.06), (0.28, 0.06), (0.23, 0.45), (0.5, 0.4), (0.76, 0.5), (0.82, 0.72), (0.65, 0.92), (0.4, 0.96), (0.2, 0.86)]],
    6: [[(0.72, 0.06), (0.42, 0.28), (0.25, 0.58), (0.27, 0.82), (0.48, 0.95), (0.72, 0.84), (0.76, 0.66), (0.56, 0.52), (0.3, 0.6)]],
    7: [[(0.15, 0.08), (0.85, 0.08), (0.62, 0.45), (0.45, 0.95)]],
    8: [[(0.5, 0.48), (0.27, 0.32), (0.3, 0.12), (0.5, 0.05), (0.7, 0.12), (0.73, 0.32), (0.5, 0.48),
         (0.24, 0.68), (0.3, 0.88), (0.5, 0.95), (0.7, 0.88), (0.76, 0.68), (0.5, 0.48)]],
    9: [[(0.76, 0.28), (0.55, 0.06), (0.3, 0.14), (0.25, 0.36), (0.48, 0.5), (0.74, 0.36), (0.78, 0.1), (0.74, 0.55), (0.66, 0.95)]],
}


def _dense(pts, step=0.03):
    out = [pts[0]]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        n = max(1, int(math.hypot(x1 - x0, y1 - y0) / step))
        out += [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n) for i in range(1, n + 1)]
    return out


def digit_strokes(d, x, y, w, h, jitter=0.012, rng=None):
    """回傳數字 d 的筆畫（像素座標），畫在左上角 (x,y)、寬 w 高 h 的框裡。"""
    rng = rng or random
    sx, sy = 1 + rng.uniform(-.08, .08), 1 + rng.uniform(-.08, .08)
    slant = rng.uniform(-.12, .12)
    res = []
    for s in DIGITS[d]:
        pts = []
        for px, py in _dense(s):
            px = (px - .5) * sx + .5 + (0.5 - py) * slant + rng.uniform(-jitter, jitter)
            py = (py - .5) * sy + .5 + rng.uniform(-jitter, jitter)
            pts.append((x + px * w, y + py * h))
        res.append(pts)
    return res


def draw(page, selector, strokes):
    """在 Playwright 的頁面上用滑鼠把筆畫畫出來。"""
    box = page.locator(selector).bounding_box()
    for s in strokes:
        page.mouse.move(box["x"] + s[0][0], box["y"] + s[0][1])
        page.mouse.down()
        for px, py in s[1:]:
            page.mouse.move(box["x"] + px, box["y"] + py)
        page.mouse.up()
