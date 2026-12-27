#!/usr/bin/env bash
# 用法：./run.sh            实时请求（路 3，间隔 ≥0.6s，只读）
#       ./run.sh --record   实时运行并把原始响应存成本地 fixtures/raw（不随仓库分发，克隆后先跑一次）
#       ./run.sh --replay   回放本地 fixtures/ 里的原始响应，不发网络请求
# 前提：data/jlcparts-20261222/cache.sqlite3 存在（或设置 BOM_AGENT_SNAPSHOT）
set -u
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source "$HERE/../_run_common.sh"
run_case "$HERE" select "$@" -- --qty 100 --top 3 --llm off
