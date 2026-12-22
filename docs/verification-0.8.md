# 原生验收记录与调用示例 · 0.8.1

2026-12-22　Windows x64 · 斯维尔 2025 简体中文 · ZWCAD OEM 2021 · WPS

本页记录不同软件样例的累计实测。它们使用不同图纸、城市和工作目录，不能合并为某个项目的绿建评价。原始工程、登录信息、厂商软件、计算结果以及含本机路径的任务文件均留在本机。公开仓库只含连接器、测试代码与汇总说明。

后续版本加入了日照重复网格对照、离线交付和接收方校验，见[0.9 成果归档说明](delivery.md)。0.10 版实测补充见[连续光伏计算、海绵专篇与报告原图](verification-0.10.md)。下表保留 0.8.1 的当时状态。

## 13 个模块分别做到哪一步

“回写恢复”表示改值、确认、重开核对，再恢复原值。窗口布局检查只能证明识别到了预期控件。导出的 Word 通过文稿正文检查，PDF 列的页数来自 WPS 转换文件的页树。空格用“待验”标出。

| 模块 | 对应的原生实测范围 | Word | PDF 页数 |
| --- | --- | --- | ---: |
| SUN 日照 | 日照标准回写恢复、区域日照、图层标注表和分档重绘 | 待验 | 待验 |
| DALI 采光 | 采光设置回写恢复。另有独立 Radiance 小院测试 | 待验 | 待验 |
| VENT 通风 | 工程设置试填取消、室外参数提交、算例输入回读。零网格后用随附求解器分季复跑。已验证迭代对照与截面导出 | 待验 | 待验 |
| BECS 节能 | 工程设置回写恢复、报告及 WMF 文件 | 已验 | 30 |
| BESI 能耗 | 工程设置回写恢复与报告 | 已验 | 29 |
| PHES 超低能耗 | 工程设置窗口识别、随报告计算。PDF 超时后按原编号复查成功 | 已验 | 20 |
| ITES 舒适温度 | 工程设置窗口识别、报告、BMP、DB 及 YYFX 文件 | 已验 | 75 |
| TERA 热环境 | 工程设置回写恢复、报告及 BMP 文件 | 已验 | 9 |
| BECH 暖通 | 工程设置窗口识别、全年负荷计算、原生 Excel 和 Word | 已验 | 12 |
| CEEB 碳排放 | 工程设置与命令路径检查，尚缺完整结果样本 | 待验 | 待验 |
| SEDU 声环境 | 工程设置回写恢复，尚缺完整报告样本 | 待验 | 待验 |
| BPV 光伏 | 工程设置回写恢复、整图精算、经济分析、原图与 Word 分步实测。合并入口待复测 | 已验 | 20 |
| SPON 海绵城市 | 工程设置回写恢复、海绵城市设计专篇导出与指标检查 | 已验 | 17 |

本轮新增 BECH、BPV、SPON 三个模块的 Word。其余五份沿用之前的已核验原生文稿，在本轮重新转换并检查 PDF。逐时 Excel 只在 BECH 上实测成功。BPV 取得 CSV、XML 和图片，未确认其经济分析能原生导出 Excel。不能将同一个文件的格式转换计作一次新计算。

## 开始前

- 把可信的 DWG 及配套资料复制到 `cases/模块代码/算例名/`，一图一目录。下面的路径、地点和任务号都需要换成实际值。`drawing` 相对模块目录，使用正斜杠。
- 先调用 `native_doctor` 确认指定模块状态，再用 `native_profile` 查询 `automation.parameters`、`automation.report` 和本机菜单。`sample_exports` 表示历史样例。当前会话是否可用由诊断和握手决定。
- `native_prepare` 先预览，确认使用副本后传 `execute=true`。首次启动、加载插件和计算可能弹出窗口。登录、产品授权及系统安全确认由使用者处理。`ignore_missing_shx=true` 只用于本次允许忽略缺字库的测试，正式图纸优先补齐字体。
- 使用一个持续连接的 stdio 客户端。对同一个实例一次只做一项操作。记录返回的 `run`，每隔数秒轮询。关掉客户端可能中断子进程。遇到超时先查回执、文稿和目录，避免重算或重复提交。
- 安装器不包含软件授权。`NETLOAD` 仅用于加载中望插件。更换 DLL 后需要新的测试会话。若启动自客户端的宿主包身份异常，可保存工作，从开始菜单单独打开对应模块后再连接。不要关闭已有工程来腾出实例。

