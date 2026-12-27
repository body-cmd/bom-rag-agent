"""规则库加载：解析 rules/*.md 中的 ```yaml 块。"""
import glob
import os
import re

from . import miniyaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RULES_DIR = os.path.join(ROOT, "rules")
_BLOCK_RE = re.compile(r"```yaml\n(.*?)\n```", re.S)
REQUIRED = ("id", "title", "scope", "severity", "check", "source")
SOURCE_KINDS = {"official", "measured", "user", "heuristic", "engineering"}


EXCERPT_FILE = os.path.join("excerpts", "jlcpcb-official-excerpts.md")
_SECTION_RE = re.compile(r"^## (https?://\S+)\s*$", re.M)


def _norm_ws(s):
    return re.sub(r"\s+", " ", s).strip()


def load_excerpts(path):
    """摘录文件 → {页面 URL: 该小节所有引用行（空白归一化后，以换行连接）}。只认以「> 」开头的引用行。"""
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        text = f.read()
    marks = list(_SECTION_RE.finditer(text))
    out = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
        quotes = [_norm_ws(l[2:]) for l in text[m.end():end].splitlines() if l.startswith("> ")]
        out[m.group(1)] = "\n".join(quotes)
    return out


class RuleSet:
    def __init__(self, rules, files, excerpt_path=None):
        self.rules = rules
        self.files = files
        self.excerpt_path = excerpt_path
        self.by_id = {r["id"]: r for r in rules}

    def get(self, rid):
        return self.by_id[rid]

    def params(self, rid):
        return (self.by_id[rid].get("check") or {}).get("params") or {}

    def cite(self, rid):
        r = self.by_id[rid]
        s = r["source"]
        return {"rule": rid, "title": r["title"], "severity": r["severity"],
                "source_kind": s.get("kind"), "source_title": s.get("title"),
                "source_url": s.get("url"), "citation": r.get("citation")}

    def validate(self):
        errs = []
        seen = set()
        for r in self.rules:
            for k in REQUIRED:
                if not r.get(k):
                    errs.append("%s 缺少字段 %s" % (r.get("id", "?"), k))
            s = r.get("source") or {}
            if not s.get("kind") or s.get("kind") not in SOURCE_KINDS:
                errs.append("%s source.kind 非法: %r" % (r.get("id"), s.get("kind")))
            if not s.get("title") or not s.get("url"):
                errs.append("%s source 缺少 title 或 url" % r.get("id"))
            if r.get("id") in seen:
                errs.append("规则 id 重复: %s" % r.get("id"))
            seen.add(r.get("id"))
        errs += self._validate_readability()
        errs += self._validate_citations()
        return errs

    def _validate_readability(self):
        """每条规则：正例、反例、检查方法；经验阈值类规则：数值限定说明（经验来源 + 不确定性）。"""
        errs = []
        for r in self.rules:
            rid = r.get("id", "?")
            ex = r.get("examples")
            if not isinstance(ex, dict) or not all(isinstance(ex.get(k), str) and ex[k].strip()
                                                    for k in ("positive", "negative", "method")):
                errs.append("%s 缺少 examples（positive/negative/method 都必须是非空文字）" % rid)
            if (r.get("source") or {}).get("kind") == "heuristic":
                nn = r.get("numeric_note")
                if not isinstance(nn, str) or "数值限定" not in nn or "来源" not in nn or "不确定性" not in nn:
                    errs.append("%s 是经验规则，必须有 numeric_note（含「数值限定」「来源」「不确定性」）" % rid)
        return errs

    def _validate_citations(self):
        """official 规则必须带 citation，且必须是摘录文件中同一页面小节里某条摘录的子串。"""
        errs = []
        official = [r for r in self.rules if (r.get("source") or {}).get("kind") == "official"]
        ex = load_excerpts(self.excerpt_path) if self.excerpt_path else None
        for r in self.rules:
            rid = r.get("id", "?")
            cit = r.get("citation")
            kind = (r.get("source") or {}).get("kind")
            if kind != "official":
                if cit:
                    errs.append("%s 不是官方来源规则，不应带 citation" % rid)
                continue
            if not isinstance(cit, str) or not cit.strip():
                errs.append("%s 是官方来源规则，缺少 citation（逐字引文）" % rid)
                continue
            if ex is None:
                errs.append("%s 的 citation 无法核对：找不到摘录文件 %s" % (rid, self.excerpt_path))
                continue
            url = (r.get("source") or {}).get("url")
            section = ex.get(url)
            if section is None:
                errs.append("%s 的 source.url 在摘录文件里没有对应小节：%s" % (rid, url))
            elif _norm_ws(cit) not in section:
                errs.append("%s 的 citation 与摘录文件不符（%s 小节里没有这句原文）：%r" % (rid, url, _norm_ws(cit)[:60]))
        if official and ex is None and not any("找不到摘录文件" in e for e in errs):
            errs.append("找不到摘录文件 %s" % self.excerpt_path)
        return errs


def load_rules(rules_dir=None):
    d = rules_dir or RULES_DIR
    rules, files = [], []
    for path in sorted(glob.glob(os.path.join(d, "*.md"))):
        files.append(path)
        with open(path, encoding="utf-8") as f:
            text = f.read()
        for m in _BLOCK_RE.finditer(text):
            data = miniyaml.loads(m.group(1))
            if isinstance(data, dict) and "id" in data:
                rules.append(data)
    return RuleSet(rules, files, os.path.join(d, EXCERPT_FILE))
