# Week 1 数据核查 spike：BOM 选型 RAG Agent（方向 C）

> 说明（公开仓库整理时追加）：本文引用的原始响应与证据文件（`evidence/probe-raw-1.json` 等）含 LCSC/JLCPCB 的价格库存数据，按其条款**不随仓库分发**，只保留在作者本机；`evidence/probe.py` 可在本地重新生成。正文的实测结论没有改动。

> **已确认决策（用户已接受，2026-12-27）：数据层采用"路 3 为主，快照做检索，官方 API 备用"。**
> 路 3 指免登录实时补查（`jlcpcb.com` SMT 接口取装配库存，`wmsc.lcsc.com` 取零售价和数据手册）；快照指 jlcparts 离线检索层，不提供库存和价格；官方 Open API 在申请获批后替换路 3 的实时部分。
> CLI 状态：Linux 版 4.1.140 已下载并实测，见 §7。

- 项目：eda-ai，嘉立创EDA AI 生态热身赛（截止 2027-02-12）
- 核查日期：2026-12-27（北京时间，UTC+8）
- 范围：只做核查，未写产品代码，未建 GitHub 仓库，未报名立项，未登录任何账号。Linux 版客户端只解压到项目目录运行，没有执行官方 `install.sh`（它需要 sudo 并写入 `/opt`、`/usr/local/bin`、`/usr/share`），没有使用 Wine。运行客户端时它在 `~/.config/LCEDA-Pro` 自动创建了约 1.2 MB 的缓存目录（见 §7.5）。
- 原始证据：[probe.py](evidence/probe.py)（探测脚本，仅用于本次核查）、[probe-raw-1.json](evidence/probe-raw-1.json)（路 1 和路 3 的原始响应）。

## 0. 裁决

**GO。** 路 3（免登录实时补查）三个料号全部成功，路 2（jlcparts 快照）可离线关键词检索，路 1（官方 API）无凭证、未通。C 方向可以继续，条件如下（数据层已被用户接受，CLI 部分见本节末尾）：

1. 实时库存与价格以路 3 的 `jlcpcb.com` SMT 接口为准。该接口是非官方、无文档的公开接口，可能随时变更或加风控。
2. jlcparts 快照只能用于关键词检索、参数筛选和兜底，不能用于库存和价格。实测快照里的库存和价格与实时值偏差很大（见 §3.2）。
3. 官方 API 要尽早申请，作为路 3 的稳定替代。申请需要用户本人操作（见 §5）。

| 路 | 来源 | 结果 |
|---|---|---|
| 路 1 | JLCPCB Open API `getComponentDetailByCode` | **不通**：本机无凭证；无签名探测返回 HTTP 400 `The request authorization cannot be empty.` |
| 路 2 | yaqwsx/jlcparts 快照 | **通**：已下载并解压，662,876 条有货记录，可离线检索；数据偏旧 |
| 路 3a | `wmsc.lcsc.com` 零售详情 | **通**：3/3 成功 |
| 路 3b | `jlcpcb.com` `selectSmtComponentList/v2` | **通**：3/3 成功 |
| CLI | 嘉立创EDA专业版 Linux 版 4.1.140 | **通**：`doctor` 第 2 次返回 `connected: true`（第 1 次冷启动返回 `false`），`mode query` 返回 `HALF_OFFLINE`，`--help` 列出 11 个顶层命令。详见 §7。EDA 工程的读写、导出可以用 CLI 驱动，但本次没有测试 `open`、`invoke` |

**数据层：已接受（路 3 为主，快照检索，官方 API 备用）。CLI：已实测可用，裁决不变，仍为 GO。** 尚未验证的是 CLI 的实际能力（打开工程、导出 BOM 等），这不影响本次裁决，留到后续任务。

## 1. 本机核查表

核查时间：2026-12-27 01:06 起（北京时间）。