### 常见阻塞

| 状态 | 处理方式 |
| --- | --- |
| `waiting_login` | 对应模块正在等待用户登录。只在厂商软件中操作，随后再次诊断 |
| `license_missing` | 同一模块进程的登录窗口旁出现“找不到该产品授权信息”。停止派发，核对产品、年份与账号授权范围，必要时联系授权管理员。无法由此认定密码错误或授权过期 |
| `operator_required` / `dialog_open` | 核实原生窗口内容和已有任务。保留安全设置，不重复提交 |
| `launch_pending` / `initializing` / `busy` | 查询原任务或稍后重查。不要反复启动 |
| `another_drawing_active` / `different_plugin_loaded` | 确认工作副本和插件路径。保存工作后再切换实例 |
| `loaded` / `ready` | 已加载业务组件或已有匹配绑定。仍需 PING 检查命令回执 |
| `connection_blocked` | 查询返回的原因，尚未派发业务命令。排除原因后再决定是否另建任务 |
| `evidence_changed` | 已验文稿发生变化或缺失。保留现场并重新核对原件和摘要 |

复现实例中，SPON 在一个已授权会话成功导出专篇。之后新会话收到缺少该产品授权的提示，诊断能区分同时等待登录的 BPV。该次 SPON 连接测试停止，业务命令派发数为零。诊断只匹配指定进程的授权提示静态文本，不读取登录输入框。

## 调用示例

以下 JSON 是各工具的参数。执行类调用先传 `execute=false` 预览，核对后再传 `true`。原生报告使用 `native_report_status` 查询同一 `run`。只有 `state=exported` 且 `export_verified=true` 才把本次文稿计为已导出。该标志不评价建筑性能。

### 暖通全年逐时表和图

用 `native_report` 对已确认地点的样图请求全年计算。

```json
{"module":"BECH","drawing":"Office/Office.dwg","calculate":true,"weather_site":"浙江-杭州","report_format":"excel","execute":false}
```

将 Excel 任务号交给 `native_annual_load`。对已有工作簿也可在同一副本目录内指定 `filename`。原生 Word 用 `native_report` 另传 `report_format="word"` 和 `calculate=false`，保留已计算的模型与结果。

```json
{"drawing":"Office/Office.dwg","report_run":"替换为已验Excel任务号","export_csv":true,"export_board":true}
```

- 杭州办公样例在本机从计算到 Excel 约 291 秒。逐时表包含连续 8,760 小时，热负荷峰值 437.811 kW，冷负荷峰值 370.838 kW。按小时积分为 117,914.549 和 223,723.391 kWh。负荷积分与设备用电量的口径不同。
- 检查全年起止、单位、连续性、有限数值和闰年时数。空模板、重复或缺失时刻不能充当结果。导出 `hourly.csv`、`monthly.csv`、`annual.svg` 与统计摘要。具备微软雅黑字体时另出 PNG。

### 光伏发电与报告

有既有原生结果时，用 `native_report` 传 `module="BPV"`、`calculate=false`、`report_format="word"`。新算使用下面的实验入口。它对整个测试图选择组件和遮挡物，核对精算及气象地点，要求新的独立结果目录。不要对多方案混在一起的图纸使用整图选择。

```json
{"module":"BPV","drawing":"Solar/Trial.dwg","calculate":true,"weather_site":"北京","report_format":"word","export_despite_pv_warning":false,"execute":false}
```

若软件提示经济效益极低，默认停止。仅在明确希望保留警告并导出文稿时传 `export_despite_pv_warning=true`。此开关不修改经济参数，也不表示指标合格。复核既有原始数据用 `native_pv_yield`，可选传入同一副本的 Word 任务号。

```json
{"drawing":"Solar/Trial.dwg","report_run":"替换为已验Word任务号","export_csv":true,"export_board":true}
```

