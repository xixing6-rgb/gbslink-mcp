# 找回原生任务与核对报告

GBSLink 0.18.0 · Windows x64 · 2026-12-23

客户端断开或换了对话时，先找原任务。查询过程不会启动 CAD、打开 Office、保存图纸或重新计算。任务存在当前安装目录中。换了安装目录时，请在原安装的客户端连接中查看和归档历史。只复制一份 JSON 到新目录会丢失绑定关系。

## 1　找回编号

调用 `native_history`。下例寻找指定碳排放工作图的报告，`drawing` 相对于 `cases/CEEB/`。可以先只指定 `module`，查看该模块所有工作图的近期任务。

```json
{"module":"CEEB","drawing":"Pilot/Office.dwg","kind":"report","view":"attention","limit":10}
```

| 参数 | 选择 |
| --- | --- |
| `module` | 省略时列出各模块及打包记录。打包记录可能包含多个模块，仅在省略模块筛选时列出 |
| `drawing` | 需同时提供模块及现存的工作图。优先核对路径和记录里的 SHA-256。只有路径的回执会明确标记 `path_only` |
| `view` | `all` 为全部，`active` 查仍在处理的任务，`attention` 查阻塞、中断或需复核的任务，`candidate` 查可尝试交付预览的编号 |
| `kind` | `report` 报告、`parameters` 参数、`wind_batch` 通风批次、`daylight` 独立采光、`project_wind` 工程风场、`pv_excel` 光伏工作簿、`dxf` 兼容副本、`artifact` 文件扫描、`pdf` 转换、`images` 原图、`tables` 正文表格、`cad` CAD 命令、`chart` 图表、`workflow` 原生工作流、`delivery` 已打包记录、`all` 全部 |
| `limit` 和 `offset` | 每页最多 32 条，默认 20 条。下一页传回 `next_offset`，为空即结束。按回执修改时间倒序，有任务更新时应刷新第一页 |
| `related` | 传入任一已找到的编号。沿明确的来源编号找上游记录和同源导出物。没有明确来源的任务不会按时间或文件名自动合并 |

例如，从一份 BPV 文稿追溯对应的 WPS 转换、文稿插图、[正文表格](report-tables.md)及发电图表。

```json
{"module":"BPV","related":"替换为报告或相应导出编号","view":"candidate"}
```

`items[].id` 是需要找回的编号。提供了 `status_tool` 和 `status_args` 时可以直接据此查询原任务。`source_id` 指向来源。`updated_utc` 是本机记录写入时间，不能用作模拟日期。返回结果不包含路径、账号、CAD 提示原文、参数值、项目名称和任意错误文本。查询仍保留本机编号，请按项目资料管理。

通风批次用 `kind=wind_batch` 查询。`related` 可填参数任务号、批次号或图表导出号。对 `worker_interrupted`，先用批次号调用 `native_wind_batch_status` 核实。原进程已经退出后，按[通风恢复步骤](verification-0.16.md)预览。中断回执会保留，恢复后请查询新批次。交付请选择该批次返回的 `export_id`。 若是 `blocked` 且 `phase=export`，先读取 `reason`。解决出图原因后用同一恢复工具预览。只允许复用全部已完成的工况。

- 指定图纸后，`excluded_by_drawing` 会区分路径不同、缺路径和图纸已改变。即使两份 DWG 完全相同，也不会把乙目录的任务归到甲目录。只记了摘要的旧图表需先去掉 `drawing` 筛选再找。
- `skipped` 记录无法可靠识别的编号数，例如重号、损坏、缺少上游或模块不一致。无 CAD 的独立算例请用原有 `job_status`。查询限 4,096 条记录、单份 JSON 2 MB、合计读取 64 MB。超过总量时会明确报错。
- 只有 `delivery_candidate=true` 的条目才会出现在候选列表。此字段来自回执，不能代替逐文件核对。同一 Word 已随 PDF 收录时，可以省去单独的 Word 编号。后续见[离线交付](delivery.md)。

## 2　查报告停在哪一步

调用 `native_report_status`，传原 `run`。下例还请求按文稿格式统计落盘文件。

```json
{"run":"替换为原报告任务号","inspect_files":true}
```

- `monitor.active` 为真时，按 `poll_after_s` 查询同一任务。`monitor.phase` 从准备、等待命令返回、处理已知窗口，到寻找文稿、检查文件和导出。旧版未保存的步骤可能为空。
- 报告等待循环约每 15 秒更新轮询记录。超过 45 秒未更新时，`poll_delayed` 提醒核对原生窗口。轮询只表明连接器有响应。计算、Office 转换或文件检查本身都可能花时间。工具不会用等待时长生成进度百分比。
- `worker_interrupted` 表示对应连接进程已消失、PID 已被复用或未按时启动。保留原任务，检查 `native_doctor` 与文件，避免重复计算。连接器超时不会关闭中望或 Office。
- `inspect_files` 对已结束任务核对原工作图摘要，统计工作图目录与任务目录下的同格式文稿。`modified_since_start` 按修改时间统计，容许两秒时间差。无文件不排除 Office 中有未保存文稿。时间相近也不能证明归属。工具不自动接管迟到的文稿，不改变原回执。
- 仅在 `state=exported` 且 `export_verified=true` 时按已核验导出使用，仍需确认计算来源及适用工况。模板、参数、命令、导出和模拟结论的证据各有范围。

