# 离线成果交付与接收核对

GBSLink 0.9.0　·　Windows x64

如果手头已有本机任务号，直接从下表选择。打包不会向中望派发命令，也不会打开 Office 或上传文件。归档前先确认图纸、地点、参数与工况属于你要交付的项目。示例中的编号需替换为本机返回值。

## 哪些编号可以打包

| 成果 | 传给 `native_delivery.runs` 的编号 | 复查内容 |
| --- | --- | --- |
| `native_report` | 已导出报告的 `run` | 图纸、文稿摘要及模块正文，或 BECH 的逐时工作簿 |
| `native_pdf_export` | 转换任务的 `run` | 一起收录源 Word 和 PDF。核对报告归属、页树和页数。迟到文件还会核对 `pdf-recheck.json` |
| `native_artifact_scan` | 有 `files_captured` 记录的命令 `run` | 校验已记录的变化文件。不纳入输入图、运行日志和纯文本文件。一般扫描列表不能替代命令回执 |
| `GBSDWG`、`GBSDXF` | 这条 CAD 命令的 `job_id` | 结束回执、读回记录、文件摘要。DXF 仅独立读取时会注明 |
| `native_annual_load` | 生成图表或 CSV 后的 `export_id` | 逐时源表及已选导出物 |
| `native_pv_yield` | 生成图表或 CSV 后的 `export_id` | 校验数据及图表。绑定了报告时另核对图纸与 Word 摘要，按回执收录已关联的工程、经济分析和发电数据 |
| `native_wind_status` | `recovery_diagnostics.export_id` | 复跑或对照的图表和 CSV。原参数记录摘要与各季诊断必须相符 |
| `sun_labels` | `export_id` | 标注源表、分组、频数、图表。工作流自动出图时取对应文件的 `charts.export_id` |

- 传入 PDF 任务时不必再单独传同一份 Word 的任务号。按任务保留各自副本和证据，同一份工作簿或标注源表可能在不同任务中出现多次。任务编号不能重复。
- 图表的 `export_id` 与原始计算 `run` 用途不同。0.8.1 已有的暖通、光伏和通风图表可取 `exports` 下含 `summary.json` 的 32 位目录名。旧版日照图需要用原 CSV 重新运行 `sun_labels`。
- 每次选择 1 至 32 个任务，上限 256 个成果文件、单件 250 MB、合计 512 MiB。每类文件另有格式与尺寸检查。遇到未确认项目会提示对应序号，整批停止，不会悄悄略过。仅在原图与已归档结果可信时使用。
- 本版不直接接收外部文件路径、任意文件夹、无回执的 CAD 结果、单独的 `sun_native_board` HTML 或独立求解器目录。未收录的原始算例、求解日志和图纸应随项目在本机妥善保存。

## 从预览到交付

1. 先调用 `native_delivery`。下例为本机三个任务，分别取得了 PDF 转换件、图表和 CAD 导出。

```json
{
  "runs": ["替换为PDF转换run", "替换为图表export_id", "替换为图纸导出job_id"],
  "title": "项目成果复核",
  "execute": false
}
```

2. 查看 `items`、`counts` 和 `plan_sha256`。同一组编号按原顺序再调用 `native_delivery`。带上预览摘要可以防止误换任务、标题或成果，整个步骤可由 MCP 客户端连续执行。

```json
{
  "runs": ["替换为PDF转换run", "替换为图表export_id", "替换为图纸导出job_id"],
  "title": "项目成果复核",
  "execute": true,
  "expected_plan_sha256": "替换为上一步的plan_sha256"
}
```

3. 核验通过后，`index` 指向离线首页。`archive` 指向 `GBSLink-results.zip`，可解压到其他可写目录使用。`zip_sha256` 是压缩包摘要，建议另存。`manifest.json` 记录每个任务、来源说明、文件大小和摘要。`SHA256SUMS.txt` 另覆盖清单与首页。复核完成前不发布正式目录。
4. 原生文件内容按原字节复制，文稿、数据或 CAD 可能保留工程信息或本机路径。分享前须检查具体文件。分享工具时应发源码 ZIP，成果包与软件安装目录分开保管。

