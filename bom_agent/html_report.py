"""将报告字典渲染为单文件离线报告。脚本和样式固定，动态文本统一转义。"""
import base64
import hashlib
import html
import os

from .cplcheck import cpl_summary
from .verdict import STATES

_STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#edf2f4;color:#132e39;font:15px/1.6 system-ui,sans-serif;
     font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
main{max-width:1440px;margin:auto;padding:clamp(10px,3vw,42px)}
header,section,footer{background:white;padding:clamp(14px,2vw,28px);margin-bottom:16px;border:1px solid #d5e0e5}
header{background:#132e39;color:white;border:0;border-top:5px solid #5eb8be}
.flex,.filters{display:flex;align-items:center;flex-wrap:wrap;gap:10px}
.flex{justify-content:space-between}
h1,h2,h3,p,ul{margin:0 0 10px}
h1{font-size:clamp(24px,3vw,36px);line-height:1.25;margin-top:6px}
h2{font-size:20px}h3{font-size:16px;margin-top:18px}
header small{color:#cae2ea;font-size:14px}
strong[data-state],td[data-state]{font:600 13px/1.5 ui-monospace,monospace;white-space:nowrap}
strong[data-state]{display:inline-block;padding:6px 14px;font-size:20px}
:is(td,strong,span)[data-state="PASS"]{color:#0d6644;background:#def5eb}
:is(td,strong,span)[data-state="FAIL"]{color:#a33035;background:#ffebea}
:is(td,strong,span)[data-state="UNMEASURED"]{color:#815000;background:#fff0cd}
.metrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(135px,1fr));gap:1px;background:#d5e0e5;
         border:1px solid #d5e0e5;margin-bottom:16px}
.metrics div{background:white;padding:14px;color:#435f6b;font-size:13px}
.metrics b{display:block;font-size:21px;color:#132e39}
.metrics div:last-child{grid-column:span 2}
.metrics span{display:inline-block;padding:2px 5px;margin:4px 3px 0 0;font-weight:650}
.filters{margin:14px 0;gap:6px}
button,input{border:1px solid #a8bcc6;background:white;padding:8px 12px;font:inherit;font-size:14px;color:inherit}
button,summary{cursor:pointer}
button[aria-pressed=true]{background:#14607b;color:white;border-color:#14607b}
input{margin-left:auto;min-width:min(270px,100%);max-width:100%}
:focus-visible{outline:3px solid #2284cb;outline-offset:2px}
output{color:#435f6b;min-width:80px;text-align:right}
.scroll{overflow:auto;max-height:62vh;margin:12px 0}
table{border-spacing:0;width:100%;font-size:14px;text-align:left}
th,td{padding:9px 12px;border-bottom:1px solid #dee7ea;vertical-align:top;min-width:5em;max-width:52em}
th{white-space:nowrap;position:sticky;top:0;background:#e7eff3;color:#314f5c}
tr:hover td:not([data-state]){background:#f4f9fb}
td:nth-child(2),td:nth-child(3){min-width:7em}
#bom td:nth-child(3){min-width:10em}
#bom td:nth-child(4){min-width:9em}
details{margin-top:12px;border-top:1px solid #d5e0e5}
summary{font-weight:600;padding:12px 0;color:#14607b}
small,footer,li{color:#435f6b}ul{padding-left:1.3em}
@media(max-width:620px){input{width:100%}.metrics{grid-template-columns:1fr 1fr}td,th{padding:7px}}
@media print{main,section,footer{padding:0;border:0}body,header{background:white;color:black}
header small{color:inherit}.filters{display:none}.scroll{max-height:none;overflow:visible}
table{font-size:9px;table-layout:fixed}td,th{min-width:0!important;padding:3px;white-space:normal!important}
tr{break-inside:avoid}#bom tr[hidden]{display:table-row}}
"""

_SCRIPT = """
const rows = [...document.querySelectorAll('#bom tbody tr')];
const buttons = document.querySelectorAll('button[data-filter]');
const search = document.querySelector('#search');
let selected = '';
function filterRows() {
  const term = search.value.trim().toLowerCase();
  let count = 0;
  for (const row of rows) {
    const matches = [1,2,3].some(i => row.cells[i].textContent.toLowerCase().includes(term));
    row.hidden = !matches || (selected !== '' && row.dataset.state !== selected);
    if (!row.hidden) count++;
  }
  document.querySelector('output').textContent = count + ' / ' + rows.length + ' 行';
}
for (const button of buttons) {
  button.addEventListener('click', () => {
    selected = button.dataset.filter;
    for (const b of buttons) b.setAttribute('aria-pressed', b === button);
    filterRows();
  });
}
search.addEventListener('input', filterRows);
filterRows();
"""


def _esc(value):
    return html.escape(str(value), quote=True)


def _cell(value):
    if value is None or value == "":
        return "—"
    if isinstance(value, list):
        value = "、".join(map(str, value)) or "—"
    return _esc(value)


def _table(headers, rows, *, bom=False):
    parts = ['<div class="scroll"><table' + (' id="bom"' if bom else '') + '><thead><tr>']
    parts.extend('<th scope="col">%s</th>' % _esc(h) for h in headers)
    parts.append('</tr></thead><tbody>')
    for row in rows:
        parts.append('<tr data-state="%s">' % _esc(row[4]) if bom else '<tr>')
        for value in row:
            attr = ' data-state="%s"' % _esc(value) if value in STATES else ''
            parts.append('<td%s>%s</td>' % (attr, _cell(value)))
        parts.append('</tr>')
    parts.append('</tbody></table></div>')
    return ''.join(parts)


def _items(values):
    return '<ul>' + ''.join('<li>%s</li>' % _esc(x) for x in values) + '</ul>' if values else ''


def _details(title, body):
    return '<details><summary>%s</summary>%s</details>' % (_esc(title), body)


def _metrics(r, verdict):
    if r["kind"] == "audit":
        t = r["totals"]
        fields = [("总行数", t["total_lines"]), ("有价行数", t["priced_lines"]),
                  ("物料合计 USD*", t["materials_usd_presumed"]), ("替代费 CNY", t["fee"]["total_cny"]),
                  ("风险数", len(r["risks"]))]
    else:
        t = r["retrieval"]
        fields = [("候选数", len(r["candidates"])), ("快照预筛", t["snapshot_rows"]),
                  ("去重后", t["pool_after_dedupe"]), ("尝试核实", t["live_verified"]),
                  ("通过 / 淘汰", "%s / %s" % (t["passed"], t["rejected"]))]
    cards = ''.join('<div>%s<b>%s</b></div>' % (_esc(k), _esc(v)) for k, v in fields)
    gates = ''.join('<span data-state="%s">%s %s</span>' % (_esc(s), _esc(s), _esc(verdict["counts_gating"][s]))
                    for s in STATES)
    return '<div class="metrics">%s<div>门控项<br>%s</div></div>' % (cards, gates)


def _inputs(r):
    src, parse = r["inputs"], r["parse"]
    out = ['<section><h2>输入与清洗</h2><p>BOM　%s · %s 块板<br>SHA256　%s</p>' %
           (_esc(src["bom"]), _esc(src["boards"]), _esc(src["sha256"]))]
    if "project" in src:
        out.append('<p>工程　%s · 原理图 %s 张 · 跳过图元 %s 个</p>' %
                   (_esc(src["project"]), _esc(len(src["source_files"])), _esc(len(parse["skipped"]))))
        out.append(_items(src.get("entry_files", []) + src["source_files"]))
        out.append('<h3>可选 CLI 格式校验（不参与裁决）</h3>')
        checks = parse["cli_checks"]
        out.append(_table(["原理图", "状态", "说明"], ((c["source_file"], c["state"], c["detail"]) for c in checks))
                   if checks else '<p>未执行</p>')
    else:
        out.append('<p>编码 %s · 分隔符 %s · 表头行 %s · 跳过空行 %s</p>' %
                   tuple(map(_esc, (parse["encoding"], repr(parse["delimiter"]), parse["header_line"], len(parse["skipped"])))))
    out.append('<p>数据行 %s · 无效行 %s</p>' % (_esc(parse["data_rows"]), _esc(parse["invalid_rows"])))
    notes = [(line["line_no"], line["designators"], n["rule"], n["text"])
             for line in r["lines"] for n in line["clean_notes"]]
    notes.extend((s["line_no"], s.get("designator"), "跳过", "%s %s" % (s.get("source_file", ""), s["reason"]))
                 for s in parse["skipped"])
    if notes:
        out.append(_details("清洗与跳过记录", _table(["行号", "位号", "规则", "说明"], notes)))
    if r.get("cpl"):
        out.append('<h3>BOM 与 CPL 位号核对</h3>' + _items(cpl_summary(r["cpl"])))
    return ''.join(out) + '</section>'


def _audit(rep):
    r = rep["result"]
    out = ['<section><h2>逐行审计</h2><div class="filters">']
    for state in ("", *STATES):
        out.append('<button type="button" data-filter="%s" aria-pressed="%s">%s</button>' %
                   (_esc(state), "false" if state else "true", _esc(state or "全部")))
    out.append('<input type="search" id="search" placeholder="搜索位号、型号或 C 码" aria-label="搜索位号、型号或 C 码">'
               '<output aria-live="polite"></output></div>')
    out.append(_table(["行号", "位号", "型号", "C 码", "三态", "可贴性", "库类型", "需求量", "装配库存",
                       "单价 USD*", "小计 USD*", "备注"],
                      ((x["line_no"], x["designator"], x["model"], x["ccode"], x["tri_state"], x["verdict"],
                        x["library"], x["qty_total"], x["assembly_stock"] if x["assembly_stock"] is not None else "未核实",
                        x["unit_price"], x["subtotal"] if x["counted"] else "未计入", line.get("note"))
                       for x, line in zip(rep["rows"], r["lines"])), bom=True))
    out.append(_details("分档价格、库存来源与查询时间", _table(
        ["行号", "位号", "分档价格 USD*", "采用档位", "零售库存（参考）", "来源与查询时间"],
        ((x["line_no"], x["designator"], x["tiers"], x["tier_used"], x["retail_stock"], x["source"]) for x in rep["rows"]))))
    t = r["totals"]
    fee = t["fee"]
    out.append('<p>* %s</p><p>替代费按 %s 种 × %s 元计，计费料号 %s。</p>' %
               (_esc(t["materials_note"]), _esc(fee["charged_count"]), _esc(fee["unit_cny"]),
                _cell(fee["charged_codes"] or "无")))
    if fee["exempt_preferred_codes"]:
        out.append('<p>优选扩展库免计费料号 %s。若也计费，替代费合计 %s 元。</p>' %
                   (_cell(fee["exempt_preferred_codes"]), _esc(fee["if_preferred_charged_total_cny"])))
    if t.get("fx_cny_per_usd_user_supplied"):
        out.append('<p>按用户汇率 %s CNY/USD 折合 %s 元。</p>' %
                   (_esc(t["fx_cny_per_usd_user_supplied"]), _esc(t["combined_cny_user_fx"])))
    out.append('</section><section><h2>风险清单</h2>')
    out.append(_table(["严重度", "行号", "位号", "C 码", "规则", "说明", "证据"],
                      ((x["severity"], x["line_no"], x["designators"], x["ccode"], x["rule"], x["text"], x["evidence"])
                       for x in r["risks"])) if r["risks"] else '<p>未发现风险项。</p>')
    out.append('</section><section><h2>替代件</h2>')
    lines = [line for line in r["lines"] if line.get("alternatives")]
    if not lines:
        out.append('<p>本次未检索替代件。</p>')
    for line in lines:
        alt = line["alternatives"]
        out.append('<h3>行 %s · %s · %s</h3><p>尝试核实 %s 个，通过 %s 个。%s</p>' %
                   (_esc(line["line_no"]), _esc(line["ccode"]), "查找免替代费候选" if alt["purpose"] == "fee" else "库存不足或未找到",
                    _esc(alt["tried"]), _esc(alt["accepted"]), _esc(alt.get("note") or "")))
        out.append(_candidates(alt))
    return ''.join(out) + '</section>' + _inputs(r)


def _candidates(result):
    out = []
    for c in result["candidates"]:
        out.append('<h3>候选 %s　%s　%s</h3>' % (_esc(c["rank"]), _esc(c["code"]), _esc(c["model"])))
        out.append('<p>%s · %s · %s · %s</p>' % (_cell(c["brand"]), _cell(c["package"]),
                   _esc(c.get("tier") or c.get("stock_state")), _esc(c["caution"])))
        if c.get("live_verified") is False:
            out.append('<p>装配数据未核实，排序中的库类型和替代费仅按快照估计。</p>')
        out.append(_table(["排序依据", "值", "规则", "证据"],
                          ((x["factor"], x["value"], x["rule"], x.get("evidence")) for x in c["rank_reasons"])))
        out.append('<p>3b %s · %s · 快照 %s</p>' %
                   (_cell(c["evidence"]["live"]), _cell(c["query_time"]), _cell(c["evidence"]["snapshot"])))
        if "constraints" in c:
            out.append(_table(["约束", "规则", "需求", "实际", "结果", "说明", "来源", "证据"],
                              ((k["name"], k["rule"], k["required"], k["actual"],
                                {"pass": "通过", "fail": "不通过", "unverified": "未核实"}[k["result"]],
                                k["note"], k["source"], k["evidence"]) for k in c["constraints"])))
        elif c["compare"]:
            out.append(_table(["参数", "原件", "候选", "说明"],
                              ((x["param"], x["original"], x["candidate"], x["note"]) for x in c["compare"])))
    if result["rejected"]:
        out.append(_details("淘汰记录", _table(["C 码", "原因", "证据"],
                                            ((x["code"], x["reason"], x.get("evidence")) for x in result["rejected"]))))
    return ''.join(out)


def _select(rep):
    r = rep["result"]
    out = ['<section><h2>需求与解析</h2><p>%s</p>' % _esc(r["requirement_raw"]),
           _items(["%s = %s" % (k, v) for k, v in r["requirement"].items() if v is not None])]
    parse = rep.get("requirement_parse")
    if parse:
        if parse.get("degrade_reason"):
            out.append('<p>%s</p>' % _esc(parse["degrade_reason"]))
        out.append(_details("需求解析依据", _table(["字段", "模型解析", "规则抽取", "采用", "依据"],
                                             ((x["field"], x["llm"], x["rules"], x["adopted"], x["basis"])
                                              for x in parse["rows"]))))
    out.append('</section><section><h2>候选排序</h2>')
    if r["shortfall"]:
        out.append('<p>%s</p>' % _esc(r["shortfall"]))
    out.append(_table(["排名", "C 码", "型号", "封装", "装配库存", "单价 USD*", "采用档位", "小计 USD*", "替代费 CNY", "未核实约束"],
                      ((c["rank"], c["code"], c["model"], c["package"], c["stock"] if c["live_verified"] else "未核实",
                        c["unit_price"], c["tier_range"], c["total_materials"],
                        c["fee_cny"] if c["live_verified"] else "未核实", c["unverified_count"]) for c in r["candidates"])))
    out.append('<p>* 物料价按 USD 列示，币种未获官方明文确认。替代费以人民币计（经济型口径，FEE-01）。</p></section><section><h2>候选明细</h2>')
    out.append(_candidates(r))
    return ''.join(out) + '</section>'


def _verdict(rep):
    v = rep["verdict"]
    out = ['<section><h2>三态裁决</h2><p>%s</p>' % _esc(v["gating_rule"])]
    out.append(_table(["rule_id", *STATES], ((rid, *(counts[s] for s in STATES))
                                             for rid, counts in v["by_rule"].items())))
    out.append(_details("逐项裁决与证据", _table(["行号", "位号 / C 码", "rule_id", "状态", "门控", "说明", "证据"],
        ((o.get("line_no"), o.get("designators") or o.get("code") or o.get("ccode"), o["rule_id"], o["state"],
          "永久未核实" if o["permanent"] else ("是" if o["gating"] else "否"), o["text"], o["evidence"])
         for o in rep["result"]["outcomes"]))))
    return ''.join(out) + '</section>'


def _verification(rep):
    v, mv = rep["verification"], rep["manifest_verify"]
    fee = v["fee_recompute"]
    out = ['<section><h2>独立重算校验</h2><p>通过 %s / %s 项，未通过 %s 项。</p>' %
           (_esc(v["passed"]), _esc(v["total"]), _esc(v["failed"]))]
    if fee["reported"] or fee["recomputed"]:
        out.append('<p>替代费（CNY）报告 %s · 重算 %s · %s</p>' %
                   (_cell(fee["reported"]), _cell(fee["recomputed"]), "一致" if fee["match"] else "不一致"))
    if v.get("skipped_not_live"):
        out.append('<p>缺少装配数据，跳过 %s。</p>' % _cell(v["skipped_not_live"]))
    out.append(_details("重算明细", _table(["检查项", "结果", "说明"], (
        (c["name"], "PASS" if c["pass"] else "FAIL", c["detail"]) for c in v["checks"]))))
    out.append('</section><section><h2>证据链校验（manifest）　<strong data-state="%s">%s</strong></h2>' %
               (_esc(mv["state"]), _esc(mv["state"])))
    if mv.get("reason"):
        out.append('<p>%s</p>' % _esc(mv["reason"]))
    for key, label in (("step1", "第 1 步 · 原始文件 SHA256 哈希"), ("step2", "第 2 步 · 库存与价格数值回溯")):
        step = mv[key]
        out.append('<h3>%s</h3>' % _esc(label))
        if step is None:
            out.append('<p>未执行</p>')
        else:
            out.append('<p>共 %s 项，未通过 %s 项。</p>' % (_esc(step["total"]), _esc(step["failed"])))
            if step["failures"]:
                out.append(_table(["未通过项", "说明"], ((x["name"], x["detail"]) for x in step["failures"])))
    return ''.join(out) + '</section>'


def _sources(rep):
    c = rep["commentary"]
    out = ['<section><h2>大模型解读</h2><p>%s · 已丢弃 %s 段</p>' %
           (_esc(c["reason"] or c["model"]), _esc(len(c["dropped"])))]
    if not c.get("guard", True):
        out.append('<p>已关闭证据校验，仅供对照实验，不得作为正式报告。</p>')
    for p in c["paragraphs"]:
        out.append('<h3>%s</h3><p>%s</p><small>引用事实 %s · 证据 %s</small>' %
                   (_esc(p["title"] or "解读"), _esc(p["text"]), _cell(p["facts"]), _cell(p["evidence"])))
    out.append(_items([d["reason"] for d in c["dropped"]]))
    out.append('</section><section><h2>数据源</h2>')
    out.append(_table(["来源", "状态", "说明"], ((x["label"], x["status"], x["detail"])
                                          for x in rep["data_sources"].values())))
    out.append('<p>可贴性只看装配库存。零售库存仅供参考。</p>')
    out.append(_items(rep["degradations"]))
    out.append(_details("引用规则", _table(["规则", "标题", "来源", "原文摘录"],
        ((x["rule"], x["title"], "%s %s" % (x["source_title"], x["source_url"]), x.get("citation"))
         for x in rep["rules_cited"]))))
    out.append(_details("证据索引", _table(["编号", "类型", "来源", "查询时间", "成功"],
        ((e["id"], e["kind"], e["source"], e["query_time"], "是" if e["ok"] else "否")
         for e in rep["evidence"].values()))))
    return ''.join(out) + '</section>'


def render_html(rep):
    """仅消费已经生成的报告，不重新读取文件或请求数据。"""
    r, v = rep["result"], rep["verdict"]
    audit = r["kind"] == "audit"
    src = r.get("inputs", {})
    name = (src.get("entry_files") or [src.get("project") or src.get("bom") or rep["meta"]["run_dir"]])[0]
    title = os.path.basename(os.path.normpath(name))
    kind = "可贴性审计 · audit" if audit else "器件选型 · select"
    # 只允许随报告附带的固定筛选脚本运行。
    digest = base64.b64encode(hashlib.sha256(_SCRIPT.encode("utf-8")).digest()).decode("ascii")
    out = ['''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'sha256-%s'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>%s · %s</title><style>%s</style></head><body><main>''' % (_esc(digest), _esc(title), _esc(kind), _STYLE)]
    out.append('<header><div class="flex"><div>%s<h1>%s</h1></div><div><strong data-state="%s">%s</strong>'
               '　退出码 %s</div></div><small>生成于 %s · 只读契约 · 不登录、不下单、不访问购物车或支付接口</small></header>' %
               tuple(map(_esc, (kind, title, v["state"], v["state"], v["exit_code"], rep["generated_at"]))))
    out.extend((_metrics(r, v), _audit(rep) if audit else _select(rep), _verdict(rep), _verification(rep), _sources(rep)))
    out.append('<footer><h2>本工具不证明什么</h2>%s<small>%s<br>运行目录　%s</small></footer></main>' %
               (_items(rep["limits"]), _esc(rep["meta"]["command"]), _esc(rep["meta"]["run_dir"])))
    if audit:
        out.append('<script>' + _SCRIPT + '</script>')
    return '\n'.join(out) + '</body></html>\n'
