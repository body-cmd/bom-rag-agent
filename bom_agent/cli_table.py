"""终端表格（按显示宽度对齐中日韩字符）。"""
import unicodedata


def wlen(s):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in str(s))


def table(headers, rows):
    cols = list(zip(*([headers] + rows))) if rows else [[h] for h in headers]
    widths = [max(wlen(x) for x in col) for col in cols]

    def line(r):
        return "  ".join(str(c) + " " * (w - wlen(c)) for c, w in zip(r, widths)).rstrip()
    out = [line(headers), "  ".join("-" * w for w in widths)]
    out += [line(r) for r in rows]
    return "\n".join(out)