## 3　处理待复核项

- `license_disconnected` 表示检测到厂商网络服务已断开的明确提示。先保护当前工作并核查网络服务，再从厂商入口重新启动并自行登录。停止状态按进程和启动时刻绑定，不记录命令正文和登录信息。
- `license_review` 表示宿主明确提示授权问题，请在厂商软件核对。`host_exited`、`host_changed` 表示原宿主消失或发生变化。先复核工作图和已落盘成果，再决定是否另建副本。旧回执不会授权向新的进程继续派发命令。
- 另见[工程风场、光伏工作簿与 CAD 兼容副本](verification-0.18.md)。查询工程风场时用 project_wind_status 核对进程和剩余方案。区分原任务与续算任务。
- 工程采光用 `project_daylight_status` 查任务。任务中断时先预览 `project_daylight_resume`，确认后用新编号跟进。报告与图表交付使用各自的回执。
- `verify_sedu_layout` 表示旧版声环境 PDF 缺少版式复核，或修正过的图片缺少页内矢量检查。重新从原生 Word 转换并查看昼夜沿线图。若 `noise_sources_current=false`，先核对工作图、原件和计算记录，避免对同一副本反复发命令。详见[声环境实测](verification-0.14.md)。
- `sun_tables` 是原生报告关联的三表复核图。`sun_labels` 来自图层标注。两者不能互代。`native_report_status` 中的 `sun_sources_current=false` 表示原任务仍在，图纸、原表、选表回执或 Word 已无法重新核验。
- 已派发并结束的 `native_artifact_scan` 可将任务号传给 `native_prepare.after_artifact`。上一张图须仍在原宿主且文件摘要吻合。新副本须另建目录、更换图名。不自动保存或关闭旧图。与 `after_report` 互斥。
- `carbon_reference_not_positive` 表示文稿有数值，但参照强度非正。原文稿留作诊断，不能据此求降幅。`carbon_sources_current=false` 提示已导出文稿或关联文件当前无法通过复核。详见[CEEB 计算与复核](verification-0.13.md)。

| `review` | 处理方法 |
| --- | --- |
| `iteration_cap_missing` | 风场旧回执缺少迭代上限。用原参数任务核对复跑或对照工况，再通过 `native_wind_status` 重新出图 |
| `pdf_pages_missing` | 旧转换回执没有页数。保留原文稿，重新调用 `native_pdf_export` 取得完整记录 |
| `chart_path_missing` | 旧图表没有关联当前导出记录的路径。从原始数据重新生成对应图表 |

MCP 客户端对已识别的输入或归档错误给出具体提示，批次出错时带有序号。其他异常保留通用提示，避免把本机异常文本直接带入对话。

## 4　核对 Word 内容

- 读取本机对应模块 `sys` 目录中的 DOCX、DOTX 主文档文字，忽略空白与兼容字符差异。正文与已识别的厂商模板或章节相同时拒收。只缓存文字摘要，不修改原文件。每模块最多比较 1,024 个模板，单件文件上限 32 MB，正文 XML 上限 8 MB。
- `templates_compared`、`templates_skipped` 和 `template_scan_incomplete` 表示实际覆盖情况。未安装模板、文件不可读或超限时须留意核查范围。改写过的模板或缺少章节的文稿仍可能需要人工核对。
- CEEB 还需能读取受支持的碳排放合计表。`carbon_totals` 中设计与参照建筑的强度用 kgCO₂/(m²·a)，运行碳排放总量用 tCO₂，两种口径分开。对照表出现时核对列序、单位和两列数值。参照值非正时标出 `review_reference`，不计算降碳比例。不支持的表式转人工复核。软件命令行的数字不作为结果。

## 本机复核范围

- 本机 122 条历史记录中，旧版和新版交付所用编号均能找回。筛出了 4 份字段不完整的旧回执，另有 49 条候选经单项 `native_delivery` 预览通过。查询与预览前后 162 个本机 JSON 的修改时间和摘要不变。数字是这批样例的快照。
- 本机对应模块的 190 个厂商 DOCX 负样本全部排除。旧规则仅核对标题等条件时，其中 25 个能通过。8 份既有验收 Word 复查通过。检查不涵盖其他补丁版本或任意改写的模板。
- 早期 CEEB 样图处理“选择模版”窗口后约 478 秒超时，两个检查目录都没有新文稿。现场复核发现所选专篇为 DWG 模版，CAD 正在等插入点。报告书改用 `LJ_TPBG`，详见[命令与核验范围](report-routes.md)。原回执保留未核验状态。
