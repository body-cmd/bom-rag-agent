#!/usr/bin/env bash
# TC5：替代件复核。输入是 TC3 的缺货/低库存 BOM；断言替代档位与共有属性，并检查模型解读段只引用证据。
# 用法：./run.sh [--replay|--record]   fixtures/raw 是本用例自己的实时原始响应（模型 prompt 含库存数字，必须与 raw 同一时刻），fixtures/llm 是模型调用记录
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/../_run_common.sh"
export BOM_FILE="$HERE/../tc3_shortage_alt/input_bom.csv" REPORT_LLM=auto RECORD_RAW=1
run_case "$HERE" audit "$@"
