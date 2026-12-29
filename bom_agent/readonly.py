"""只读契约的静态自检：doctor 每次运行都会执行，并在输出里声明结果。

契约：全流程只读，不调用下单、购物车、登录、支付类接口。
自检四项（都是对 bom_agent/ 目录直属 Python 源码的机械检查，不是对外部接口行为的证明）：
  1 端点白名单：live.py 里登记的端点只有 3a 商品详情（GET）与 3b 装配库存查询（POST）；
    每个端点路径的「操作段」（最后一段）必须是只读动词（select/get/query/list/detail 开头）。
  2 禁用词：端点路径的操作段里不得出现 add/create/submit/update/delete/save/pay/checkout/login/signin/passport/order 等词。
    端点路径的命名空间段允许出现 shoppingCart / order（3b 的真实路径就含这两个词，见 live.py 说明），不在禁用词检查范围；
    这一点在报告里如实披露，而不是靠改词绕过。
  3 网络调用范围：只有 live.py（访问 jlcpcb.com / wmsc.lcsc.com）和 llm.py（访问用户配置的模型网关）可以导入网络库；
    其余模块导入 urllib.request / http.client / socket / requests 即判失败。
  4 子进程仅限 lceda_cli.py；禁止写入与会话命令字面量。
"""
import ast
import os
import re
from urllib.parse import urlparse

from . import live
from .verdict import FAIL, PASS, outcome as O

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
NETWORK_MODULES = {"urllib.request", "http.client", "socket", "requests", "ftplib", "smtplib", "ssl"}
NETWORK_OK_FILES = {"live.py", "llm.py"}
FORBIDDEN_CLI = {"open", "invoke", "extension", "install", "uninstall", "set-status", "stop",
                 "activate", "abort", "session", "close", "switch", "doctor"}
FORBIDDEN_OS_EXEC = {"system", "popen", "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp",
                     "execvpe", "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp",
                     "spawnvpe", "posix_spawn", "posix_spawnp"}
READ_VERBS = re.compile(r"^(select|get|query|list|detail|search)", re.I)
FORBIDDEN_OP = re.compile(r"(add|create|submit|update|delete|remove|save|pay|checkout|login|signin|sign-in|passport|order|"
                          r"confirm|cancel|place|insert|upload)", re.I)
ALLOWED_HOSTS = {"jlcpcb.com", "wmsc.lcsc.com"}


def _op_segment(url):
    path = urlparse(url).path.rstrip("/")
    seg = path.split("/")[-1]
    if re.fullmatch(r"v\d+", seg):                 # .../selectSmtComponentList/v2 → 取 v2 之前的一段
        seg = path.split("/")[-2]
    return seg


def _imports(tree):
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.name for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.module:
            mods.add(n.module)
            mods |= {"%s.%s" % (n.module, a.name) for a in n.names}
    return mods


def self_check():
    """返回 {state, problems, endpoints, ...}；problems 为空即通过。"""
    problems, endpoints = [], []
    for method, mode, target in live.READONLY_ENDPOINTS:
        host = urlparse(target).hostname
        op = _op_segment(target)
        endpoints.append({"method": method, "host": host, "operation": op})
        if host not in ALLOWED_HOSTS:
            problems.append("端点主机 %s 不在允许列表" % host)
        if not READ_VERBS.match(op):
            problems.append("端点操作段 %r 不是只读动词" % op)
        if FORBIDDEN_OP.search(op):
            problems.append("端点操作段 %r 含禁用词" % op)
        if method not in ("GET", "POST"):
            problems.append("方法 %s 不允许" % method)
    for fn in sorted(os.listdir(PKG_DIR)):
        if not fn.endswith(".py"):
            continue
        with open(os.path.join(PKG_DIR, fn), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        mods = _imports(tree)
        if fn not in NETWORK_OK_FILES:
            hit = sorted(mods & NETWORK_MODULES)
            if hit:
                problems.append("%s 导入 %s" % (fn, ",".join(hit)))
        if fn == "lceda_cli.py":
            banned = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
                      and isinstance(n.value, str) and n.value in FORBIDDEN_CLI}
            if banned:
                problems.append("lceda_cli.py 含禁用命令：%s" % "、".join(sorted(banned)))
        elif "subprocess" in mods:
            problems.append("%s 导入 subprocess" % fn)
        bad_os = sorted({n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
                         and isinstance(n.value, ast.Name) and n.value.id == "os" and n.attr in FORBIDDEN_OS_EXEC} |
                        {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module == "os"
                         for a in n.names if a.name in FORBIDDEN_OS_EXEC})
        if bad_os:
            problems.append("%s 调用受限 os 进程接口：%s" % (fn, "、".join(bad_os)))
    return {"state": PASS if not problems else FAIL, "problems": problems, "endpoints": endpoints,
            "network_modules_only_in": sorted(NETWORK_OK_FILES)}


def doctor_outcome():
    r = self_check()
    if r["state"] == PASS:
        text = ("只读自检通过（bom_agent/ 目录直属 Python 源码）：端点白名单 %d 个（%s）；操作段均为只读动词且无写类禁用词；网络库只在 %s 导入。"
                "子进程仅限 lceda_cli.py，未检出写入或会话命令字面量。契约：全流程只读，不调用下单/购物车/登录/支付接口。" % (
                    len(r["endpoints"]), "；".join("%s %s %s" % (e["method"], e["host"], e["operation"]) for e in r["endpoints"]),
                    "、".join(r["network_modules_only_in"])))
        return O("DOC-READONLY", PASS, text, report=r)
    return O("DOC-READONLY", FAIL, "只读自检失败：" + "；".join(r["problems"]), report=r)
