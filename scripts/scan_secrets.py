#!/usr/bin/env python3
"""推送前的密钥扫描（仅标准库）：扫描将要提交的全部文件，命中任何一条就以退出码 1 结束。

用法：scripts/scan_secrets.py [--all]   默认扫描 git 已跟踪或将跟踪（未被忽略）的文件；--all 扫描目录下全部文件（含被忽略的）
模式：常见令牌前缀、私钥块、Authorization/Bearer 头里的长串、JWT、带签名的临时链接参数、
      「token/secret/password/api_key = 长串」赋值、疑似会话令牌的长 base64 串（含 + / =）、环境变量里的真实值形态。
不会把命中的值打印出来，只打印文件、行号、规则名和值的长度，避免扫描输出本身泄露。
"""
import math
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES = [
    ("github_token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})\b")),
    ("openai_style_key", re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\b")),
    ("bearer_value", re.compile(r"[Bb]earer\s+[A-Za-z0-9._\-+/=]{16,}")),
    ("authorization_header", re.compile(r"[\"']?[Aa]uthorization[\"']?\s*[:=]\s*[\"'][^\"']{12,}")),
    ("signed_url_param", re.compile(r"(?i)(x-oss-(?:security-token|signature)|x-amz-(?:security-token|signature)|[?&]Signature=|[?&]token=)[=A-Za-z0-9%._\-+/]{12,}")),
    ("secret_assignment", re.compile(r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?key|token|passwd|password|secret)\b\s*[:=]\s*[\"']?([A-Za-z0-9+/=_\-.]{20,})")),
    # 疑似会话令牌：长 base64 串且含 '+'（URL 路径里不会出现 '+'，所以不会把商品链接误报）
    ("long_base64_with_plus", re.compile(r"(?<![A-Za-z0-9+/=_\-])(?=[A-Za-z0-9/]*\+)[A-Za-z0-9+/]{40,}={0,2}(?![A-Za-z0-9+/=_\-])")),
]
# 明确的非密钥长串（只放形态，不放任何真实值）：纯十六进制摘要由下面的 _is_hex 处理
SKIP_SUFFIX = (".sqlite3", ".png", ".jpg", ".pdf", ".zip", ".gz", ".pyc")


def _entropy(s):
    from collections import Counter
    c = Counter(s)
    return -sum(v / len(s) * math.log2(v / len(s)) for v in c.values())


def files(all_files):
    if all_files:
        out = []
        for d, ds, fs in os.walk(ROOT):
            ds[:] = [x for x in ds if x != ".git"]
            out += [os.path.join(d, f) for f in fs]
        return out
    r = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT,
                       capture_output=True, text=True, check=True)
    return [os.path.join(ROOT, x) for x in r.stdout.splitlines() if x]


def main():
    hits = []
    n = 0
    for p in files("--all" in sys.argv):
        if p.endswith(SKIP_SUFFIX) or not os.path.isfile(p) or os.path.islink(p):
            continue
        n += 1
        try:
            text = open(p, encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
        for ln, line in enumerate(text.splitlines(), 1):
            if len(line) > 20000:
                line = line[:20000]
            for name, rx in RULES:
                for m in rx.finditer(line):
                    val = m.group(1) if m.groups() else m.group(0)
                    if name == "secret_assignment" and (re.fullmatch(r"[0-9a-f]{40,}", val) or "<" in val):
                        continue          # 纯十六进制摘要（sha256 等）或占位符
                    if name == "long_base64_with_plus" and _entropy(val) < 3.5:
                        continue          # 低熵（路径、重复串）
                    hits.append((os.path.relpath(p, ROOT), ln, name, len(val)))
    print("扫描文件 %d 个，规则 %d 条" % (n, len(RULES)))
    for h in hits[:200]:
        print("命中  %s:%d  规则=%s  值长度=%d" % h)
    print("结果：%s" % ("发现 %d 处命中，不得推送" % len(hits) if hits else "没有命中"))
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
