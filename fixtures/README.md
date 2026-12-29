# fixtures/：精简快照子集（本地生成，不随仓库分发）

#嘉立创EDA AI生态热身赛

回放/离线模式（`test_cases/run_all.sh --replay`）用一份**精简快照子集**，让 TC1–TC5 不依赖全量快照也能完整回放（TC6–TC8 用提交在仓库里的合成数据，不需要子集）。

**这个子集的数据文件不在仓库里。** 子集源自 jlcparts 快照，而快照里的数据来自 LCSC/JLCPCB；按 LCSC 的条款（官方 API 条款与用户协议 8.1，不得把其数据托管或提供给第三方），公开分发有风险，所以仓库只保留生成方法，数据在你本机生成，生成后被 `.gitignore` 排除（`fixtures/snapshot-subset-*`）。

## 本地生成

回放需要三类本地数据，**都不随仓库分发**：① `test_cases/*/fixtures/raw/`（接口原始响应）、② `test_cases/*/fixtures/llm/`（模型调用记录）、③ 本目录的精简快照子集。按顺序在本机生成：

```bash
scripts/fetch_snapshot.sh                 # 1. 下载公开快照（约 495 MB，解压 4.1 GB），放到 data/jlcparts-<日期>/
export BOM_AGENT_SNAPSHOT=$PWD/data/jlcparts-<日期>/cache.sqlite3
test_cases/run_all.sh --record            # 2. 实时运行 TC1–TC5（需要网络；TC4/TC5 需要模型通道），生成 ① 和 ②
scripts/build_snapshot_subset.py          # 3. 回放 TC1–TC5 并记录快照查询，生成 ③ fixtures/snapshot-subset-<日期>.sqlite3
test_cases/run_all.sh --replay            # 4. 之后即可离线回放
```

生成后，回放模式默认读 `fixtures/` 下的子集；显式 `--snapshot` 优先；没有子集时才用全量快照（若也没有，`select` 会提示去生成）。

## 子集是什么（开发机上的一次生成结果，供参考）

| 项 | 内容 |
|---|---|
| 来源 | jlcparts 夜间快照 `cache.sqlite3`（<https://yaqwsx.github.io/jlcparts/data/>） |
| 快照日期 | 2026-12-22（全量库内最大 `fetched_at` = 2026-12-22 09:51:09 UTC+8） |
| 每行附加字段 | `source`、`snapshot_date`；其余列原样复制 |
| 文件头 | 子集内的 `meta` 表保存来源、快照日期、抽取日期、抽取规则、全量规模，`subset = 1` |
| 规模 | 290 行 / 352,256 字节（344 KiB）；全量 6,511,372 行 / 4,118,228,992 字节；行数占 0.00445%，大小占 0.0086%（约 1/11,700） |
| 构成 | BOM 的 C 码 20 行，select 候选池 224 行，替代件检索前缀 48 行（10 次检索）；有的行满足多条规则 |

## 抽取规则

只收 TC1–TC5 回放时**实际用到**的行：

1. BOM 中每个 C 码的元数据查询。
2. select 候选池：LDO、封装 SOT-223 前缀、输出电压 3.3V、固定输出的全部预筛行（TC2、TC4）。
3. 替代件检索：每次检索有序结果里，取到「实际送去实时核实的最后一个候选」为止的前缀。
4. 按型号精确匹配的结果（现有用例没有用到）。

行按 `lcsc` 升序存放，与全量保持相同的扫描顺序。

## 使用规则

- 子集里没有的料号一律按「未核实」处理：快照元数据标未核实，报告「降级记录」写明；**不回落到全量快照**，即使本机有全量快照。
- 实时模式（不带 `--replay`）不变，仍用全量快照。
- 子集只保证 TC1–TC5 的回放结果与全量快照一致（在开发机上已逐项比对：判定、替代件候选与档位、候选与排名、检索统计、合计都相同）。

## 重新生成与测试

```bash
scripts/build_snapshot_subset.py          # 用例或检索逻辑改动后重新生成
python3 -m unittest tests.test_subset     # 子集的头信息、逐行与全量一致、不回落全量的测试；没有子集时自动跳过
```
