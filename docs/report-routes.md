# 原生报告从哪里出

适用范围为简体中文斯维尔绿建 2025、ZWCAD OEM 2021。本页记录本机菜单与样例回执。安装目录、授权与补丁不同，请以 `native_profile` 和当前任务的回执为准。

## 1　先核对报告入口

`native_report` 默认只预览。下例适用于 `cases/CEEB/Pilot/Office.dwg` 已存在的情况。工作副本应来自受信任的项目。

```json
{"module":"CEEB","drawing":"Pilot/Office.dwg","report_format":"word","execute":false}
```

返回的 `route` 按派发顺序列出固定的命令编号、预期菜单名、是否发现和是否匹配。报告书会使用已有计算结果。预览不打开报告窗口，不插图，不计算。

```json
[{"command":"LJ_TPBG","label":"报告书","present":true,"matched":true}]
```

- `native_profile` 的 `automation.report.menu` 描述主入口，`calculation_route` 描述允许的计算路径。`05-doctor.cmd` 也会显示有待复核的报告入口。
- 核对菜单名称时忽略空白和菜单方向标记。菜单被注释、命令有额外内容、同一报告命令有冲突名称，或名称与本机支持版本不同，报告任务会停止。可在 `native_profile` 中检查 `installed_actions` 和 `menu_detected`。
- 确认工作图、计算条件与输出格式后再传 `execute=true`。保持客户端连接，用 `native_report_status` 查询同一个 `run`。`export_verified` 对应一个文件及其核对结果。模拟有效性、项目参数与标准适用性另行核对。

## 2　13 个模块的入口与实测

| 模块 | 报告或结果窗口入口 | 联合计算 | 本机原生文稿样本 |
| --- | --- | --- | --- |
| SUN 日照 | `LJ_RZ_RZBG` 日照报告 | 自动核对并选择三张已有原表 | [Word、PDF、表格和重绘实测](verification-0.15.md)，无重算 |
| DALI 采光 | `LJ_CG_CGBG` 采光报告 | — | Word 待验 |
| VENT 通风 | `LJ_V_SWBG` 室外报告 | — | Word 待验，[本机三季隔离复跑](verification-0.16.md)另计 |
| BPV 光伏 | `LJ_RZ_GFBG` 光伏报告 | `LJ_RZ_GFFD` → `LJ_RZ_JJXY` → 报告 | Word，精算伴随六表 XLS |
| BECS 节能 | `LJ_JNBG` 节能报告 | — | Word |
| BESI 能耗 | `LJ_BSBG` 能耗报告 | — | Word |
| BECH 负荷 | `LJ_FHLL` 负荷浏览 | `LJ_QNFH` 全年负荷 | Excel、Word |
| CEEB 碳排放 | `LJ_TPBG` 公建报告书 | 公建 `LJ_TPJS` → `LJ_TPBG`，住宅 `LJ_TPJS` 窗口内选报告 | 公建快速与住宅全生命周期 Word，住宅另外两类分步验证 |
| ITES 热舒适 | `LJ_V_DBBG` 室温报告 | `LJ_V_ZRSW` 自然室温 | Word |
| TERA 热环境 | `LJ_RD_RDBG` 热环报告 | — | Word |
| PHES 超低能耗 | `LJ_P_NHFX` 能耗计算 → 能耗结果 → 报告书 | 必须显式 `calculate=true` | Word |
| SEDU 声环境 | `LJ_ZS_ZSBG` 噪声报告 | `LJ_ZS_ZSJS` 噪声计算 → 昼夜彩图 → 噪声报告 | [高架桥样例精算两次，Word](verification-0.14.md) |
| SPON 海绵 | `LJ_SC_HMZP` 海绵专篇 | — | Word，已验证六字段补填、分区与指标复核 |

表中“—”表示本工具的报告调用没有串联前置计算。已核验的文稿样本来自不同测试工程。表格只列 `native_report` 接入的入口。DALI 眩光报告、VENT 室内报告、SEDU 隔声报告等在本机菜单中另有命令，未计入这里的报告导出实测。

## 3　CEEB 旧任务为什么没有 Word

0.13.0 已用两份独立副本实测报告书。需要补算负荷、能耗时，请按[联合计算与原始数据复核](verification-0.13.md)操作。直接导出旧结果不会自动补算。

0.18.0 的 BPV 通过 Word 路线发起，六表 XLS 有独立回执。请查看[原生工作簿与中断恢复](verification-0.18.md)。仅 BECH 可直接设置 report_format 为 excel。

0.17.0 新增[住宅报告路径与实测边界](verification-0.17.md)。住宅需要 `calculate=true` 且显式传 `ceeb_book`。不要把公建的两条命令照搬到住宅，也不要依赖窗口上次记忆的报告类型。

本机菜单中，`LJ_TPJS` 对应碳排计算，`LJ_TPBG` 对应报告书，`LJ_BSBB` 对应碳排专篇。专篇的文件类型与所选模版有关。在这次示例里，选中的“碳排放计算专篇”对应安装目录 `sys/ste` 下的 DWG。其他专篇也可能有 DOCX 模版，不能靠“专篇”二字推断文件类型。

旧任务发送 `LJ_BSBB`，确认模版后约 478 秒超时。中望界面要求指定左下角插入点，`LASTPROMPT` 却仍然显示上一条参照建筑数值。该数字无法证明计算进度、最终碳排放量或文稿状态。

1. 用 `native_history` 找回旧任务，再查 `native_report_status` 和 `native_doctor`。`cad_stage_source=LASTPROMPT`、`cad_prompt_verified=false` 表示只能识别历史输出。
2. 若 CAD 仍忙，先核对原图命令行。不要在未知命令下输入坐标或重发。确认确实在插图时，根据测试图需求完成插图或在原窗口退出该命令。旧任务的 Word 结果仍保留未核验状态。
3. 需要 Word 时先确认宿主空闲和副本身份，使用新版 `native_report`。检查新文稿标题、表格单位、合计和图纸一致性。报告里出现零值时应核对原生计算结果和参照工况。

详见[任务与报告核对](history.md)、[模块实测记录](verification-0.8.md)和[离线交付](delivery.md)。
