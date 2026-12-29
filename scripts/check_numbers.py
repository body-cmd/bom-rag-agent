#!/usr/bin/env python3
"""全仓库数字单一来源审计。

单一来源是 docs/measured-numbers.json（只存计数，不存任何接口数据）。本脚本做三件事：
  1 能现场重算的数字就重算并与登记值比对：单元测试个数、规则条数（总数/官方/经验）、TC6–TC8 断言数；
    TC1-TC5 的断言数依赖本地生成的回放数据，只有本机存在 last_run_replay.log 时才重算，否则标注「未重算」，不假装核对过；
  2 扫描 README、docs、skills、fixtures 里的数字表述（「N 个单元测试」「共 N 条断言」「N 条规则」「N 个模型」「TCn N」等），
    与登记值不一致就报错；
  3 历史文档（week2/week3 的当周记录）不参与数字比对，但必须带「历史记录」抬头，说明现行数字以 README 为准。
退出码：0 一致；1 有不一致；64 用法错误。

用法：python3 scripts/check_numbers.py [--no-recompute] [--root DIR]
"""
import argparse
import glob
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

HISTORICAL = {"docs/week2-mvp.md", "docs/week3-llm.md"}              # 当周记录，数字是当时的；必须带「历史记录」抬头
GENERATED = {"docs/ab-evidence.md", "docs/ab-report.md"}              # 脚本生成的实验报告，数字来自 ab-results.json，另行核对
SCAN_GLOBS = ["README.md", "skills/bom-agent/SKILL.md", "rules/smt-rules.md", "docs/*.md", "fixtures/README.md", "docs/evidence/README.md", "docs/examples/README.md"]

LOCAL_CASES = ["tc1_stm32_audit", "tc2_ldo_select", "tc3_shortage_alt", "tc4_nl_select", "tc5_alt_review"]
CI_CASES = ["tc6_mutants", "tc7_eprj3_audit", "tc8_mcp_smoke"]

PHRASES = [
    # (正则, 登记项路径, 说明)
    (re.compile(r"(\d+) 个单元测试"), ("unit_tests",), "单元测试个数"),
    (re.compile(r"共 ?(\d+) 条断言"), ("assertions", "total"), "断言总数"),
    (re.compile(r"(\d+) 条规则"), ("rules", "total"), "规则条数"),
    (re.compile(r"(\d+) 条 ?(?:`official` ?|官方来源)规则"), ("rules", "official"), "官方来源规则条数"),
    (re.compile(r"(\d+) 条 ?`heuristic` ?规则"), ("rules", "heuristic"), "经验规则条数"),
    (re.compile(r"(\d+) 个模型(?!全部通过|通过)"), ("models", "tested"), "参与任务卡的模型数"),
    (re.compile(r"(\d+) 个模型(?:全部)?通过"), ("models", "all_pass"), "全部通过的模型数"),
    (re.compile(r"(\d+) 个(?:测试)?用例(?!的)"), ("cases", "total"), "用例个数"),
    (re.compile(r"(\d+) 个变异"), ("tc6", "mutants"), "变异个数"),
]
CASE_RE = re.compile(r"\bTC([1-8]) (\d+)(?=[、，,）)])")                  # 「TC1 62、TC2 51」写法
ROW_RE = re.compile(r"^\| TC([1-8]) \|.*\| (\d+) \|\s*$", re.M)          # README 测试表：最后一列是断言数


def load_registry(root):
    with open(os.path.join(root, "docs", "measured-numbers.json"), encoding="utf-8") as f:
        return json.load(f)


def get(reg, path):
    v = reg
    for k in path:
        v = v[k]
    return v


def scan_text(text, reg, name="<text>"):
    """返回问题列表。"""
    problems = []
    for rx, path, label in PHRASES:
        want = get(reg, path)
        for m in rx.finditer(text):
            if int(m.group(1)) != want:
                line = text.count("\n", 0, m.start()) + 1
                problems.append("%s:%d 「%s」写的是 %s，登记值（%s）是 %s" % (name, line, m.group(0), m.group(1), label, want))
    for rx in (CASE_RE, ROW_RE):
        for m in rx.finditer(text):
            want = reg["assertions"]["tc%s" % m.group(1)]
            if int(m.group(2)) != want:
                line = text.count("\n", 0, m.start()) + 1
                problems.append("%s:%d TC%s 的断言数写成 %s，登记值是 %s" % (name, line, m.group(1), m.group(2), want))
    return problems


