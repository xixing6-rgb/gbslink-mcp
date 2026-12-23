# GBSLink 0.18.0

让 MCP 客户端在本机调用斯维尔绿建系列 2025 和随附的 ZWCAD OEM 2021。非官方开源项目，MIT 许可，面向 Windows x64 简体中文版。其他 CAD 宿主、产品年份及操作系统尚未实测。

[首次安装](先读我.txt) · [光伏六表、CAD 与风场](docs/verification-0.18.md) · [找回任务与排障](docs/history.md) · [报告实测表](docs/report-routes.md) · [住宅、海绵与采光](docs/verification-0.17.md) · [通风复跑与中断恢复](docs/verification-0.16.md) · [日照报告与遮挡图](docs/verification-0.15.md) · [室外噪声精算](docs/verification-0.14.md) · [碳排放联合计算](docs/verification-0.13.md) · [光伏与原图](docs/verification-0.10.md) · [报告表格](docs/report-tables.md) · [离线交付](docs/delivery.md) · [更新日志](CHANGELOG.md) · [71 个工具](#71-个工具) · [竞赛图表](#竞赛图表)

## 目前能做到哪一步

| 环节 | 本机验收结果 |
| --- | --- |
| 模块与窗口 | 本机发现 13 个模块、72 条白名单菜单命令。提供 14 个原生参数窗口适配。各模块可写字段和实测深度不同 |
| 原生文稿 | 累计核验 11 个模块的 Word。6 个有本机原生报告任务，5 个用已有报告核验。原生 Excel 已核验 BECH 的 8,760 条逐时记录和 BPV 的六表 XLS |
| 文稿与原图 | 首组 11 份样例 Word 经 WPS 转换共 245 页。首批 8 份提取 136 张正文原图，CEEB 另提取 7 张，SEDU 提取 15 张位图并核对 3 张原始 WMF，SUN 提取两张软件附件 |
| 报告表格 | 从 11 份 Word 提取 264 张表，逐格核对 22,265 个原始单元格。支持逐表 CSV、带合并坐标的明细和离线展开阅读 |
| 通风 | 实测 VENT 原生输入与随附求解器。按季复跑、找回中断任务，核对网格和收敛，绘制风速、运动压力与同网格风速变化图。新增工程模型独立风场试算与续算。原生报告待验 |
| 日照 | 两次从 SUN 图内已有三张原表自动导出 Word。逐栋核对 1,080 户、55 条遮挡关系，标出比例疑点与未填项。时数和遮挡关系可重绘 |
| 声环境 | 两份 SEDU 高架桥样图副本独立精算，分别保存昼夜原生彩图和 Word。按 2,327 个计算点复核沿线、立面、场地与剖面。支持独立导出三张复核图和逐点 CSV |
| 碳排放 | CEEB 公建快速样例已独立复算两次，核对设计与参照。住宅样例已跑通单套数据的全生命周期计算与 Word，另分步验证可再生能源与能耗报告 |
| 海绵城市 | SPON 自动识别工程概况的六个缺项，三份测试副本补填并回读。海口样例导出专篇，复核分区、设施、指标与表间差异 |
| 工程采光 | 用 DALI 随附的 Radiance 单独计算三角网格。可比较屋盖、开孔和材料对室内采光与室外直晒的影响，按测点查看结果和采样敏感性。DALI 原生报告仍待验证 |
| 光伏 | 北京样例一次发起精算、经济分析、Word 输出与六表 XLS 另存。复核 8,760 行、12 个月与两张逐年表的 25 年发电量，保留低收益警告 |
| 数据与图表 | 已按样例重绘日照分档、全年冷热负荷、逐时光伏发电、通风残差、风速与运动压力图。保留单位、来源摘要、统计口径和 CSV |
| CAD | BPV 样图实测 DWG 导出并由中望重读，模型空间 485 个实体。保留原始 DXF，另由中望重读 AC1024 兼容副本。详见[验收记录](docs/verification-0.18.md) |
| 成果交付 | 基础包有 32 份回执、205 个文件。另测公建碳排、声环境、日照、通风、海绵城市、住宅碳排与工程采光等独立包。接收方可用 `06-verify.cmd` 离线核对 |
| 任务查询 | 按模块、工作图和关联任务找回编号。此前实测 49 条候选可分别通过归档预览，4 份信息不全的旧回执列为待复核 |
| 部署与排障 | 01 安装、03 自检、05 诊断。原生任务按宿主和工作图核对身份，授权不足时停止，不反复拉起登录框 |

## 快速开始

1. 下载源码 ZIP 并解压到自己的可写目录。双击 `01-setup.cmd`，按[先读我](先读我.txt)合并生成的本机配置。升级请先保存工作并退出加载了旧 DLL 的测试实例，在新目录安装和更新配置。
2. 运行 `03-check.cmd` 检查 MCP，运行 `05-doctor.cmd` 查看各模块状态。没有厂商软件时可检查连接器。原生操作需要本机安装、对应模块授权和受信任的样图副本。
3. 让客户端先调用 `native_doctor` 和 `native_profile`，核对 `automation` 中的字段、命令与报告格式。每个算例放在单独的 `cases/模块/算例/` 目录。默认先预览，再对明确的副本执行。 可使用 `native_case_copy` 按摘要生成独立副本。见[副本、报告与计算示例](docs/verification-0.17.md)。
4. 登录只在厂商窗口完成。MCP 不收集账号和口令，不代点授权或安全确认。诊断若返回 `license_missing`，表示该模块弹出“找不到该产品授权信息”，请核对其产品版本和授权范围。重复派发、重装插件或输入 NETLOAD 都不能授予产品权限。

## 生成一套可交付的本机成果

报告先预览 `native_report` 的 `route`，核对模块、命令和中文菜单。CEEB 既有公建报告使用 `LJ_TPBG`。住宅联合计算传 `calculate=true` 和 `ceeb_book`，只发 `LJ_TPJS`，在计算窗口内选报告。旧版使用的 `LJ_BSBB` 打开碳排专篇，选择 DWG 模版后会请求图纸插入点。若旧任务已超时，先查原图命令状态，避免重复提交。详见[13 个模块的报告入口和验证范围](docs/report-routes.md)。

找不到任务号时，让客户端先调用 `native_history`。例如，传 `{"module":"BPV","view":"candidate"}` 查光伏交付候选，传 `{"view":"attention"}` 查需要复核的任务。报告中断后用原编号调用 `native_report_status`，加上 `inspect_files=true` 可核对落盘文稿数量。详见[找回任务与核对报告](docs/history.md)。

VENT 出现“已完成”但仍为 0 个网格时，用 `native_wind_runtime` 诊断，核验原任务后用 `native_wind_batch` 逐季复算。中断时先查批次，必要时另行预览 `native_wind_resume`。详见[操作顺序和实测记录](docs/verification-0.16.md)。

日照样图已有遮挡关系表、窗照分析表和建筑统计表时，用 `native_report` 预览。准备新副本并核实工程名称，执行时保持 `calculate=false`。MCP 读取图内原生实体并核对每次选择。用 `native_sun_analysis` 查看分栋户数和比例疑点。详见[选表条件与示例](docs/verification-0.15.md)。

要从头计算 SEDU 室外噪声样例，使用无旧结果且保存了矩形计算范围的工作副本。`native_report` 同时传 `calculate=true` 和 `noise_area_m2`。面积按 CAD 窗口中的万平方米换算，沿用样图参数。复核及出图用 `native_noise_analysis`。详见[样例限制、两次计时和 Word 图形越界处理](docs/verification-0.14.md)。

要从头计算 CEEB 公建快速样例，请使用无旧结果的工作副本，预览 `native_report` 时传 `calculate=true`。确认菜单顺序为 `LJ_TPJS` → `LJ_TPBG` 后执行。原生 Word 到手后用 `native_carbon_analysis` 核对分项和降幅，按需生成三份 CSV、展板及原始数据。详见[两次实测与差异说明](docs/verification-0.13.md)。

需要报告原图时，先调用 `native_report_images`，传已核验的 Word 任务号或 WPS 转换任务号。预览后可选图并绑定源文稿摘要。导出的 `export_id` 可用于下方归档。原图中可能包含标识或示意图，需按正文核对图题、单位与工况。详见[原图与光伏表格核对](docs/verification-0.10.md)。

提取数据制图时，调用 `native_report_tables`。`layout="grid"` 每张表一个 CSV，`layout="cells"` 另保留合并坐标和续格文字。两者均从 Word 正文读取，原生工作簿另有 BECH 逐时表和 [BPV 六表工作簿](docs/verification-0.18.md) 两条路径。若需在首页展开阅读，可在打包预览与执行时同时传 `include_table_text=true`。详见[表格提取、合并规则及实测清单](docs/report-tables.md)。

给 MCP 客户端一组已经完成的任务号。调用 `native_delivery` 预览，核对来源和数量后将预览返回的 `plan_sha256` 填入 `expected_plan_sha256`，带上 `execute=true` 执行。可用上一轮的报告、WPS 转换、CAD 导出及图表，无须再打开中望。使用 `native_delivery_check` 核对本机归档或收到的 ZIP。接收方没有 MCP 时，可把成果 ZIP 拖到 `06-verify.cmd`，只需要 Python。

[查看任务号选择、调用示例与验收范围](docs/delivery.md)。原生文件可能带有本机路径和工程信息。工具只在本机复制与校验，不会上传。分享连接器时请发送仓库源码，勿发送已安装目录或未经检查的工程包。

## 现状评估与路线图

### 当前短板

- 13 个模块的覆盖深度不同。DALI、VENT 的原生 Word 仍缺可复查样本。BECH 逐时表与 BPV 六表 XLS 各有实测，其他模块的电子表格需逐一核验。
- SUN 报告需要工作图已有三张结构匹配的统计表。已实测样例的分析标准、城市及结论缺项，使用前请核实项目和报告原文。当前流程未重新生成三表。
- SEDU 仅实测室外噪声精算的特定样例。平面 20 米、离地 1.5 米、立面 3 米。较大住宅区试算未生成有效结果，隔声报告及其他网格未验证。
- CEEB 公建快速计算和住宅全生命周期各有样例。住宅可再生能源、能耗只完成分段验证。当前沿用原图能耗选项，指定热水、电梯或光伏抵扣、材料清单完整性以及详细计算均需另验。
- BPV 连续流程通过北京样图验证，正收益项目与其他模板仍待实测。整图选取和经济参数仍需按项目核对。SPON 空白补填实测使用接口测试值。海口报告的计算表和汇总表存在数值差异，需复核原始工程。
- 进程、配置、图纸与插件心跳能降低误派风险。宿主忙、未知模态框、版本差异或第三方桌面工具将窗口误标为 Codex 时仍可能需要人工核对。当前未验证 13 个模块全部无人值守。
- 成果扫描能识别 Office、PDF、CAD、图像与数据文件。文件格式、摘要和命令回执只证明对应步骤。模拟工况、收敛性、模型质量与规范符合性仍需专业复核。

### 优先路线

1. 补齐剩余报告的可复算样例，逐一记录原生参数回读、计算状态、数据与报告之间的对应关系。
2. 补测 CEEB 住宅其余两类报告从空闲到导出的连续运行、专篇插图、SPON 项目降雨资料及其他版本 DXF 中望重读，覆盖多地点与补丁版本。
3. 扩充原生表格和图像的单位、时间、场景一致性检查，增加跨机器安装回归。

## 原生参数窗口

目前适配简体中文 2025 OEM 的 14 个窗口。使用 Windows 上对应进程的 CAD 接口和指定控件，不移动鼠标，不使用剪贴板。窗口仍会弹出，可能短暂抢焦点。请只使用可信的工作副本。遇到登录或安全确认，保留原设置，按软件提示操作。不要把账号或口令交给工具。

1. 每个算例单放在 `cases/模块/` 下的子目录。调用 `native_prepare` 传 module、drawing 和 execute=true。若返回 waiting_login，在软件中登录后再次调用。它尝试打开空白实例里的副本，已有工程与目标不一致时停止。按需加载本版 GBSParameters.dll 及已安装的业务组件。上一份报告结束后用 `after_report`，或在已派发的成果扫描结束后用 `after_artifact` 指定任务号。在同一空闲宿主加开另一目录、另一图名的副本，并保留旧标签。两个参数互斥。升级请重新运行 01-setup.cmd。
2. 调用 `native_parameters`，drawing 为模块目录内的相对路径。先用 mode=read 和 values={} 取得 before。mode=test 写值、读回、取消、重开核对。mode=preview 只校验参数和路径。没有授权全局改动时，优先 test。
3. 正式写入时，expected 必须含每个改动字段的现值。字符串格式应与回读一致。apply 确认后重开核对。roundtrip 先记录原值，确认并复核新值后再恢复和核对。恢复仅覆盖所改字段，发现并发修改会保留现场。配置可能跨图共享，回读一致不保证二进制文件逐字节不变，也不保证进程中断后自动恢复。
4. 这些操作独立于 `native_run` 的计划参数。不要同时向同一个 CAD 下发两条命令。记录在 `studies/<run>/parameters.json`，含本地路径和业务字段，请勿公开。失败先读记录和软件提示，特别是确认后未收到回执时，切勿直接重发。

| 模块与 dialog | 可写字段 | 限制 |
| --- | --- | --- |
| SUN 日照标准 | start、end、step_minutes、required_minutes、warning_minutes | 时刻使用 HH:MM。标准名和节气只读。roundtrip 可额外传 region_mm，按全部遮挡物在毫米工作图中计算并追加标注，不自动保存 DWG |
| DALI 采光设置 | grid_mm、offset_mm、ceiling、floor、wall、balcony、outside | 后五项为 0 至 1 反射比。城市、标准、光气候区和精度只读。未接管采光计算和报告窗口 |
| VENT 工程设置 | project、number | 城市只读，实机验证到试填取消 |
| VENT 参数设置 | arc_m、max_m、min_m、surface_m、far_m、near_m、offset_m、height_m、roughness_exponent、iterations | 室外风场默认总图框分支。改网格或步数自动切换自定义。正式提交用 submit，可能触发多季求解。风向和风速沿用软件工况，从新算例读回。不能自动选取已有风场边界 |
| BECS、BESI、PHES、CEEB、ITES | project、number、owner、designer | dialog 使用模块代码加 /工程设置，如 BECS/工程设置。各窗口只接受已识别控件 |
| BECH/工程设置 | project、number、owner、designer、wall_absorptance、roof_absorptance | 计算使用软件工程及气象设置，工程字段回读不能替代工况核对 |
| TERA/工程设置、SEDU/工程设置 | project | 仅项目名 |
| BPV/工程设置、SPON/工程设置 | project、number、owner、designer | 已实测写入、重开与恢复。地点、光伏选区、降雨资料另行核查 |

日照试算示例仅适用于已核对的坐标、标准和现值。region_mm 按 xmin、ymin、xmax、ymax 填写，试算每边限 150 米。

```json
{"dialog":"日照标准","drawing":"Trial/site.dwg","mode":"roundtrip","values":{"start":"09:00","end":"15:00","step_minutes":"5"},"expected":{"start":"08:00","end":"16:00","step_minutes":"1"},"region_mm":[-59000,-56000,-46000,-44000]}
```

### 通风队列核验与复跑

`submit` 将在原生窗口确认并启动计算。先核实使用本机求解和本地可信样图。建议先试填，提交参数示例如下。

```json
{"dialog":"参数设置","drawing":"Trial/outdoor.dwg","mode":"submit","values":{"max_m":"14","min_m":"3.5","iterations":"100","roughness_exponent":"0.22"},"expected":{"max_m":"16","min_m":"4","iterations":"200","roughness_exponent":"0.28"}}
```

- inputs_verified 表示新建的本地算例参数已核对。对比返回的 cases 与预期季节。用 `native_wind_status(run)` 查队列、网格和非零迭代步的 U、p 文件。队列提示完成且网格数为零，应视为没有可用结果。关闭队列弹窗不会补算。
- 同一提交的工况全部符合条件时，先调用 `native_wind_batch` 预览。传原参数任务 `run`，按需传绝对标高 `section_z_m`。核对工况和 `plan_sha256` 后，加 `execute=true` 与 `expected_plan_sha256`。拿返回的批次编号调用 `native_wind_batch_status`，使用导出编号 `export_id` 打包。
- 批次中断后保留原目录。只有原进程已退出并核对原输入、旧日志和中断现场后，才能用 `native_wind_resume` 在新目录重算。已完成的工况重新核对数据，不再次求解。 若全部风场齐全、仅在 `phase=export` 阶段导出失败，同一恢复工具可重新核对、导出。预览应全部为 `check_existing`。
- 仅当本机队列已结束、明确为零网格且没有网格文件时，使用 `native_wind_recover(run, case)` 预览，设置 execute=true 后执行。case 取上一步返回的单个算例编号。客户端保持连接，每隔 10 秒用原编号查询。重复查询不重复计算。若进程中断会返回 interrupted，保留算例以供检查。
- 复跑仅覆盖本版实测的单进程稳态风场。工具校验输入摘要，将原生输入复制到独立目录，临时集中使用本机安装的求解器及其运行库，依次执行特征提取、划分网格、网格改善、求解。不会执行算例附带的批处理，不修改软件安装目录。不要分发厂商二进制或工作目录。
- fields_read 只说明正迭代步速度场和压力场已读回且数量一致、数值有限。另核对残差、收敛、风向、指北针、网格敏感性与实际工况。复跑不回填厂商队列，不生成斯维尔原生报告。
- 本地复跑完成后，给 `native_wind_status` 加 `include_recovery=true` 可复核各季节的日志与场文件。加 `export_csv=true` 和 `export_board=true` 可导出残差 CSV 与对比图。有网格记录时同时导出警告、末次坏面数和场文件核对图。仅当同一任务的每个工况都可核对才出整组图，缺失的步数不插值，图中会标出求解器是否声明收敛。单独复核一个工况时显式给出 `case`。详见[通风复跑诊断](docs/verification-0.8.md#通风复跑诊断)。
- 若复跑达到原迭代上限仍未声明收敛，可为每个符合条件的工况另行预览并执行 `native_wind_recover`，传入更高的 `iteration_cap`。新上限须与写出间隔对齐，最多 2,000 步。它在新目录复用原网格，从零开始，只调整 `endTime`。不要修改原算例或队列。
- 使用同一 `iteration_cap` 查询 `native_wind_status`。可用 `section_z_m=1.5` 指定求解坐标系中的水平切面，按截交面积统计风速和运动压力。实测三季样例在 100 步时均无收敛声明，将各自上限改为 400 步后分别于 164、164、211 步收到声明。数值仅代表测试图，不能推定符合评价标准。同网格对照同时保留原风速与变化量，详见[逐单元对照](docs/verification-0.16.md)。

## 原生工作流

1. 用 `suite_modules` 确认安装，`native_profile` 查参数名、该版本可选命令、结果类型。每个算例使用独立文件夹，避免不同任务的导出混淆。drawing 可直接填 `module_info` 列出的示例名，执行时自动复制。自有图纸用 cases/模块/ 下的副本及配套文件。
2. 先预览 `native_run`，核对后传 execute=true。launch=true 才允许尝试启动厂商程序。客户端保持连接并轮询 `workflow_status(run)`。登录请在软件内完成。后台最多等 5 分钟，尝试匹配 OEM 路径、模块进程、COM 窗口和副本，仅在空白未编辑窗口尝试打开副本。若已绑定正确副本，直接用现有会话。连接器不会关闭已有工程、自动接受安全提示或改启动脚本。
3. 自动 PING 成功后按清单逐条派发。只在收到上一条结束事件且同一会话恢复就绪后继续。只给空列表会做连接测试。请只串联已确认同步完成的命令，异步求解需先看到新结果再请求后续命令。parameters 是计划记录，不能证明已写入软件。缺少的实测设置须标为未核实。
4. 原生参数窗口使用 `native_parameters`。先 `mode=read`，再用 `mode=test` 做回读和取消。正式 `apply` 或 `roundtrip` 必须把每个待改字段的现值放进 `expected`。roundtrip 会在复核后恢复原值。
5. 原生报告用 `native_report` 预览和执行，客户端保持连接并轮询 `native_report_status`。PHES 需 `calculate=true`，ITES 可选联合计算，BECH 支持 Word 和逐时 Excel。BPV 使用 Word 路线，精算后另看状态中的 pv_excel。详见[光伏工作簿](docs/verification-0.18.md)。按本次产生的文稿、标题或逐时数据验收。用 `native_pdf_export` 将核验的 Word 转为 PDF。`native_artifact_scan` 的 `kinds` 可选 office、pdf、cad、image、data 或 all。扫描及 PDF 导出的延迟文件由 `native_artifact_collect` 复查。见[调用示例](docs/verification-0.8.md)。
6. 每次查看 `workflow_status` 的 state、latest、history、remaining 和 note。命令迟滞时核对后台求解或选区。任务延迟和命令结束都不能证明求解成功。`workflow_stop` 停止后续派发，保留在途计算。中断、取消、超时和未知命令均不自动重试。CAD 工作流按安装目录单任务运行，期间请勿另用 cad_action 派发。
7. 末条命令后等待同目录新文件，稳定后存入 studies/编号/reports。files_captured 表示已取到候选文件。若导出较迟，用 `native_collect` 重新扫描。CSV 用 `report_table` 先查列名，再指定列和单位，必要时传依据、比较符与同单位限值，只统计命中条数。PDF、Word、Excel 只归档，不推定其内容。图片用 `native_artifacts` 和 `native_board` 排版。计算日志和导出文件须保留，哈希只核对文件一致性。

例如对已有 SUN 标注的副本，先预览下面的请求。GBSSUNCSV 是本插件的只读导出命令，会另存标注表，并由工作流绘制 PNG、SVG 和频数表。它不触发重算。

```json
{"module":"SUN","drawing":"demo/site.dwg","commands":["GBSSUNCSV"],"scenario":"回读现有日照图层","parameters":{},"launch":true,"execute":false}
```

需要重新分析时，先核对项目设置，再用 LJ_RZ_QYFX 请求区域分析。如果软件在等参数或选区，先完成该步，客户端继续轮询原任务。确认计算完成再导出。已导出的同目录标注表可用 `sun_labels` 读回；有相应 CAD 回执、文件摘要和工况时用 `sun_native_board`。保留“+”标记，标注中心不一定是计算点，图层 Z 不等于分析高度。旧插件需在下次启动时加载新版。

### 需要人工配合时

- 登录时只在软件中操作。窗口等待参数或选区时，仅填写该步并确认一次。回复“任务号，已完成第几步，窗口现在显示什么”。客户端继续查原任务，避免重复点击计算。
- 若必须手动导出，优先保存到副本文件夹。回复“任务号，导出文件名，实际工况，图例单位”。客户端用 native_collect 查找。命令卡住时不要擅自结束正在运行的求解器。
- 无法连接且需要人工走完整个模块时，助手才调用 `handoff_create`，取得中文操作单及独立 return 目录。按单回报实际参数、指标单位、报告位置、显示值和重开复查值。用 `handoff_status` 核查新文件，再用 `handoff_return` 保留复核记录。不会将人工回报标为软件认证。

### 无界面计算与出图

先安装 02-solvers.cmd。调用 `study_run`，先预览再设 execute=true。一次运行会完成参数检查、顺序求解、文件与数值校验、同尺度制图和 ZIP 打包。客户端用 `workflow_status` 取 outputs 和 warnings。原始文件仍完整时，用 `workflow_render` 校验并重新出图，无需重算。原始求解记录在 jobs/，图表和归档在 studies/。所有这些都是独立试算。

| kind | values | 模型与范围 |
| --- | --- | --- |
| VENT | [4,6] | models/court.stl 或小尺度封闭 STL。西风，1.5 m 截面，速度和运动压力。截面取单元交点凸包近似，按截面面积加权 |
| DALI | [0,1.5] | 内置 24 m 小院挑檐深度，比较院内直晒及室内均匀天空照度比，未读取外部图纸 |
| SUNGRID | [] | model 给 models 下 JSON 文件名，base 和 canopy 是三角面数组，points 为同高三维测点数组，坐标米，+Y 北。比较有无顶棚，规则网格另生成 HTML |

`model_audit` 可检查 STL 范围、封闭性、包围盒交叠。union_solids=true 将实心风障取并集另存，原件不变。export_dxf=true 导出输入 STL 的米制参考面，若需并集请用 merged.model 再导出。参考面不包含窗、房间、材料或斯维尔语义。`drawing_rules` 可查 36 条展板规则，规则数量不等于可自动绘图数量。

## 验收范围

| 功能 | 当前范围 |
| --- | --- |
| 安装检测 | 扫描 13 个模块，按本机实际菜单生成插件白名单，本机完整菜单识别 72 条业务命令 |
| 图纸 | 可在本地复制软件自带的样例。插件只接受对应模块案例目录里的 DWG |
| 真实通信 | SUN 区域日照在测试副本完成命令、DWG 结果回读和分档绘图。SUN、DALI 已核对写入和恢复，VENT 已核对室外风场参数文件和独立复跑场文件 |
| 独立算例 | VENT 所附 OpenFOAM 和 DALI 所附 Radiance 的几何对照测试，均不读取 DWG |
| 未验收 | 13 个模块从原生参数填写到报告回读的无人值守流程。登录由使用者在软件中完成 |

## 自动连接不可用时手动绑定示例

1. 让客户端调用 `module_info` 查询 `VENT`，再调用 `sample_copies` 准备 VENT 示例。如果未安装通风模块，可换用已安装模块和相应绑定命令。
2. 从 Windows 开始菜单打开相应的斯维尔模块，按软件要求自行登录。可运行 `cad_host_identity` 查看本机安装时创建的快捷方式。若从 AI 客户端直接启动的 CAD 被 Windows 标为 Codex 包，优先使用已有独立窗口或在资源管理器中打开安装时创建的模块快捷方式。
3. 打开上一步返回的测试 DWG。确认 `install-status.json` 中 `compiled` 为 true。在支持 NETLOAD 且当地策略允许加载的情况下，用 `NETLOAD` 选择本目录下的 `native/GBSLink.dll`，输入 `GBSVENT`。其他模块使用 `module_info` 返回的 bind 值。加载受限时保持原安全设置。
4. 让客户端查 `cad_sessions`，核对图纸路径和状态 ready。调用 `cad_action` 时使用本次返回的 session_id，command 设为 PING，execute 设为 true。再用 `job_status` 查询返回的任务编号。看到 pong 才说明该会话连通。
5. 发业务命令前，先以默认的 execute=false 预览并核对图纸和命令。确认后才传 true。命令可能弹出窗口、要求选择对象或修改副本。不要把正式原图放入 cases。切换图纸会暂停连接，输入 `GBSSTOP` 可断开，连接最长约 60 分钟。

## 登录、NETLOAD 与窗口识别

- **软件登录和 NETLOAD 是两件事。** 账号登录用于斯维尔云授权或模块授权。`NETLOAD` 只负责把本项目的 `native/GBSLink.dll` 加载到 ZWCAD，不能代替登录。
- 推荐顺序是先从 Windows 开始菜单启动对应的斯维尔模块，按软件提示完成授权登录，再打开 `cases/<模块>/sample` 下的测试 DWG。
- 在 ZWCAD 命令行输入 `NETLOAD`，选择本项目下的 `native/GBSLink.dll`。加载成功后输入对应绑定命令，例如 `GBSSUN`、`GBSDALI` 或 `GBSVENT`。首次加载只需要在当前 ZWCAD 会话完成一次，换模块或重启后可能需要重新加载。
- 加载完成后调用 `cad_sessions`。只有出现对应模块、正确 DWG 路径和 `ready` 状态，才能使用 `cad_action`。
- 有些电脑操作层会把真实的 ZWCAD 窗口错误标成 `OpenAI.Codex...`。这属于自动化层的窗口身份映射问题，不是斯维尔账号问题，也不是 NETLOAD 错误。此时不要把窗口标题当成 ZWCAD 是否启动的依据，优先检查任务管理器中的 `zwcad.exe`、`cad_sessions` 和 ZWCAD 命令行。
- 如果电脑操作层拒绝操作该窗口，先使用已有的独立 ZWCAD 窗口完成一次 `NETLOAD` 与绑定。常规命令经插件通信。参数工具另用 CAD COM、进程和控件校验，不依赖鼠标点击。
- 如果 `NETLOAD` 弹出文件选择框并一直等待，先按 `Esc` 取消当前命令，确认没有另一个模态窗口遮挡，再重新执行。不要关闭或放宽系统安全设置来绕过加载限制。

## 71 个工具

| 工具 | 用法 |
| --- | --- |
| native_delivery | 按回执预览或创建离线 HTML、清单与 ZIP，保留各类成果的验证范围 |
| native_delivery_check | 复核本机归档或 incoming 目录内的成果 ZIP，支持比对另存的摘要 |
| native_history | 找回历史任务号、关联来源、交付候选和需复查记录。不运行 CAD 或 Office |
| native_doctor | 只读检查模块、OEM 进程、授权阻塞、图纸与绑定状态 |
| native_case_copy | 从同模块目录按摘要复制 DWG，可点名附带输入文件，用新目录隔开旧结果 |
| native_prepare | 在空白会话打开副本，或用上次报告、命令扫描回执加开另一张图 |
| native_parameters | 读取、试填、提交或恢复适配的原生参数 |
| native_wind_runtime | 预检四个程序及运行库，按需在安装位置和临时目录分别验证启动 |
| native_wind_batch | 从原参数任务预览或执行整组复跑，按季校核并出图 |
| native_wind_batch_status | 查询批次和实际进度，重新检查已导出的来源与文件 |
| native_wind_resume | 保留旧批次，在新目录重算未写出场的中断工况，或复用已完成工况重试出图 |
| native_wind_status | 按组或单个工况复核 VENT 输入、网格、U/p 与日志，可输出网格检查、同网格风速差、残差、水平截面 CSV、风速与运动压力对比图 |
| native_wind_recover | 队列零网格时在隔离副本复跑单个工况，支持提高迭代上限的独立对照 |
| native_report | 运行固定的原生报告命令，默认预览。核验本次新建的 Word 或 Excel 文稿 |
| native_sun_analysis | 复核 SUN 的既有时数、分栋户数、遮挡关系和原生 Word。可导出三份统计 CSV、图内文字、两张复核图 |
| native_sponge_analysis | 逐项核对 SPON 专篇分区、设施与计算表，保留不同表格的数值差异，导出 CSV 与两张图 |
| native_noise_analysis | 复核 SEDU 原始点、原图和 Word 分栋统计。可导出昼夜复核图、逐点 CSV、原生 XML、BMP 和 WMF |
| native_carbon_analysis | 对照 CEEB 公建、住宅联合计算报告及对应 ESR、NR，可导出 CSV、SVG、PNG 和原始数据 |
| native_carbon_resume | 仅在近期碳排计算探测中断且原副本仍显示经核对的结果页时，预览或请求关闭该结果页。不会重发计算 |
| native_report_images | 从已核验 Word 正文按首次引用顺序提取 PNG、JPEG、BMP 原始文件，支持预览、尺寸和序号筛选 |
| native_report_tables | 从已核验 Word 按正文表号提取单元格明细或逐表 CSV，支持选表、有限行预览和源文件摘要核对 |
| native_annual_load | 复核 BECH 全年逐时表，输出月表、逐时数据和冷热负荷图 |
| native_pv_excel | 绑定光伏精算的原生六表 XLS，核对收益和发电量，另存原件、图表及可选数据 |
| native_pv_resume | 已核实尚未请求经济导出时补取一次，保留原回执 |
| native_dxf_compat | 根据原 GBSDXF 任务另存 AC1024 副本并在中望重读 |
| native_dxf_status | 按兼容导出编号复核文件和中望回执 |
| native_report_release | 按核验过的报告号预览并整理后台独占且未修改的 WPS 文稿 |
| native_pv_yield | 交叉核对 BPV 逐时数据、首年衰减、Word 月表和逐年表，按需输出图表和 CSV |
| native_report_status | 查询原生报告步骤、轮询时间和文件摘要，可选统计同格式文稿，不重发命令 |
| native_artifact_scan | 扫描或执行模块白名单命令，核验 CAD、PDF、图片和数据文件 |
| native_artifact_collect | 按任务号复查迟到的成果或 PDF，保留原回执，不重发 |
| native_artifact_status | 查询成果扫描状态和文件摘要，不重发命令 |
| native_pdf_export | 用 WPS 将已核验的 Word 副本导出为 PDF。检查页数、尺寸和已知 SEDU 超宽图修正后的页内矢量 |
| suite_modules | 查看安装、样例、已识别菜单数及求解器检测结果 |
| module_info | 输入模块代码，取得本机命令、样例和绑定指令 |
| sample_copies | 复制该模块示例到 cases，跳过已有文件 |
| cad_host_identity | 读取 Windows 应用身份和快捷方式。独立进程仍需核实窗口、授权和插件绑定 |
| cad_sessions | 查询已绑定会话和状态 |
| cad_action | 单条白名单命令或 PING，默认只预览 |
| job_status | 查询命令回执、变化文件线索或独立算例结果 |
| vent_test | 默认 4 m/s 西风。仅限小院尺度的封闭 STL，模型文件放入 models |
| radiance_test | 24 m 小院，默认挑檐 1.5 m、北纬 36°，无玻璃开口，真太阳时 9 至 15 时 |
| drawing_rules | 按 module、rule_id 或 keyword 查 36 条取数、绘制、校核规则 |
| native_artifacts | 按 job_id 筛选已结束命令同目录的变更文件，记录 SHA-256 |
| native_board | 按规则将 1–6 张 CAD 候选 PNG/JPEG 原图排入离线 HTML |
| sun_native_board | 读取 SUN 区域分析的标注 CSV，绘制云图、原始分档和统计 |
| project_sungrid | 自定义建筑与附加遮挡三角面，默认仅预览 |
| project_wind | 预检米制工程风场模型、挡片和测点，确认摘要后正式提交 |
| project_wind_status | 查询迭代、已完成方案数及剩余数，区分中断和未收敛 |
| project_wind_resume | 复核原始场和输入，在新目录续算未完成方案 |
| project_wind_board | 按案导出诊断或平面、剖面、测点与精度对照 |
| project_daylight | 从 models 读取工程三角网格，用随附 Radiance 独立计算室内采光与可选室外直晒，默认预览 |
| project_daylight_status | 查询进度，完成后复读模型和逐点结果 |
| project_daylight_resume | 核对输入、求解器与已完成方案，再以新任务续算未完成部分 |
| project_daylight_board | 导出逐点 CSV 和室内外图表，支持两个精度档对照 |
| sungrid_board | 冬夏 4 张时数云图、10 张阴影图、分区曲线与统计表 |
| vent_site | 封闭 STL 场地测试，均匀来流 W 或 E |
| vent_board | 1.5 m 风速平面、东西剖面、投影箭头和面积加权分档 |
| native_profile | 查看原生参数、菜单和预期输出 |
| native_run | 预览或发起 CAD 工作流，空命令列表只做连接测试 |
| native_collect | 再次查找延迟写出的报告 |
| workflow_status | 查看进度、回执、未派发命令、输出和警告 |
| workflow_stop | 停止后续派发，保留在途计算 |
| workflow_render | 校验完整的独立算例并另存一套图表 |
| study_run | 执行 VENT 小院双风速、DALI 双挑檐或 SUNGRID 顶棚对照 |
| model_audit | 检查 STL，按需另存实体并集或导出 DXF 参考面 |
| report_table | 预览候选 CSV 表头、绘制数值列，按指定依据统计阈值命中数 |
| sun_labels | 读取 SUN 标注表，按完整重复网格分组，绘制平面图并统计标记频数与逐点差异 |
| handoff_create | 自动操作受阻时生成中文操作单 |
| handoff_status | 核对回传文件、待填参数及归档完整性 |
| handoff_return | 记录实际参数、重开核对值及差异 |

模块代码为 SUN、DALI、VENT、BPV、BECS、BESI、BECH、CEEB、ITES、TERA、PHES、SEDU、SPON。

## 竞赛图表

从 [绘图规则清单](drawing_rules.csv) 可以追溯到案例及来源页。36 条为学习整理，涵盖 12 个专题。图表规则数量与独立求解器数量不同。专题关联仅方便检索。气候原始数据、材料、构造、污染物检测等需要额外输入。原清单未单列 SPON 专题。新增的[海绵指标图、住宅复核与工程采光](docs/verification-0.17.md)按计算结果另行验证。详见 [更新日志](CHANGELOG.md)。

### SUN 原生区域分析

同一张图多次分析可能在“日-结果”层留下多组文字。先用 `sun_labels` 核对。完整重复网格按源表次序并排对照，不合并或自动选取。手动选择单组时需传 `group` 和整份 CSV 的 `sha256`。发生局部重叠、乱序或跨标高时只保留原始表。详见[分组规则与测试结果](docs/delivery.md#日照标注的重复网格)。

1. 在 cases/SUN 内为每个工况准备单独的毫米制 DWG 副本。先核对地点、节气、时制、时段、间隔、网格、标高与标准。检查真实遮挡实体，普通 3DFACE 可能被全部过滤。用“创建模型”和“建筑高度”后逐项复核顶标高与底标高。
2. 绑定 GBSSUN，先预览再提交 LJ_RZ_QYFX。完成实际的遮挡选择与区域框选。等 job_status 返回 command_ended，检查工作图“日-结果”图层并保存副本。命令结束仅证明事件发生。
3. 用新版插件的 GBSSUNCSV 命令在当前图旁导出原始 TEXT 标记、句柄、颜色、文字外包框中心坐标。单层最多 25 万条。坐标按毫米处理，文字 Z 不一定等于软件计算标高。每次生成独立文件，旧结果层会一起导出，请用干净副本。
4. 运行 native_artifacts，人工确认对应文件，再用 sun_native_board 传入 job_id、候选 CSV 的 sha256、title、conditions 和 grid_mm。当前模板只支持轴对齐的等距方格、整点及带 + 的原始标记。以原标签计数，不换算为精确平均小时数。条件字段由使用者填写。生成的是 MCP 重绘图，保留原 DWG 作为复核依据。

通用出图可用 native_board，例如传入标题、rule_id=13 及 panels 列表，每项包含 job、sha256、label 和 conditions。只接收对应目录新增或变化的图片，每张上限 8 MB。图例、量纲、比较范围、时间和裁剪须人工核对。文件时间和摘要不能证明来源，禁止把候选文件直接当作已经验收的报告。请在各任务间隔离目录。

### 独立求解器与图表

先安装 02-solvers.cmd 的依赖。客户端应保持连接直到 job_status 返回 done。输出保存在 jobs，HTML 可离线浏览或打印。文件名是 models 下的英文字母、数字、下划线或短横线加扩展名。

- project_sungrid 使用最多 12 MB 的 JSON。points 为同标高等距方格采样点，base 为基础建筑三角面，canopy 为新增遮挡三角面。三者分别为 1 至 30000 项。每点为 [x,y,z]，每面为三个点。单位米，+Y 假设为北，坐标范围 ±2000。调用时传 model 和 latitude，核对预览后传 execute=true。纬度 0–60°，真太阳时 09–15 时，冬夏至赤纬 ±23.44°，10 分钟取中点。仅判定遮挡可见性。辐射、天气、照度和全年发电量均需单独计算。
- sungrid_board 接收 job_id、title、notes 和可选圆形 zone，例如 {"name":"中庭","x":0,"y":0,"r":8}。每轴最多 601 格。灰色代表排除或未采样，不能视为零值。用相同坐标、图幅和色标比较两案。
- vent_site 使用米制封闭 STL，平面各 ±60 m，Z 在 −4 至 8 m，最高点至少 1 m。传 model、wind_from 和 speed_m_s。计算域 276 × 216 × 48 m，模型按来流方向旋转，出图时转回。1.5 m 局部加密目标适用于粗略体量比选，细柱、薄板和狭缝须另建更细网格。使用本机模板与自定义边界条件，保留网格警告。
- vent_board 接收 job_id、title、section_y 和可选 notes。读已收敛任务的 ASCII polyMesh 与 U，按单元边与切面交点排序构成切片，在图幅内裁剪。速度按单元常量显示，切片面积加权。对非凸或高度畸变网格应另行校核。切片 CSV 的坐标为裁剪前交点均值。图中风向、坐标、入口条件与监测数据需分开说明。

## 判断结果

- queued 表示等待取件，dispatched 表示进入派发，started 表示收到命令开始事件。command_ended 只说明命令结束。changed_files 仅供查找候选文件。
- expired、unconfirmed、stale 或 offline 均不能证明任务成功。先核对原窗口和文件，避免重复执行。超时不会自动关闭软件。
- 风场算例范围为 0.5–12 m/s，模型单位为米，平面坐标各在 ±15 m 内，高程在 −4 至 6 m 内，最高点至少 1 m。对照模板版本不符时会停止。旧版求解器遇到路径兼容问题时可尝试短英文目录重新安装。请核查网格警告和收敛性。
- 光学算例允许 0–5 m 挑檐和 0–60° 北纬。两个算例均只用于验证调用过程，不代表比赛工程或规范合规结论。

- unknown_command 表示已看到该命令对应的新“未知命令”提示。检查业务组件是否加载。SUN 案例中日照菜单可见时仍可能缺少 Office、SunBase、VisTool 或 Sunlight。请使用对应模块的正规启动入口并检查安装完整性，勿替换厂商文件或降低安全设置。
- worker_unconfirmed 表示独立任务排队超过 60 秒仍未收到启动记录。保持客户端连接，查看任务目录中的 runner.log 和 solver.log。

## 安装维护

安装器用本机 Windows 的 .NET Framework 4.x 64 位编译器和所装 OEM 的 ZwManaged.dll、ZwDatabaseMgd.dll 生成本地插件。包中没有厂商程序及这些库。未安装斯维尔时可自检 MCP，不能调用未安装的模块。若无法编译，请核查 OEM 版本和编译器，避免继续使用旧 DLL。

安装根目录优先级依次为环境变量 `GBSLINK_SUITE`、`local.json`、常见本地安装路径。只使用可信的本机安装。移动目录或安装新模块后应在空文件夹重新解压并运行安装器，更新客户端配置。请勿向他人共享可写的 cases、jobs、exchange 和 .venv 目录。进程通过标准输入输出通信，没有开启网络监听端口。

卸载时先断开插件并移除客户端中的 gbs_link 条目。确认任务已结束、需要保留的案例和结果已备份，再移除自己解压的目录。不会替用户修改系统设置或删除项目。
