# 0.18 实测记录与操作步骤

2026-12-23 · Windows x64 简体中文 · 斯维尔绿建 2025 · ZWCAD OEM 2021 · WPS

本版增加 9 个工具。示例用本地任务号替换占位文字。登录、授权与安全确认由使用者完成。源代码中没有图纸、账号、原生文稿或厂商程序。验证范围以对应的样例和文件为限。

## 一次光伏计算，分开核对 Word 和 XLS

1. 准备受信任的独立 BPV 工作图，保留原图及其目录。用 `native_profile`、`native_prepare` 核对模块、实际图纸和宿主。确认地点、组件范围与经济参数。计算结果目录须为空。
2. 下面的参数只适用于对应的北京样例。先调用 `native_report` 预览。核对通过后，保持相同参数并改用 `execute=true`。低收益警告默认停止。只有明确接受带警告的报告时才另加 `export_despite_pv_warning=true`，并在交付中说明。

```json
{"module":"BPV","drawing":"Pilot/Sample.dwg","report_format":"word","calculate":true,"weather_site":"北京","execute":false}
```

3. 保持会话和 WPS 原窗口。用 `native_report_status(run)` 查 Word。新精算成功后会尝试另存伴随的六表 XLS。待 `pv_excel.state` 离开 `working` 后，单独检查 `pv_excel.export_verified` 与 `pv_excel.export_id`。XLS 未确认时保留已核对的 Word。切勿通过重发整个精算来找工作簿。
4. 需要原始数据或补取工作簿时，先调用 `native_pv_excel`，传入 Word 的 `run`。仅在工作簿来源唯一、内容和时间窗相符时执行。回传 `expected_plan_sha256` 等于预览的 `plan_sha256`。用 `include_native_data=true` 同时收取两份 XML、逐时 CSV 和四张原图，执行时沿用相同选项。用 `native_delivery` 分别收录 Word 的 `run` 和工作簿的 `export_id`。
5. `report_format="excel"` 仍专用于 BECH。BPV 的 XLS 来自经济分析后新建的 WPS 表格进程。连接器用 `SaveCopyAs` 取副本，再用独立读取器核对六张表，包括组件、逐月发电、25 年衰减、投资收益、节能减排和分时电价。PDF 由 WPS 转换，读数与重绘图另标来源。

**中断时判断是否可补取。** 若发电量已核验、原经济窗口仍在，且有证据表明尚未请求经济导出，先对原精算号预览 `native_pv_resume`。核对四张稳定原图和预览摘要后用 `execute=true` 与 `expected_plan_sha256` 补请求一次。经济 XML 有效后，在同一副本用 `calculate=false` 单独导出 Word。再取工作簿时 `run` 用新 Word 号，`origin_run` 用中断的精算号。旧回执原样保留。已留下请求标记、证据不够或原窗口不符时停止。

| 样例 | 实机观察 |
| --- | --- |
| 北京简化样例 | 102 块组件，31.11 kWp，首年 39.4776 MWh，25 年 908.3197 MWh。一次连续测试至 Word 约 143 秒，再约 17 秒取得 XLS |
| 投资核对 | 投资约 42.22 万元，累计收入约 30.47 万元。原表静态回收期为“未收回”。保留低收益警告，不能把 XML 的零解释为零年回本 |
| 北京三规格样例 | 393 块组件，143.28 kWp，首年 151.3568 MWh。测试多规格和另一套发电、经济数据 |
| 中断恢复样例 | 从原经济窗口补取，再独立取得 Word 与工作簿。恢复前后的关联编号可追溯 |

实测耗时只供估算。未验证全部模板、正收益项目的 IRR 口径或其他 Office 环境。示例减排按软件系数计算，未扣除设备隐含碳。经济结果不能作为投资建议。

## DXF 兼容副本

默认 AC1027 在本机中望重读未成功。保留默认导出。仅对有宿主验证、结束回执且不超过 32 MiB 的 AC1027 源文件，在原会话另存 AC1024。

1. 取得同一工作图 `GBSDXF` 的 `job_id`，预览 `native_dxf_compat(job_id)`。如空白页挡住唯一目标副本，可先预览 `native_prepare` 的 `activate_existing=true`，核对后回传 `drawing_sha256` 给 `expected_sha256`。不会代为关闭或保存其他图。
2. 核对会话和源文件，再传 `execute=true` 及 `expected_sha256` 等于兼容导出预览的 `source_sha256`。需要升级安装后编译的 `GBSDxf2010.dll`。加载受阻时保留原安全设置。
3. 按返回的 `run` 查 `native_dxf_status`。核对 `reopened_match` 后再交付。超时先复查原号。不要把命令结束等同于读回成功。

BPV 样图的 DWG 和 AC1024 副本都经中望重读，各 485 个模型空间对象。独立读取核对模型与块段、单位、9 个图层的主要属性及 397 个 SWR_ 对象。头段、版本和部分字典存在差异。未验证任意图纸的所有业务语义。

