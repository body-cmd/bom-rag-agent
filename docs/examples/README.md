# 示例

## run-manifest.sample.json

一次运行的证据清单（`manifest.json`）样例，来自对 TC6 干净对照 BOM 的回放运行（`test_cases/tc6_mutants/run.sh` 里的 C 组）。
**只含合成数据**：清单里的文件是 `test_cases/tc6_mutants/synthetic/raw/` 下提交在仓库里的合成响应，C 码是 `C9990xxxxx`，不对应任何真实料号。

清单只含：每个原始响应文件的相对路径、SHA256、字节数、查询时间、HTTP 状态，以及字段路径索引（报告里的库存、价格应该能在原始响应的哪些字段找到）。**不含任何接口数值**。

用它做两步校验：

```bash
# 在仓库根目录。第 1 步（哈希）对清单里登记的文件逐个重算 SHA256
python3 - <<'PY'
import json
from bom_agent.manifest import verify_hashes
m = json.load(open("docs/examples/run-manifest.sample.json"))
bad = [c for c in verify_hashes(m) if not c["pass"]]
print("登记文件 %d 个，哈希不一致 %d 个" % (len(m["entries"]), len(bad)))
PY

# 完整两步（哈希 + 报告数值回溯）针对一次真实运行目录：
./bom-agent audit --bom test_cases/tc6_mutants/input_clean.csv --replay test_cases/tc6_mutants/synthetic --no-snapshot --out /tmp/demo
./bom-agent report --run /tmp/demo --llm off
./bom-agent verify --run /tmp/demo        # 退出码 0=PASS 1=FAIL 2=UNMEASURED
```

改动任意一个合成响应文件（哪怕只加一个空行）或删除它，`verify` 都会退出 1；删除运行目录里的 `manifest.json`，`verify` 退出 2（没有可校验的东西不算通过）。这些负例由 `tests/test_verdict_manifest.py` 覆盖。
