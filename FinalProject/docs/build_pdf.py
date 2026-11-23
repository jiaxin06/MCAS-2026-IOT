"""把計畫書 Markdown 轉成排版好的 PDF（方便直接繳交）。
    python docs/build_pdf.py
"""
import os

import markdown
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, "專案開發計畫書.md")
CSS = """
@page { size: A4; margin: 18mm 16mm; }
body { font-family: "Noto Sans TC", sans-serif; color: #1b2126; line-height: 1.7; font-size: 11.5pt; }
h1 { font-size: 30pt; margin: 0 0 4pt; color: #0b6e69; }
h2 { font-size: 17pt; margin: 22pt 0 6pt; padding-top: 6pt; break-after: avoid; }
h3 { font-size: 13pt; margin: 14pt 0 4pt; color: #0b6e69; break-after: avoid; }
p { margin: 6pt 0; } hr { border: 0; border-top: 1px solid #d9d6cb; margin: 12pt 0; }
img { max-width: 100%; max-height: 118mm; display: block; margin: 8pt auto; border-radius: 8px; border: 1px solid #e2e0d8; break-inside: avoid; }
img[src*="pickup_"] { max-height: 105mm; }
table { border-collapse: collapse; width: 100%; margin: 8pt 0; font-size: 10.5pt; break-inside: avoid; }
th, td { text-align: left; padding: 5pt 8pt; border-bottom: 1px solid #e2e0d8; }
th { color: #6a737b; font-weight: 600; }
blockquote { margin: 10pt 0; padding: 8pt 12pt; background: #fbf0d9; border-radius: 8px; color: #7a4f10; }
blockquote p { margin: 0; } li { margin: 2pt 0; } code { font-family: "Noto Sans Mono", monospace; font-size: 10pt; }
"""
html = markdown.markdown(open(SRC, encoding="utf8").read(), extensions=["tables"])
page_html = f'<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><style>{CSS}</style></head><body>{html}</body></html>'
tmp = os.path.join(HERE, "_plan.html")
open(tmp, "w", encoding="utf8").write(page_html)
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/chromium", args=["--no-sandbox"])
    pg = b.new_page()
    pg.goto("file://" + tmp)
    pg.wait_for_timeout(800)
    pg.pdf(path=os.path.join(HERE, "專案開發計畫書.pdf"), format="A4", print_background=True)
    b.close()
os.remove(tmp)
print("saved 專案開發計畫書.pdf")