- 北京样例为 393 块组件、143.28 kWp。原生逐时 CSV 共 8,760 行，合计约 159,322.936 kWh。按软件首年 5% 衰减复核后，原生 XML 首年发电量为 151.3568 MWh，Word 显示 151.36 MWh。逐月核对保留舍入差。该样例未收回投资，不能将零年显示解释为立即回本。
- CSV 没有时间戳，输出保留行号，不推定具体日期或时刻。`word_totals_match` 表示报告数值匹配。`source_bound=false` 表示早期任务未同时固定原始数据摘要，即使累计值相符也保留该限制。
- 实测原图包含四张 PNG。软件另将 BMP 编码的遮挡分析图命名为 `ReportPics/遮挡分析图.jpg`，扫描仅对该 BPV 文件核实 BMP 格式并标注 `extension_mismatch`。原件不改名。`pv.svg`、`pv.png` 和两份 CSV 为 MCP 派生文件。

### 海绵专篇、PDF 与延迟文件

- 使用 `native_report` 传 `module="SPON"`、`report_format="word"`，核对原生专篇标题和指标。海口样例实测通过，另一份缺少当地降雨资料的图纸停止处理。工具不代换城市。
- 用 `native_pdf_export` 指明同一副本与已核验的 Word 任务号。另存副本后由 WPS 转换，再复核摘要、页数和页面尺寸。未传 `report_run` 时仅接受副本目录唯一可核验的 Word。
- `native_artifact_scan` 可只读扫描 `office`、`pdf`、`cad`、`image`、`data` 或 `all`。延迟导出的扫描结果和 PDF 可用 `native_artifact_collect` 传原 `run` 复查。保留最初记录，不重发。`native_run` 工作流的迟到文件使用 `native_collect`。

```json
{"module":"SPON","drawing":"Water/Office.dwg","report_run":"替换为已验Word任务号","execute":false}
```

### 通风复跑诊断

先调用 `native_wind_status` 并传入原始 `native_parameters` 的任务号。只对本次提交、原队列已结束且为零网格、未产生网格文件的工况使用 `native_wind_recover`。一次处理一个 `case`，轮询同一编号。保留原工况和厂商队列。完成后使用下列 `native_wind_status` 参数，诊断不会再次发起求解。

```json
{"run":"替换为原始通风参数任务号","include_recovery":true,"export_csv":true,"export_board":true}
```

- `cases` 仍表示原队列。`recovery_diagnostics.recoveries` 另列隔离复跑的步数、场记录、摘要和日志证据。仅查原队列时省略三个布尔参数。要完整核对原始输入与场文件，请保留原副本和任务目录。
- `complete` 仅表示各工况的诊断资料完整。`solver_reported_convergence` 只认与末步相符的 SIMPLE 收敛声明。缺少声明、零网格、队列提示完成和达到迭代上限都不能推断结果合格。
- `wind_residuals.csv` 保留每步各变量每次线性求解的序号、初始残差、最终残差和内迭代次数。`wind_residuals.svg` 以统一对数刻度比较每步首次求解的初始残差。装有微软雅黑时另出 300 dpi PNG。原始零值保留在 CSV，在图上用底线下方短标记显示。
- 本版复跑同时记录日志、控制文件、实际网格与速度压力场的 SHA-256。早期记录可能只有 U/p 摘要，以 `solver_files_bound_at_run=false` 标识。复核时记录的日志摘要不追溯为求解时的摘要。
- 当前只识别自第 1 步开始、步数连续、每步都有 Ux、Uy、Uz、p 的稳态单进程日志，可含 k、omega、epsilon。暂不拼接重启或并行日志。每组最多三个季节，每份日志最多 32 MiB、20,000 步。

#### 同一网格提高迭代上限

下例适用于原复跑到 100 步、日志无收敛声明、写出间隔能整除 400 的算例。每个工况先调用 `native_wind_recover` 预览。保留原任务号和工况号。

```json
{"run":"替换为原始通风参数任务号","case":"替换为本次算例编号","iteration_cap":400,"execute":false}
```

1. 核对 `comparison` 中的原始步数和文件摘要，再把 `execute` 改为 `true`。在同一连接中按原参数轮询，直到 `fields_read` 或明确的失败状态。不同季节逐个执行。零值或省略 `iteration_cap` 始终指向原参数复跑。
2. 仅允许提高上限，最高 2,000 步。原控制文件必须符合从零开始、步长为 1、按步写出 ASCII 的稳态设置。工具在另外的目录从零求解，只改 `system/controlDict` 的 `endTime`。沿用已复核网格、初始场、边界条件和收敛控制。原始队列仍保留零网格记录。
3. 对同一组上限调用 `native_wind_status`。下例同时复核前 100 步的残差记录，切取水平面并输出图表。省略 `section_z_m` 可单独查看残差。省略两个导出开关只返回统计。

