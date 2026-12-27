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


class RuleSet:
    def __init__(self, rules, files):
        self.rules = rules
        self.files = files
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
                "source_url": s.get("url")}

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
    return RuleSet(rules, files)