## 让长时间的工程风场计算保留 MCP 连接

从仓库根目录运行 `01-setup.cmd` 和 `02-solvers.cmd`。本例需要本机 VENT 随附求解器及其运行库。合成示例只有 15 个测点。先复制到未占用的模型路径，然后只预览。

```powershell
[System.IO.File]::Copy((Resolve-Path .\examples\wind_court.json).Path, (Join-Path $PWD 'models\wind_court.json'), $false)
.\.venv\Scripts\python.exe -X utf8 examples\keep_session.py wind --model wind_court.json --wind-from W --speed-m-s 4 --preset screen
```

预览确认模型和运行条件。执行时沿用参数，增加 `--execute` 及预览的 64 位 `input_sha256`。每次提交保存返回的任务号。保持终端开启，客户端每 30 秒读一次状态。Windows 下客户端退出可能中断其子进程。此工具不会注册服务、计划任务或自动重试。

```powershell
.\.venv\Scripts\python.exe -X utf8 examples\keep_session.py wind --status <任务号>
.\.venv\Scripts\python.exe -X utf8 examples\keep_session.py wind --resume <已中断任务号>
.\.venv\Scripts\python.exe -X utf8 examples\keep_session.py wind --resume <已中断任务号> --execute <预览摘要>
```

上面尖括号含内容整体替换为实际值。独立采光使用 `daylight` 和相应模型参数。脚本只调用本仓库的 MCP 工具。已有任务的 `--status` 查询一次后退出。它不会接管或保活另一终端。可在 MCP 客户端中直接执行以下四步。

| 工具 | 输入与验收 |
| --- | --- |
| `project_wind` | 先传 `model` 文件名、`wind_from`、`speed_m_s`、`preset`、`iteration_cap`、`section_y_m` 预览。核对后传 `expected_sha256` 与 `execute=true` |
| `project_wind_status` | 传 `job_id`。区分网格、迭代、回读、复核。检查进程创建时间。以查询结果为准，旧任务文件可能仍标记 running |
| `project_wind_resume` | 先预览，再传 `execute=true`。建议同时传 `expected_sha256`。新任务只复用通过原始文件与运行库核对的已完成方案，重算中断的整个方案。请改查新号。若求解器可能仍存活，禁止重复启动 |
| `project_wind_board` | 完成后复读各案。可传不同精度的 `compare_with`，模型与其余条件须匹配。正常输出包括测点、分区、平剖面、残差表和图。用 `export_id` 归档。未通过时只输出诊断 |

**模型与限制。** 采用 [GBSLink.wind/1 示例](../examples/wind_court.json)。米制，+X 向东，+Y 向北。多边形用不重复首点的简单轮廓。体量 `prisms` 为底标高、顶标高与轮廓，水平薄片 `plates` 和下沉区 `terrain` 为标高与轮廓。墙片 `walls` 为两端横纵坐标和底、顶标高。每个 `variants` 的对照挡片沿 X 或 Y 轴，最多 4 案。分区 `zones` 最多 8 组，共 4,000 点。均匀来流按风从 W/E/S/N 何方吹来定义，1 至 12 m/s。网格档 `screen/refine/detail` 的核心目标水平间距约 1.30/0.87/0.65 m，实际间距随几何锚点调整。加密会显著增加时间、内存与磁盘使用。

**实测边界。** 一组工程测试用了 371 个测点、6 个分区和 512,528 个网格单元。4 m/s 均匀来流、无新增挡片的西风和东风基准分别在 951、655 步收敛。中断后分别通过读回复核，恢复时复用各 1 案。未完成的挡片及加密结果不在本版结论内。另用 2 步上限验证不收敛时仅输出诊断。

验收同时要求求解器明确收敛、末步六个初始残差均不高于 1e-4、末步局部连续性误差及相对流量不平衡均不高于 1e-5。重复落在同一单元的测点会影响权重，比较时可看去重单元平均值。水平屋片与挡片按不透风简化。此类独立试算不证明现场气候、织物透风率、数值网格无关性或规范符合性，不能替代 VENT 原生报告。

## 可选整理报告窗口

默认保留原生窗口。需要整理时先调用 `native_report_release`，`runs` 仅接收 1 至 8 个不同的本机已核验 Word 任务号。检查 `selected` 和 `kept`，再传同一列表、`execute=true` 和预览的 `plan_sha256` 给 `expected_plan_sha256`。仅针对导出时新建的后台 WPS 独占实例。文件摘要、进程时间、窗口、修改状态和文档数须匹配。执行前再次核对，保留已修改、前台、共享或不能确认的窗口。遇到 `partial` 时分别查看 `closed`、`kept` 和 `unconfirmed`。不会调用应用退出、丢弃修改或代答提示。