| 项目 | 实测输出 | 结论 |
|---|---|---|
| 嘉立创EDA专业版客户端 | 没有装在 Ubuntu 上。只找到一份 Windows 版解压目录：`/media/body/Office/tool/EDA/lceda-pro`（挂载为 `/media/body/Office` 的 NTFS 分区 `/dev/nvme0n1p3`，目录内有 `lceda-pro.exe`、`unins000.exe`）。`version` 文件：`v41.2.1-jlc-sa-win-x64.6`；`resources/app/package.json`：`"version": "4.1.105.0339a6cd"`；`version.txt`：`4.1.105.0339a6cd.9c84fd, 11/17/2026` | 已有 Windows 版，**不是最新版** |
| 官方最新版 | `https://lceda.cn/page/download` 于 2026-12-27 抓取，专业版 Windows x64 为 `lceda-pro-windows-x64-4.1.140.exe`，Linux x64 为 `lceda-pro-linux-x64-4.1.140.zip` | 最新 4.1.140，本机 4.1.105，落后 |
| `lceda-pro` 命令 | `command -v lceda-pro lceda lceda-pro-cli easyeda` 全部无输出；PATH 里没有。`which wine wine64` 无输出 | Ubuntu 系统路径里没有。该行是核查开始时（Linux 版下载前）的状态；Linux 版已在 §7 下载到项目目录并实测 |
| `lceda-pro doctor` / `--help` / `mode query` | Windows 版 `.exe` 在 Ubuntu 上没有运行。此行已被 §7 的 Linux 版实测取代 | 见 §7 |
| CLI 命令的静态线索（非实测，仅供参考） | 对 `resources/app/app.js` 做字符串扫描，发现命令名常量 `doctor`、`ping`、`stop`、`open`、`doc`（含 `doc.api`/`doc.format`/`doc.external`），帮助摘要含 "List sessions"、"List extensions"、"Start MCP server"。**扫描中没有找到 `mode query` 字符串**。安装目录自带 `docs/cli-for-ai.md` 说明 CLI 要求客户端 ≥ v4.1.70，且以安装版本的 `--help` 为准 | 4.1.105 满足 ≥4.1.70；Windows 版 4.1.105 的 `mode query` 字符串扫描无结果，而 Linux 版 4.1.140 的 `--help` 里有 `mode query`，所以静态扫描结果不完整，不要采信 |
| 客户端运行模式 | Windows 版未运行。Linux 版 4.1.140 实测 `mode query` 返回 `HALF_OFFLINE`（§7.5） | 见 §7 |
| Python | `Python 3.12.3` | 通过 |
| Node.js | `v24.19.0` | 通过 |
| git | `git version 2.43.0` | 通过 |
| `gh auth status` | `Logged in to github.com account body-cmd (keyring)`，`Active account: true`，token scopes：`gist, read:org, repo, workflow`。同时登录了第二个账号 `TsukimioRinka`（非活跃） | body-cmd 为活跃账号且有 `repo` scope，应能新建公开仓库。**未实际新建，此点未验证** |
| 磁盘 | `/dev/nvme0n1p6  472G 已用 253G 可用 214G 55%  /media/body/Shared` | 充足 |
| 嘉立创账号登录状态 | **无法确认**。未读取任何浏览器 cookie 或客户端配置；Windows 系统分区未挂载；客户端 `debug.log` 里没有登录相关字样，但这不能证明未登录 | 无法确认 |

## 2. 两个库存池的区别（必须遵守）

- `wmsc.lcsc.com` 返回的是 **LCSC 零售库存**（字段 `stockNumber`）。
- `jlcpcb.com` SMT 接口返回的是 **JLCPCB 装配库存**（字段 `stockCount`、`canPresaleNumber`）。
- **SMT 可贴性判断必须以装配库存为准，两个库存池不能混用。** 实测差距见 §3.3：同一料号的零售库存与装配库存相差约 4 倍到数百倍（例：C14663 零售库存约 10^4 量级，装配库存约 10^7 量级；C8734 零售库存约 10^2 量级，装配库存约 10^5 量级）。如果拿零售库存判断可贴性，会把可贴的料误判为缺货。

## 3. 数据层三条路实测

### 3.1 路 1：JLCPCB 官方 Open API