```json
{"run":"替换为原始通风参数任务号","iteration_cap":400,"section_z_m":1.5,"export_csv":true,"export_board":true}
```

#### 三季室外风场实测

同一 VENT 测试图的原队列显示完成、网格数为零。隔离复跑后，三季各自前 100 步的线性求解记录与提高上限后的前 100 步全部相符，`baseline_residuals_match=true`。夏季和过渡季的入口条件相同，两者分别划网，单元数略有差异。

| 季节 | 原输入风速与方向 | 网格单元 | 100 步上限 | 400 步上限下 SIMPLE 声明收敛的步数 | 截交单元 | 全截面面积加权平均风速 |
| --- | --- | ---: | --- | ---: | ---: | ---: |
| 夏季 | 3.9 m/s，247.5° | 291,713 | 无声明 | 164 | 21,605 | 2.164 m/s |
| 过渡季 | 3.9 m/s，247.5° | 291,687 | 无声明 | 164 | 21,605 | 2.165 m/s |
| 冬季 | 3.7 m/s，225° | 329,090 | 无声明 | 211 | 23,381 | 1.978 m/s |

- `section_z_m` 是求解器坐标系中的绝对 Z 值，不能自动换算为距当地地面高度。当前输出覆盖整个流体截面。作人行区判断前还应配准坐标、核对风向与地面标高、裁剪评价区域并检查网格敏感性。
- 工具沿实际网格边截交，按面邻接关系闭合多边形，不做平滑插值。CSV 包含单元编号、多边形 WKT、面积、Ux、Uy、Uz、三维速度模长和运动压力。后者保留 `m²/s²`，不可直接当作 Pa。多重截交、面拓扑不闭合、量纲异常或导出期间文件改变时停止发布该组结果。
- 三季共 66,591 个截交多边形，另用 Shapely 检查有效性、单元面积及并集面积，独立复算两项加权均值。分季面积和与并集面积差的绝对值均小于 0.000001 m²。
- `wind_speed_limit_400` 与 `wind_pressure_limit_400` 在各自图内跨季节统一分档，压力以零为分界。`summary.json` 记录摘要和各档面积占比。以上均为随附求解器输出的二次分析，未取得 VENT 原生 Word，也未对实际设计作达标判断。

### CAD 图纸与回执

`native_run` 的空命令列表只做连接测试。确认同一会话握手后可预览下列请求。使用 `workflow_status` 查询，按每条命令的 `job_id` 核对本次文件证据。

```json
{"module":"BPV","drawing":"Solar/Trial.dwg","commands":["GBSDWG","GBSDXF"],"scenario":"导出测试副本","parameters":{},"launch":false,"execute":false}
```

`GBSDWG` 通过中望导出副本并重读。`GBSDXF` 调用中望导出，再用 ezdxf 读取和审计。BPV 实测 DWG 重读前后各 485 个模型空间实体。该 DXF 在中望 DxfIn 重读阶段出现异常，独立读取实文件得到 485 个实体、零错误、零修复。更新后的回退逻辑已编译并做离线测试，仍待新授权实例完整复跑。`cad_reopened=false` 时不可宣称中望已重读。实体数相同也不能证明自定义对象和专业属性完整。

## 回归方法

运行 `01-setup.cmd` 后，在解压目录的 PowerShell 中运行以下命令。原生日照标注和 CSV 制图随基础安装提供，完整测试集不依赖 02 的可选求解器。

```powershell
.\03-check.cmd
.\05-doctor.cmd
.\.venv\Scripts\python.exe -X utf8 -m unittest discover -s tests -v
```

03 检查配置和 MCP 工具。05 生成 `diagnostics.local.json`，只报告安装、依赖、编译及模块状态。单元测试使用临时目录和合成样本，插件契约测试使用模拟宿主。`02-solvers.cmd` 与 `04-demo.cmd` 另测独立求解器。上述检查都不能替代真实软件授权、工程建模、实机回归和专业复核。
