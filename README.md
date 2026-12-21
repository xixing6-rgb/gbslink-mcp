# GBSLink 工作流预览版

面向 Windows x64 的非官方本地 MCP 原型，目标环境为斯维尔绿建系列 2025 随附的 ZWCAD OEM 2021。首次安装见《先读我.txt》。其他中望版本、AutoCAD 版、其他年份的斯维尔及其他操作系统均未验证。

## 先让 MCP 执行

登录由使用者在斯维尔窗口完成。请勿把账号、口令、令牌写进 MCP 参数、配置或聊天。日常使用优先调用下面的工作流。安装完成后，准备图纸、连接、派发、状态查询、收集和出图都可由客户端调用。当前版本未实现通用原生模态框输入，不能保证所有模块登录后无人值守。

### 原生工作流

1. 用 `suite_modules` 确认安装，`native_profile` 查参数名、该版本可选命令、结果类型。每个算例使用独立文件夹，避免不同任务的导出混淆。drawing 可直接填 `module_info` 列出的示例名，执行时自动复制。自有图纸用 cases/模块/ 下的副本及配套文件。
2. 先预览 `native_run`，核对后传 execute=true。launch=true 才允许尝试启动厂商程序。客户端保持连接并轮询 `workflow_status(run)`。登录请在软件内完成。后台最多等 5 分钟，尝试匹配 OEM 路径、模块进程、COM 窗口和副本，仅在空白未编辑窗口尝试打开副本。若已绑定正确副本，直接用现有会话。连接器不会关闭已有工程、自动接受安全提示或改启动脚本。
3. 自动 PING 成功后按清单逐条派发。只在收到上一条结束事件且同一会话恢复就绪后继续。只给空列表会做连接测试。请只串联已确认同步完成的命令，异步求解需先看到新结果再请求后续命令。parameters 是计划记录，不能证明已写入软件。缺少的实测设置须标为未核实。
4. 每次查看 `workflow_status` 的 state、latest、history、remaining 和 note。命令迟滞时核对后台求解或选区。任务延迟和命令结束都不能证明求解成功。`workflow_stop` 停止后续派发，保留在途计算。中断、取消、超时和未知命令均不自动重试。CAD 工作流按安装目录单任务运行，期间请勿另用 cad_action 派发。
5. 末条命令后等待同目录新文件，稳定后存入 studies/编号/reports。files_captured 表示已取到候选文件。若导出较迟，用 `native_collect` 重新扫描。CSV 用 `report_table` 先查列名，再指定列和单位，必要时传依据、比较符与同单位限值，只统计命中条数。PDF、Word、Excel 只归档，不推定其内容。图片用 `native_artifacts` 和 `native_board` 排版。计算日志和导出文件须保留，哈希只核对文件一致性。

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
| 安装检测 | 扫描 13 个模块，按本机实际菜单生成插件白名单，最多 69 条业务命令 |
| 图纸 | 可在本地复制软件自带的样例。插件只接受对应模块案例目录里的 DWG |
| 真实通信 | 开发机上一版插件在 VENT 测试副本收到 PING 并返还 pong。室外风场派发后未收到确认 |
| 独立算例 | VENT 所附 OpenFOAM 和 DALI 所附 Radiance 的小型算法测试，以及工程 JSON 直晒分析，均不读取 DWG |
| 未验收 | 所有 13 个模块的自动登录、原生参数填写、求解、出图、导出报告和重开核对 |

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
- 如果电脑操作层拒绝操作该窗口，先使用已有的独立 ZWCAD 窗口完成一次 `NETLOAD` 与绑定。后续 MCP 只通过插件会话通信，不依赖鼠标点击窗口。
- 如果 `NETLOAD` 弹出文件选择框并一直等待，先按 `Esc` 取消当前命令，确认没有另一个模态窗口遮挡，再重新执行。不要关闭或放宽系统安全设置来绕过加载限制。

## 基础工具

| 工具 | 用法 |
| --- | --- |
| suite_modules | 查看安装、样例、已识别菜单数及求解器检测结果 |
| module_info | 输入模块代码，取得本机命令、样例和绑定指令 |
| sample_copies | 复制该模块示例到 cases，跳过已有文件 |
| cad_host_identity | 读取 Windows 应用身份和快捷方式。独立进程仍需核实窗口、授权和插件绑定 |
| cad_sessions | 查询已绑定会话和状态 |
| cad_action | 单条白名单命令或 PING，默认只预览 |
| job_status | 查询命令回执、变化文件线索或独立算例结果 |
| vent_test | 默认 4 m/s 西风。仅限小院尺度的封闭 STL，模型文件放入 models |
| radiance_test | 24 m 小院，默认挑檐 1.5 m、北纬 36°，无玻璃开口，真太阳时 9 至 15 时 |

模块代码为 SUN、DALI、VENT、BPV、BECS、BESI、BECH、CEEB、ITES、TERA、PHES、SEDU、SPON。

## 判断结果

- queued 表示等待取件，dispatched 表示进入派发，started 表示收到命令开始事件。command_ended 只说明命令结束。changed_files 仅供查找候选文件。
- expired、unconfirmed、stale 或 offline 均不能证明任务成功。先核对原窗口和文件，避免重复执行。超时不会自动关闭软件。
- 风场算例范围为 0.5–12 m/s，模型单位为米，平面坐标各在 ±15 m 内，高程在 −4 至 6 m 内，最高点至少 1 m。对照模板版本不符时会停止。旧版求解器遇到路径兼容问题时可尝试短英文目录重新安装。请核查网格警告和收敛性。
- 光学算例允许 0–5 m 挑檐和 0–60° 北纬。两个算例均只用于验证调用过程，不代表比赛工程或规范合规结论。

## 安装维护

安装器用本机 Windows 的 .NET Framework 4.x 64 位编译器和所装 OEM 的 ZwManaged.dll、ZwDatabaseMgd.dll 生成本地插件。包中没有厂商程序及这些库。未安装斯维尔时可自检 MCP，不能调用未安装的模块。若无法编译，请核查 OEM 版本和编译器，避免继续使用旧 DLL。

安装根目录优先级依次为环境变量 `GBSLINK_SUITE`、`local.json`、常见本地安装路径。只使用可信的本机安装。移动目录或安装新模块后应在空文件夹重新解压并运行安装器，更新客户端配置。请勿向他人共享可写的 cases、jobs、exchange 和 .venv 目录。进程通过标准输入输出通信，没有开启网络监听端口。

卸载时先断开插件并移除客户端中的 gbs_link 条目。确认任务已结束、需要保留的案例和结果已备份，再移除自己解压的目录。不会替用户修改系统设置或删除项目。