### 本机复查

将打包结果里的归档 `run` 传给 `native_delivery_check`。它核对归档目录、原有回执和压缩包，不会把来源目录后来的修改写回归档。

```json
{"run":"替换为打包返回的run","expected_sha256":"替换为zip_sha256"}
```

### 接收方复查

- 已有 MCP 时，把收到的压缩包放到安装目录的 `incoming` 内。传文件名给 `native_delivery_check`，无需发送方的工作目录。`run` 与 `received_zip` 二选一。
- 仅有 Python 时，将 ZIP 拖到源码中的 `06-verify.cmd`。也可以在 PowerShell 运行下面的命令。命令退出码为 0 表示核对通过，非零表示检查失败或参数不对。接收端只读 ZIP，不解压，不执行包内文件，不依赖厂商软件。
- 失败时保留原包，先核对收到的是成果 ZIP，检查预期摘要来自同一份成果，并请发送方复查。本机 `verified=true` 仅表示文件校验一致。没有外部摘要时 `expected_digest_checked=false`。不能从包内自带的摘要推断作者身份、文件来源可信或项目合规。

```json
{"received_zip":"GBSLink-results.zip","expected_sha256":"替换为发送方另行提供的zip_sha256"}
```

```powershell
.\06-verify.cmd "D:\成果\GBSLink-results.zip" "替换为发送方提供的64位小写摘要"
```

## 日照标注的重复网格

使用 `GBSSUNCSV` 导出“日-结果”图层后，调用 `sun_labels`。第一次省略组号，保留完整导出表。

```json
{"drawing":"Demo/Study.dwg","csv_name":"Study.sun-替换为32位编号.csv"}
```

| 返回状态 | 处理方式 |
| --- | --- |
| `single_grid` | 输出分布图、频数与占比。标记按原文分档 |
| `repeated_grids` | 每个位置重复次数相同、同一文字 Z 值、每组坐标及行序完全相同、句柄严格递增时，按原始排列拆分。最多 12 组，每页最多 3 组，共用色标。无默认有效组 |
| `group_selected` | 提供从 1 开始的 `group` 与完整源表 `sha256` 后单独绘制。分母只计该组，保留未经改动的原 CSV |
| `ambiguous_grid` | 局部重叠、跨标高或顺序无法核实时只保留源表和原因。请核对原图或使用干净副本重新分析 |

`labels.csv` 是未经改动的原表。重复网格另有 `grid_01.csv` 等分组文件及 `positions.csv` 逐点对照。`counts.csv` 分组统计，所有组均使用原标记，不能把 `2+` 当作 `2` 或擅自折为小数小时。文字中心来自图元外包框，文字标高不等于分析高度。组号与手动选组都不能证明计算工况。`sun_native_board` 还需要对应 CAD 回执、源表摘要、工况与网格尺寸。

## 本机验收结果

2026-12-22，斯维尔绿建 2025 与 ZWCAD OEM 2021，使用既有的多个软件样例。

- 独立 MCP 客户端从 16 份回执归档 10 个模块、62 个成果文件。包含 8 组 Word 与 WPS PDF，共 212 页。3 份源 Word 可追溯到本机报告任务，5 份为已保存文稿。其中 PHES 采用超时后的原任务复查记录。
- 另外取得 BECH 原生 Excel 和图表、BPV 发电数据与重绘、VENT 两套三季复跑诊断、SUN 两套标注图，4 张命令后变化的候选图及 1 份中望重读 DWG。文件数按归档副本计，不能与独立模拟次数相等同。
- 日照原表 32,835 行，每组 10,945 个位置。第 1、3 组标记相同，第 2 组相比第 1 组有 8,332 处不同。测试选取第 2 组只为复核导出，未指定其为有效工况。
- 同一份 ZIP 分别由生成端、接收端 MCP、标准库脚本复核。传错外部摘要被拒绝。测试另覆盖漏件、同名冲突、摘要错误、越界路径、未登记文件、源文件变动和无关回执。
- [各模块原生验收边界](verification-0.8.md)仍适用。原样例、图纸、ZIP 和本机记录均不随 GitHub 源码分发。
