"""BOM 与 CPL 位号的双向比对。"""
import os
import re
from collections import Counter

from .verdict import FAIL, PASS, UNMEASURED, outcome

_SKIP = re.compile(r"^(?:MH|TP|FID|MTG)(?:[_-]?\d+)?$", re.I)


def check_cpl(bom_rows, cpl, excluded_designators=None, evidence=()):
    bom, ignored = set(), set(excluded_designators or ())
    for row in bom_rows:
        refs = row.get("designators") or ()
        if row["status"] in ("ok", "ok_cleaned", "no_ccode"):
            bom.update(refs)
        else:
            ignored.update(refs)
    # 工程里同一位号可能还有有效实例，有效行优先。
    ignored -= bom
    layers, placements = Counter(), Counter()
    dnp, dnp_rows = set(), 0
    for row in cpl["rows"]:
        if row.get("layer"):
            layers[row["layer"]] += 1
        if row["dnp"]:
            dnp_rows += 1
            dnp.update(row["designators"])
        else:
            placements.update(row["designators"])

    # 只在 DNP 行出现的位号不要求贴装，不能遮蔽另一条实际贴装记录。
    skipped = {d for d in bom | placements.keys() if d in ignored or _SKIP.fullmatch(d)}
    bom -= skipped | (dnp - placements.keys())
    placed = placements.keys() - skipped
    summary = {k: cpl[k] for k in ("path", "sha256", "encoding", "delimiter", "header_map")}
    summary.update(data_rows=len(cpl["rows"]), layers=dict(layers), bom_count=len(bom), cpl_count=len(placed),
                   matched_count=len(bom & placed), skipped_designators=sorted(skipped), dnp_rows=dnp_rows,
                   dnp_designators=sorted(dnp), missing_in_cpl=sorted(bom - placed), missing_in_bom=sorted(placed - bom),
                   duplicates=sorted(d for d in placed if placements[d] > 1))
    checks = []
    for rid, label, refs in (("CPL-01", "BOM 有、CPL 缺（漏贴风险）", summary["missing_in_cpl"]),
                             ("CPL-02", "CPL 有、BOM 缺（多贴风险）", summary["missing_in_bom"]),
                             ("CPL-03", "CPL 重复位号", summary["duplicates"])):
        checks.append(outcome(rid, FAIL if refs else PASS, "%s：%s" % (label, "、".join(refs) or "无"),
                              designators=refs, evidence=evidence))
    if dnp_rows:
        checks.append(outcome("CPL-04", UNMEASURED, "CPL 含 %d 行 DNP，已排除这些行，请核对装配意图" % dnp_rows,
                              gating=False, designators=summary["dnp_designators"], evidence=evidence))
    return summary, checks


def cpl_summary(cpl):
    """命令行、Markdown 和 HTML 共用的纯文本摘要。"""
    layers = "、".join("%s %d 行" % item for item in cpl["layers"].items()) or "未提供"
    return ["CPL %s（%s，%d 行），层信息：%s" % (os.path.basename(cpl["path"]), cpl["encoding"], cpl["data_rows"], layers),
            "参与比对的位号：BOM %d 个，CPL %d 个，匹配 %d 个。跳过 %d 个位号，DNP %d 行。" %
            (cpl["bom_count"], cpl["cpl_count"], cpl["matched_count"], len(cpl["skipped_designators"]), cpl["dnp_rows"]),
            "CPL-01 CPL 缺少：%s。CPL-02 BOM 缺少：%s。CPL-03 CPL 重复：%s。" %
            tuple("、".join(cpl[key]) or "无" for key in ("missing_in_cpl", "missing_in_bom", "duplicates"))]