def recompute(root, reg):
    """现场重算能重算的数字；返回 (问题, 已重算项, 未重算项)。"""
    problems, done, skipped = [], [], []
    sys.path.insert(0, root)
    import unittest
    n = unittest.defaultTestLoader.discover(os.path.join(root, "tests")).countTestCases()
    done.append("单元测试 %d" % n)
    if n != reg["unit_tests"]:
        problems.append("单元测试现场发现 %d 个，登记值 %d" % (n, reg["unit_tests"]))
    from bom_agent.rules import load_rules
    rs = load_rules()
    kinds = [r["source"]["kind"] for r in rs.rules]
    got = {"total": len(rs.rules), "official": kinds.count("official"), "heuristic": kinds.count("heuristic")}
    done.append("规则 %s" % got)
    for k, v in got.items():
        if v != reg["rules"][k]:
            problems.append("规则 %s 现场 %d，登记值 %d" % (k, v, reg["rules"][k]))
    cases = {"total": len(LOCAL_CASES) + len(CI_CASES), "need_local_data": len(LOCAL_CASES), "run_in_ci": len(CI_CASES)}
    if cases != reg["cases"]:
        problems.append("用例分类 %s 与登记值 %s 不符" % (cases, reg["cases"]))
    with open(os.path.join(root, ".github", "workflows", "tests.yml"), encoding="utf-8") as f:
        workflow = f.read()
    for name in CI_CASES:
        key = name.split("_")[0]
        path = "test_cases/%s/run.sh" % name
        if "run: " + path not in workflow:
            problems.append("CI 缺少 %s" % path)
        r = subprocess.run([os.path.join(root, path)], capture_output=True, text=True)
        m = re.search(r"^== 汇总 %s：断言 (\d+)，通过 (\d+)，失败 (\d+)$" % name, r.stdout, re.M)
        if not m:
            problems.append("%s 没有产出汇总行" % key.upper())
            continue
        total, passed, failed = map(int, m.groups())
        done.append("%s 断言 %d" % (key.upper(), total))
        if r.returncode or total != reg["assertions"][key] or passed != total or failed:
            problems.append("%s 退出 %d，%s，登记值 %d" % (key.upper(), r.returncode, m[0], reg["assertions"][key]))
    for i, name in enumerate(LOCAL_CASES, 1):
        log = os.path.join(root, "test_cases", name, "last_run_replay.log")
        if not os.path.exists(log):
            skipped.append("TC%d（没有本地回放日志，依赖本地生成的回放数据）" % i)
            continue
        with open(log, encoding="utf-8", errors="ignore") as f:
            mm = re.findall(r"== 汇总 \S+：断言 (\d+)，通过 (\d+)，失败 (\d+)", f.read())
        if not mm:
            skipped.append("TC%d（日志里没有汇总行）" % i)
            continue
        a, p, fl = map(int, mm[-1])
        done.append("TC%d 断言 %d" % (i, a))
        if a != reg["assertions"]["tc%d" % i] or fl != 0:
            problems.append("TC%d 回放日志断言 %d（失败 %d），登记值 %d" % (i, a, fl, reg["assertions"]["tc%d" % i]))
    s = sum(reg["assertions"]["tc%d" % i] for i in range(1, cases["total"] + 1))
    if s != reg["assertions"]["total"]:
        problems.append("登记的断言总数 %d ≠ 全部用例之和 %d" % (reg["assertions"]["total"], s))
    return problems, done, skipped


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-recompute", action="store_true", help="只扫描文档，不现场重算")
    ap.add_argument("--root", default=ROOT)
    a = ap.parse_args()
    reg = load_registry(a.root)
    problems = []
    done, skipped = [], []
    if not a.no_recompute:
        p, done, skipped = recompute(a.root, reg)
        problems += p
    scanned = []
    for g in SCAN_GLOBS:
        for path in sorted(glob.glob(os.path.join(a.root, g))):
            rel = os.path.relpath(path, a.root).replace(os.sep, "/")
            if rel in scanned or rel in GENERATED:
                continue
            scanned.append(rel)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            if rel in HISTORICAL:
                if "历史记录" not in "\n".join(text.splitlines()[:14]):
                    problems.append("%s 是历史文档，必须在开头 14 行内带「历史记录」说明" % rel)
                continue
            problems += scan_text(text, reg, rel)
    readme = open(os.path.join(a.root, "README.md"), encoding="utf-8").read()
    if "实测数字（%s）" % reg["measured_on"] not in readme:
        problems.append("README 的「最新实测数字」块日期与登记的 measured_on=%s 不一致或缺失" % reg["measured_on"])
    print("扫描文件 %d 个：%s" % (len(scanned), "、".join(scanned)))
    print("历史文档（不比对数字，须带抬头）：%s" % "、".join(sorted(HISTORICAL)))
    print("现场重算：%s" % ("；".join(done) or "未执行"))
    if skipped:
        print("未重算（如实标注）：%s" % "；".join(skipped))
    if problems:
        print("\n数字不一致 %d 处：" % len(problems))
        for p in problems:
            print("  - " + p)
        return 1
    print("数字一致：文档中的单元测试数、断言数、规则数、模型数、用例数都与 docs/measured-numbers.json 相符。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