- 接口：`POST https://open.jlcpcb.com/overseas/openapi/component/getComponentDetailByCode`，body `{"componentCodes": ["C25804", ...]}`，单次最多 1000 个编码。认证为 `Authorization: JOP appid=...,accesskey=...,nonce=...,timestamp=...,signature=...`（HMAC-SHA256）。来源：第三方项目文档 [KiCAD-MCP-Server](https://github.com/mixelpixx/KiCAD-MCP-Server/blob/main/docs/JLCPCB_INTEGRATION.md) 和 [jlcpcb-mcp](https://github.com/eyalm321/jlcpcb-mcp)。我没有在官方文档里直接核对过签名格式。
- 本机凭证：环境变量里无 `JLC*`/`LCSC*`/`EASYEDA*` 名称；家目录和 `~/.config`、`~/.local/share` 下无相关目录；`~/.kiro/settings/mcp.json` 无相关配置。**没有可用凭证。**
- 无签名探测（1 次，无凭证，不属于登录）：
  - 时间：2026-12-27 01:09:40（北京时间）
  - 请求：POST，body `{"componentCodes":["C25804"]}`，无 Authorization
  - 响应：HTTP 400，`{"code":400,"success":false,"message":"The request authorization cannot be empty."}`
  - 含义：接口可达，必须签名。无库存和价格数据。
- 申请入口：<https://api.jlcpcb.com>（官方说明页 <https://jlcpcb.com/help/article/jlcpcb-online-api-available-now>）。
- 申请条件（来自上述官方页面）：需要已有 JLCPCB 账号；审核依据是申请方过往订单、公司和业务情况，**不保证通过**；官方不提供代码评审。具体要填的材料我没有登录开发者门户核对，不清楚，需要用户在申请页上确认。
- 另有两点限制：官方页面写明不得在自己网站使用商标，且网址里不得含 "JLC" 字样，违者暂停 API 权限；第三方文档称该 API 没有关键词或参数化搜索，只有按编码查详情和整库导出，所以搜索必须靠快照。
- **结论：不通（无凭证，未申请）。**

### 3.2 路 2：yaqwsx/jlcparts 快照

- 来源：`https://yaqwsx.github.io/jlcparts/data/`，分卷 `cache.z01`–`cache.z09` 加 `cache.zip`，共 495,426,175 字节，解压后 `cache.sqlite3` 为 4,118,228,992 字节（约 3.8 GiB）。
- 下载：GET，User-Agent 为 `eda-ai-week1-spike/0.1 (read-only research)`，请求间隔 ≥1 秒。10 个文件中有 4 个第一遍失败（`curl: (18) Transferred a partial file`、`SSL_ERROR_SYSCALL`），各续传 1 次后全部成功，大小全部与服务器 `Content-Length` 一致。总耗时约 25 分钟，网络不稳。
- 解压：`zip -s 0` 失败（`invalid compressed data to inflate`），改用 `7z x cache.zip` 成功，输出 `Everything is Ok`。
- 文件位置：`/tmp/eda-spike/jlcparts/x/cache.sqlite3`（临时目录，重启可能丢失；分卷压缩包已删除）。
- 表结构：`meta`（`format = source-db-v2`）、`jlc_components`（6,511,372 行）、`lcsc_components`（76,304 行）。`jlc_components` 字段含 `lcsc`（整数，C 码去掉 C）、`fetched_at`、`category`、`subcategory`、`mfr`（型号）、`package`、`manufacturer`、`library_type`（base/expand）、`preferred`、`stock`、`price`、`attributes`（JSON）、`datasheet`、`assembly_process` 等。没有全文索引，也没有 FTS。
- 数量：`stock > 0` 共 **662,876** 条（用户提到的约 61 万条是旧数字）。其中 `base` 351 条，`expand` 662,525 条，`preferred = 1` 995 条。
- 数据日期：
  - 服务器 `Last-Modified`：2026-12-22 02:27:51 GMT，即北京时间 2026-12-22 10:27。
  - 库内 `fetched_at` 最大值：北京时间 2026-12-22 09:51:09。
  - 核查日是 2026-12-27，**快照已落后 5 天**。我想查 GitHub Actions 运行记录确认夜间构建是否停了，但未认证的 GitHub API 返回 `API rate limit exceeded`，没有重试，所以原因未确认。
- **逐条记录的新旧程度很差**：`fetched_at` 是每个料号自己的抓取时间，不是整库统一时间。有货的 662,876 条里，距快照时间 0–7 天的只有 1,408 条，7–14 天 2,186 条，14–30 天 17,431 条，30–60 天 134,851 条，60–120 天 **507,000 条（76%）**。
- 离线检索实测（SQLite 只读打开，无索引）：
  - `mfr like 'STM32F103%' and stock>0 limit 5`：5 条，0.00 秒。
  - `description like '%100nF%' and package='0603' and stock>0` 计数：245，1.25 秒（全表扫描）。
  - `subcategory like '%Multilayer Ceramic%' and package='0603' and library_type='base' limit 5`：5 条，0.00 秒。
  - 结论：关键词和参数筛选可用，数据规模下无索引也是秒级；做 RAG 需要自建索引或向量库。
- 与实时值对比（快照 `fetched_at` 均为 2026-10-15）：

| C 码 | 快照库存 ÷ 实时装配库存 | 快照首档价 ÷ 实时首档价（路 3b） |
|---|---|---|
| C25804 | 约 0.6（同为 10^7 量级） | 约 3.7 |
| C14663 | 约 1.7（同为 10^7 量级） | 约 3.4 |
| C8734 | 约 2.1（同为 10^5 量级） | 约 1.05 |

（具体数值含 LCSC/JLCPCB 的价格库存数据，按其条款不随公开仓库分发，只保留量级、比值和档数；原始数值见作者本机的运行结果。）

  快照价格币种我没有核实；被动件价格相差约 3.4–3.7 倍，原因不明，可能是旧价格或币种不同。**快照的库存和价格不可用于判断。**快照里的 `library_type`、`preferred`、封装、型号三项在三个料号上与实时值一致。
- **结论：通（可离线检索，作兜底和检索层），但库存和价格不可信。**

### 3.3 路 3：免登录实时补查

通用约定：每次请求使用全新会话，不带 cookie，不登录；User-Agent 为 `eda-ai-week1-spike/0.1 (read-only research; no login)`，没有伪装成浏览器；每个请求只发 1 次，不重试；请求间隔实际约 2–3 秒（要求 ≥0.5 秒）；`allow_redirects=False`。全部请求都没有被拦截（没有 403、验证码或跳转）。

测试料号：C25804（10kΩ 0603 厚膜电阻，Basic）、C14663（100nF 0603 X7R 电容，Basic）、C8734（STM32F103C8T6，Extended，优选）。

**路 3a：`wmsc.lcsc.com`（LCSC 零售库存）**

- 请求：`GET https://wmsc.lcsc.com/ftps/wm/product/detail?productCode=<C码>`，带 `Referer: https://jlcpcb.com/`。端点来自 [jlcpcb-mcp 的 live-client.ts](https://github.com/eyalm321/jlcpcb-mcp/blob/main/src/live-client.ts)。
- 返回：HTTP 200，JSON `{code:200, result:{...}}`，含 `stockNumber`、`productPriceList`（USD 阶梯价）、`pdfUrl`、`encapStandard`、`smtLabel`（BASE/EXPAND）、`isPreSale`、`minBuyNumber`、`paramVOList` 等。

| C 码 | 查询时间（北京） | 状态 | 型号 | 零售库存 `stockNumber` 量级 | smtLabel | 阶梯价档数 |
|---|---|---|---|---|---|---|
| C25804 | 2026-12-27 01:09:44 | 成功 | 0603WAF1002T5E | 10^7 | BASE | 4 档 |
| C14663 | 2026-12-27 01:09:46 | 成功 | CC0603KRX7R9BB104 | 10^4 | BASE | 6 档 |
| C8734 | 2026-12-27 01:09:49 | 成功 | STM32F103C8T6 | 10^2 | EXPAND | 6 档 |

（具体库存与价格不列出：具体数值含 LCSC/JLCPCB 的价格库存数据，按其条款不随公开仓库分发，只保留量级、比值和档数；原始数值见作者本机的运行结果。）

**路 3b：`jlcpcb.com` SMT 选料接口（JLCPCB 装配库存）**

- 请求：`POST https://jlcpcb.com/api/overseas-pcb-order/v1/shoppingCart/smtGood/selectSmtComponentList/v2`，JSON body `{"keyword":"<C码>","currentPage":1,"pageSize":10}`。端点形式来自 [JITX 文档](https://docs.jitx.com/en/latest/_modules/jitxlib/jlcpcb/parts/jlcpcb.html)。注意：官方没有公开文档，这是网站前端使用的内部接口。
- 返回：HTTP 200，`{code:200, data:{componentPageInfo:{total, list:[...]}}}`。每条含 `stockCount`、`canPresaleNumber`、`componentLibraryType`（base/expand）、`preferredComponentFlag`、`componentPrices`（阶梯价）、`leastPatchNumber`、`lossNumber`、`assemblyComponentFlag` 等。
- 关键词是模糊匹配：C8734 返回 13 条（含 DAC8734 等型号包含 "8734" 的料），需要用 `componentCode` 精确过滤，只取等于查询码的那一行。
- 我没有核实 `componentPrices` 的币种；接口名带 `overseas`，数值与 LCSC USD 价接近，推测为 USD。

| C 码 | 查询时间（北京） | 状态 | 装配库存 `stockCount` 量级 | `canPresaleNumber` 量级 | `componentLibraryType` | `preferredComponentFlag` | 阶梯价档数 |
|---|---|---|---|---|---|---|---|
| C25804 | 2026-12-27 01:09:52 | 成功 | 10^7 | 10^7 | base | false | 6 档 |
| C14663 | 2026-12-27 01:09:54 | 成功 | 10^7 | 10^7 | base | false | 6 档 |
| C8734 | 2026-12-27 01:09:56 | 成功 | 10^5 | 10^4 | expand | true | 6 档 |

（具体库存与价格不列出：具体数值含 LCSC/JLCPCB 的价格库存数据，按其条款不随公开仓库分发，只保留量级、比值和档数；原始数值见作者本机的运行结果。）

**两个库存池对比（同一时刻）**

| C 码 | LCSC 零售库存（3a）量级 | JLCPCB 装配库存（3b）量级 | 倍数 |
|---|---|---|---|
| C25804 | 10^7 | 10^7 | 约 4 倍 |
| C14663 | 10^4 | 10^7 | 约 600 倍 |
| C8734 | 10^2 | 10^5 | 约 400 倍 |

- 3a 与 3b 的库存池不同，数值不一致，必须分开存储、分开命名（建议字段名 `lcsc_retail_stock` 与 `jlc_assembly_stock`）。
- 3a 的 `smtLabel` 与 3b 的 `componentLibraryType` 在三个料号上一致（BASE/base，EXPAND/expand）。`preferredComponentFlag` 只在 3b 里有。
- `assemblyComponentFlag` 在三个料号上都是 `false`，含义我没有核实，不要当作可贴性依据。
- 稳定性风险：路 3 都不是官方文档接口；本次测试量很小（6 次请求），没有测试高频、批量或其他 IP 下是否会被风控。
- **结论：路 3a 通，路 3b 通。**

## 4. 合规情况

- 没有登录任何账号，没有复用会话，没有访问订单、购物车和账号区。
- 只访问了公开详情接口、免登录接口和公开静态文件。
- 路 3 与路 1 探测共 7 次请求，每次 1 次，间隔 ≥2 秒；jlcparts 下载间隔 ≥1 秒，4 个失败文件各续传 1 次。
- 没有伪装浏览器 User-Agent。
- 未触碰 campus-agent、pai、大创等其他项目。
- GitHub API 未认证调用 2 次，均被限流，未重试。

## 5. 需要他做的事

1. ~~在 Windows 上实测 CLI~~：已改为在 Linux 版 4.1.140 上实测，见 §7。Windows 版没有测。
2. **决定客户端安装方式**：Linux 版目前只是解压在项目目录里运行，没有系统安装（官方 `install.sh` 需要 sudo 并写系统目录，我没有执行）。要不要系统安装、Windows 版 4.1.105 要不要升级，由他决定。
3. **确认嘉立创账号登录状态**：我无法确认；他在客户端和浏览器里自己看。
4. **申请官方 Open API**：在 <https://api.jlcpcb.com> 用他的 JLCPCB 账号申请 Parts API。审核看订单历史，个人账号可能被拒，需要他决定是否提交，以及填写的材料。我没有代提交。
5. **报名立项**：需要他的嘉立创账号完成，我没有操作。
6. **新建 GitHub 公开仓库**：`body-cmd` 具备 `repo` scope，等他决定后再建（我没有实测创建权限）。
7. ~~决定数据层方案~~：用户已接受（见文档顶部）。

## 6. 对后续设计的提示

- 检索层用 jlcparts 快照（离线，自建索引），每个候选料再用路 3b 补查实时装配库存、库存状态、Basic/Extended 和阶梯价；路 3a 只用于补充数据手册链接和零售价，不用于可贴性判断。
- 对结果必须标注数据来源和查询时间，库存字段要区分 `jlc_assembly_stock` 与 `lcsc_retail_stock`。
- 路 3 失败时的降级顺序：官方 API（若已批准）→ 快照（标明快照日期和逐条 `fetched_at`，且不显示库存和价格数值或标注为不可信）。
- 快照更新问题：下载约 495 MB，实测本机下载需 25 分钟且易中断，需要断点续传。

## 7. 附录：Linux 版实测

### 7.1 官方来源核实

- 官方下载页：<https://lceda.cn/page/download>，2026-12-27 抓取 HTML。
- 专业版 Linux x64 链接文字：`lceda-pro-linux-x64-4.1.140.zip`，页面 `href` 为 `https://lceda.cn/files/lceda-pro-linux-x64.zip`，`data-url` 为 `/files/lceda-pro-linux-x64-4.1.140.zip`。
- `href` 链接返回 HTTP 302，`Location: https://image.lceda.cn/files/lceda-pro-linux-x64-4.1.140.zip`。`image.lceda.cn` 是官方域名下的 CDN，格式与任务里提到的 `https://image.lceda.cn/files/lceda-pro-linux-x64-<版本>.zip` 一致，版本号 4.1.140 来自下载页，没有自编。
- CDN 响应头：HTTP 200，`content-length: 334793351`，`last-modified: Tue, 22 Dec 2026 10:30:49 GMT`。
- 页面同时列出龙芯、申威、arm64 版本，本机是 `x86_64`，选 x64。
- 没有使用任何第三方镜像。

### 7.2 下载与校验

| 项目 | 值 |
|---|---|
| 系统 | Ubuntu 24.04.5 LTS，x86_64，内核 `7.0.0-44-generic` |
| 保存目录 | `/media/body/Shared/比赛/嘉立创EDA/bom-selection-rag-agent/tools/lceda-pro-linux/` |
| 安装包完整路径 | `/media/body/Shared/比赛/嘉立创EDA/bom-selection-rag-agent/tools/lceda-pro-linux/lceda-pro-linux-x64-4.1.140.zip` |
| 大小 | 334,793,351 字节，与服务器 `content-length` 一致 |
| SHA256 | `a8e0c03a841c1d53e7eaf963186b25ed46fb1491777fa084d2a8ce7dc559571f` |
| 下载 | 1 次 `curl`，HTTP 200，耗时 308.9 秒，无重试 |
| 解压目录 | `/media/body/Shared/比赛/嘉立创EDA/bom-selection-rag-agent/tools/lceda-pro-linux/extracted/`，占用 989 MB |
| 可执行文件 | `.../extracted/lceda-pro/lceda-pro`（196,984,632 字节） |
| 版本 | `lceda-pro/resources/app/version.txt`：`4.1.140.8cc86230.76691e, 12/22/2026`；`--help` 首行：`JLCEDA Pro 4.1.140.8cc86230` |

SHA256 是我下载后本地计算的，官方下载页没有公布校验值，所以无法与官方值比对。

### 7.3 安装方式

压缩包内的 `How to install and uninstall LCEDA.txt` 要求运行 `sudo bash install.sh`。读过 `install.sh` 后确认它会：写入 `/opt/apps/lceda-pro` 并 `chmod -R 777`、建 `/usr/local/bin/lceda-pro` 符号链接、写 `/usr/share/applications`、`/usr/share/icons`、`/usr/share/mime`，最后询问是否重启系统。这违反"不放系统盘、不改系统配置"的要求，所以**没有执行 `install.sh`，也没有用 sudo**。改为直接从解压目录运行 `./lceda-pro`，不依赖 `PATH`，不用 Wine。

没有安装到 PATH，所以 `command -v lceda-pro` 仍然找不到命令，下文的命令都用解压目录里的相对路径 `./lceda-pro`。

### 7.4 一个环境陷阱：`ELECTRON_RUN_AS_NODE`

T3 Code 的 shell 里设置了 `ELECTRON_RUN_AS_NODE=1`（`env` 实测）。这个变量会让任何 Electron 程序按 Node.js 解释器运行。带着它运行 `./lceda-pro --help` 时，输出的是 Node.js 的命令行选项，不是嘉立创EDA 的帮助（原因已确认：去掉该变量后输出正常）。所以以下命令都用 `env -u ELECTRON_RUN_AS_NODE ./lceda-pro ...` 运行，只对单条命令去掉这个变量。这是执行环境的污染，不是绕过任何限制。后续脚本调用 CLI 时需要同样处理。

### 7.5 实测输出（北京时间 2026-12-27）

运行位置：`.../tools/lceda-pro-linux/extracted/lceda-pro`，命令前缀 `env -u ELECTRON_RUN_AS_NODE`。输出原文也保存在 `docs/evidence/linux-cli/`。

**`./lceda-pro doctor`（第 1 次，03:00:17 CST，冷启动）**，退出码 0：

```
{"ok":true,"value":{"endpoint":"JLCEDAPro78aa62b6","connected":false,"bridgeVersion":null,"versionMatch":null,"resultChannel":null},"logs":[],"durationMs":3}
```

`doctor` 这次调用后在后台拉起了客户端进程（进程命令行：`.../lceda-pro --no-sandbox --gtk-version=3 --owner --userData=/home/body/.config/LCEDA-Pro/cache.x64.3`）。

**`./lceda-pro doctor`（第 2 次，03:00:31 CST，间隔约 14 秒，期间还执行过 `mode query`）**，退出码 0：

```
{"ok":true,"value":{"endpoint":"JLCEDAPro78aa62b6","connected":true,"bridgeVersion":"4.1.140.8cc86230","versionMatch":true,"resultChannel":null},"logs":[],"durationMs":3}
```

`connected: true`，桥接版本与 CLI 版本一致（`versionMatch: true`）。**没有出现任何登录或联网提示，我也没有登录。** 第 1 次 `connected: false` 应是冷启动时桥接尚未就绪；这是推断，我没有进一步验证原因。

**`./lceda-pro mode query`（03:00:18 CST 与 03:00:31 CST 两次结果相同）**：

```
{"ok":true,"value":{"mode":"HALF_OFFLINE"},"logs":[],"durationMs":1}
```

`mode query --help` 说明可能的值是 `ONLINE`/`OFFLINE`/`HALF_OFFLINE`，并说明没有网络启动时会回落到 `OFFLINE`。当前是 `HALF_OFFLINE`（半离线）。这是客户端的运行模式，不代表账号登录状态。

**`./lceda-pro session list`（03:00:32 CST）**：`{"ok":true,"value":[],"logs":[],"durationMs":0}`，没有会话。

**`./lceda-pro stop`（03:00:41 CST）**：`{"ok":true,"value":"stopping","logs":[],"durationMs":0}`。4 秒后检查，没有残留的 `lceda-pro` 进程。

**`./lceda-pro --version`**：`{"ok":false,"error":{"code":"UNKNOWN_FLAG","message":"Unknown global flag: --version"}}`，不支持 `--version`，版本看 `--help` 首行。

**`./lceda-pro --help`（03:00:06 CST）**，退出码 0，stderr 为空，原文如下：

```
JLCEDA Pro 4.1.140.8cc86230

Usage:
  lceda-pro <command> [options]
  lceda-pro [global flags]

Commands:
  activate          Bring the server window up and focus it
  open              Open a project and return its session id; keep reusing that id (--session) for later commands on the same project instead of opening again (each open creates a new session and window); .eprj3 folder projects stay in two-way sync with the editor (disk edits reload automatically, editor saves land on disk automatically); headless by default (--headless keeps the hidden render, --no-headless opens a visible editor window); without --path open a bare editor
  stop              Gracefully stop the server
  doctor            Probe the endpoint and report its identity
  session/          Manage sessions (every editor window has one: opened by this CLI, or opened by the user in the GUI); reuse an existing session id instead of opening again
    list            List sessions (each with origin cli/user, the project path and the window title); reuse one of these ids instead of opening the project again
    close           Close any session. For CLI-opened visible windows it ends the session but leaves the window open and usable (pass --destroy to close the window too); windows the user opened are destroyed (the session ends; use `session abort` to also drop it from the list)
    abort           Force-kill a session (last resort; unsaved edits in its window are lost): closes the window even when visible and removes the session from the list; works on windows the user opened too (the only way to drop a stuck one); prefer `session close`
  mode/             Manage run modes per session (query the global or one session mode; switch a CLI-opened session in place)
    switch          Switch the run mode of one session opened by this CLI (reloads only that session window in place: the session goes back to creating, is probed again, then becomes ready). Other sessions, CONFIG.type and config.json are untouched; in-flight calls of the switched session fail with SESSION_RELOADING
    query           Report a run mode: the global effective one, or one session's mode with --session
  invoke            Invoke a registered function by extension id + name (source runs on the editor command space; extUuid defaults to eda). ok:true means the code ran, not that the operation succeeded
  functions         List extensions known to the session (editor command space extension index)
  extension/        Manage extensions (install, uninstall, change extension settings); every command requires --session
    install         Install an extension into the session: from the extension market with --uuid + --version, or from a local package with --path
    uninstall       Uninstall an extension from the session
    set-status      Change one extension setting (isEnable, isAllowExternalInteractions, isAutoUpdate, isOnlineSync, isShowAtHeaderMenu)
  doc/              Query the editor API reference (eda / external / format)
    api             Query the eda namespace (static editor API) progressively (surface / class / method), or find them by keyword with --search
    external        Query the external namespace (extension-injected API; requires a session) progressively (group / interface)
    format          Query the format namespace (design format reference) progressively (surface / type), or find types by keyword with --search
  format/           Format-data utilities (validate eprj3 source you are writing)
    validate        Validate a complete eprj3 source text file (any extension, e.g. .esch2/.epcb2/.epan2) after generating or editing it: structure, JSON, document headers, required fields, cross-atom references and grouping; run this before opening/saving so write-time defects surface with line/field/hint

Global flags:
  --help              Show help for any command:
    lceda-pro <command> --help
  --search <query>    Fuzzy-search commands when unsure of the name:
    lceda-pro --search <query>
  --mcp stdio|http    Start MCP server (details: lceda-pro --mcp --help):
    lceda-pro --mcp http --port 3030

Session reuse:
  `open` creates a session and returns its id. Keep that id and pass it as --session to every
  later command for the same project; do not run `open` again for each operation. `session list`
  reports the sessions already open, with their project path and window title.

Invocation notes:
  PowerShell does not capture the stdout of this program. Do not use:
    $x = & lceda-pro --help      -> empty
    & lceda-pro --help > out.txt -> empty file
  Use a pipe (`| Out-String`) or Start-Process -Wait -RedirectStandardOutput instead.
```

### 7.6 子命令清单（来自上面 `--help` 原文）

- 顶层命令 **11 个**：`activate`、`open`、`stop`、`doctor`、`session`、`mode`、`invoke`、`functions`、`extension`、`doc`、`format`。
- 其中 5 个是带子命令的分组，共 12 个子命令：`session`（`list`、`close`、`abort`）、`mode`（`switch`、`query`）、`extension`（`install`、`uninstall`、`set-status`）、`doc`（`api`、`external`、`format`）、`format`（`validate`）。
- 帮助里共 23 行命令条目（11 个顶层 + 12 个子命令），可直接执行的叶子命令 **18 个**。
- 全局选项 3 个：`--help`、`--search <query>`、`--mcp stdio|http`（MCP 服务器模式，`--mcp http --port 3030`）。
- 帮助里**没有** `project create`、`pcb route` 这类命令。能做的事是：`open` 打开工程并返回会话 id，`invoke` 调用编辑器 API，`doc` 查 API 和格式文档，`format validate` 校验 eprj3 源码，`extension` 管理扩展。
- 帮助里描述 `.eprj3` 目录工程与编辑器双向同步（磁盘修改自动重载，编辑器保存自动落盘）。`open` 默认无头运行。

### 7.7 副作用与未测项

- 客户端运行创建了 `/home/body/.config/LCEDA-Pro/`（约 1.2 MB，含 `cache.model.2`、`cache.x64.3`、`updater`），位于系统盘家目录。这是客户端的 `--userData` 目录，我没有改任何配置。如果要清理，删除这个目录即可，需要他确认。
- 没有测试 `open`、`invoke`、`doc`、`format validate`、`--mcp`，也没有打开任何工程或窗口。
- 没有测试客户端在线模式、账号登录和嘉立创元件库联网查询。`HALF_OFFLINE` 说明客户端当前没有走完整在线模式，账号登录状态仍然无法确认。
- 客户端用 `--no-sandbox` 启动（`doctor` 自动拉起时的参数，也是官方 `.desktop` 文件里的参数）。
