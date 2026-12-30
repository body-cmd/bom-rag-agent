#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 docs/assets/select-funnel.svg（标准库 Only，确定性输出）。

数字出处（不要手改凑数）：
- 2026-12-27 16:20:39 (UTC+8) 实测 select 运行，需求原文「一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO」：
  快照预筛 224 行 -> 去重 212 -> 实时核实 8 -> 通过硬约束 8（淘汰 0）。
- 入库文档登记见 docs/week2-mvp.md「检索：快照预筛 224 → 去重 212 → 实时核实 8 → 通过 8 / 淘汰 0」
  与 fixtures/README.md「select 候选池 224 行」。
- 条形长度按平方根缩放（线性缩放会让 8 行不可见），SVG 内已注明。

用法：python3 scripts/make_funnel_svg.py [输出路径，默认 docs/assets/select-funnel.svg]
"""
import math
import os
import sys

STAGES = [
    ("快照预筛", 224, "#9db8d2"),
    ("去重后", 212, "#7fa3c4"),
    ("实时核实", 8, "#5b8ab5"),
    ("通过硬约束", 8, "#3a9d5d"),
]
NOTE = "条形长度按平方根缩放；数字为 2026-12-27 实测，登记见 docs/week2-mvp.md"
DEMAND = "需求：一颗 5V 转 3.3V、500mA、SOT-223、优先基础库的 LDO"

W, H = 720, 340
BAR_X = 150
MAX_BAR_W = 480.0
TOP = 92
ROW_H = 52
BAR_H = 30


def bar_w(v, vmax):
    return MAX_BAR_W * math.sqrt(v / float(vmax))


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build():
    vmax = max(v for _, v, _ in STAGES)
    p = ['<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" font-family="sans-serif">' % (W, H, W, H)]
    p.append('<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H))
    p.append('<text x="20" y="34" font-size="20" font-weight="bold" fill="#1a1a1a">select 实测漏斗</text>')
    p.append('<text x="20" y="58" font-size="13" fill="#555555">%s</text>' % esc(DEMAND))
    p.append('<text x="20" y="76" font-size="12" fill="#777777">快照预筛 224 → 去重 212 → 实时核实 8 → 通过 8（淘汰 0）</text>')
    for i, (name, v, color) in enumerate(STAGES):
        y = TOP + i * ROW_H
        w = bar_w(v, vmax)
        p.append('<text x="20" y="%d" font-size="15" fill="#1a1a1a">%s</text>' % (y + BAR_H - 8, esc(name)))
        p.append('<rect x="%d" y="%d" width="%.1f" height="%d" rx="4" fill="%s"/>' % (BAR_X, y, w, BAR_H, color))
        p.append('<text x="%.1f" y="%d" font-size="16" font-weight="bold" fill="#1a1a1a">%d</text>' % (BAR_X + w + 10, y + BAR_H - 8, v))
        if i < len(STAGES) - 1:
            ny = y + ROW_H
            p.append('<text x="%d" y="%d" font-size="14" fill="#999999">▼</text>' % (BAR_X + 10, ny - 6))
    p.append('<text x="20" y="%d" font-size="11" fill="#888888">%s</text>' % (H - 14, esc(NOTE)))
    p.append('</svg>')
    return "\n".join(p) + "\n"


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "assets", "select-funnel.svg")
    with open(out, "w", encoding="utf-8") as f:
        f.write(build())
    print("written: %s" % out)


if __name__ == "__main__":
    main()
