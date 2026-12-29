#!/usr/bin/env bash
# 运行全部 8 个用例并汇总。用法：./run_all.sh [--replay|--record]
# 不带参数：实时请求（路 3 只读，间隔 ≥0.6s；TC4/TC5 还会调用本机大模型网关），约 5-8 分钟；
# --record：实时运行，并把原始响应和模型调用保存成本地 fixtures（这些数据不随仓库分发，克隆后用这一步在本机生成）；
# TC6–TC8 使用提交在仓库里的合成数据，任何模式下都是回放（不联网），CI 也能跑；
# --replay：回放本地 fixtures（原始响应 + 模型调用记录），不发网络请求、不访问模型；需要先 --record 生成过。
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODE_ARG="${1:-}"
fail=0
echo "用例                     断言  通过  失败  快照来源        替代费重算"
for tc in tc1_stm32_audit tc2_ldo_select tc3_shortage_alt tc4_nl_select tc5_alt_review tc6_mutants tc7_eprj3_audit tc8_mcp_smoke; do
  log="$(mktemp)"
  "$HERE/$tc/run.sh" $MODE_ARG > "$log" 2>&1
  rc=$?
  summary=$(grep -E "^== 汇总" "$log" | tail -1)
  fee_all=$(grep -E "^独立重算校验" "$log"); nfee=$(echo "$fee_all" | grep -c .); nok=$(echo "$fee_all" | grep -c "一致$")
  n=$(echo "$summary" | sed -E 's/.*断言 ([0-9]+).*/\1/'); p=$(echo "$summary" | sed -E 's/.*通过 ([0-9]+).*/\1/'); f=$(echo "$summary" | sed -E 's/.*失败 ([0-9]+).*/\1/')
  if [ "$nfee" -ge 1 ] && [ "$nfee" = "$nok" ]; then feeok="一致（$nok/$nfee 次重算）"; else feeok="不一致/缺失（$nok/$nfee）"; fi
  if [[ "$tc" == tc[678]_* ]]; then
    src="无(合成数据)"
  else
    run_dir=$(grep -E "^== 用例" "$log" | head -1 | sed -E 's/.*(运行目录 |A=|M=)([^ ]+).*/\2/')
    src=$(python3 -c "import json,sys; m=json.load(open('$run_dir/report.json'))['meta']; print('精简子集' if m.get('snapshot_is_subset') else ('无(合成数据)' if not m.get('snapshot_path') else '全量快照'))" 2>/dev/null || echo "?")
  fi
  printf "%-24s %-5s %-5s %-5s %-14s %s\n" "$tc" "$n" "$p" "$f" "$src" "$feeok"
  [ "$rc" = 0 ] && [ "${f:-1}" = "0" ] || { fail=1; grep -E "^FAIL" "$log"; }
  mode="${MODE_ARG#--}"; mode="${mode:-live}"
  cp "$log" "$HERE/$tc/last_run_$mode.log"
  rm -f "$log"
done
exit $fail
