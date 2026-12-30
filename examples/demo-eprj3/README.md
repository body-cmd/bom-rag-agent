# demo-eprj3：最小可解析工程样本

嘉立创 EDA 专业版工程的最小样本，用于 `audit --project` 的离线演示。

- 内容与 `tests/fixtures/eprj3/valid/` 完全相同（单测与演示共用同一份夹具的副本，两处需保持一致）。
- `demo.eprj3` 是工程入口（DOCHEAD + META 的 JSONL），`sheets/01.esch2`、`sheets/02.esch2` 是两张图页。
- 其中 C 码（C999000101、C999000103）、型号（SYN-LDO33 等）均为合成内容，不对应真实器件；配合 `test_cases/tc6_mutants/synthetic/` 里的合成接口响应使用，全程不访问网络。

跑法与实测输出见主 [README](../README.md) 的「一分钟复现」一节。
