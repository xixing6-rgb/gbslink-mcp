# GBSLink 0.10.0 实测与调用示例

2026-12-22　Windows x64 · 斯维尔 2025 简体中文版 · ZWCAD OEM 2021 · WPS

这些实验使用多个厂商样例，各自的地点和模型不同。数字用于验证软件连接与文件一致性。需要核对其他模块时，请看[此前的模块表](verification-0.8.md)和[离线交付](delivery.md)。所有示例路径相对于 `cases/模块代码/`，使用独立工作副本。

## 从一个光伏任务取得数据、报告与图

1. 调用 `native_doctor`、`native_prepare` 核实模块、图纸和空闲状态。软件要求登录时在厂商窗口完成。只对同一方案的整图做精算，提前核对地点和原生设置。确保工作目录没有旧的同名成果子目录。
2. 用 `native_report` 预览下列参数。确认可计算后，把 `execute` 改为 `true`。保持客户端连接，使用 `native_report_status` 轮询原任务号。重复调用执行入口会产生新任务。

```json
{"module":"BPV","drawing":"Solar/Trial.dwg","calculate":true,"weather_site":"北京","report_format":"word","export_despite_pv_warning":false,"execute":false}
```

若原生软件提示经济效益极低，默认停止。仅在已决定保留该警告出具样例文稿时使用 `export_despite_pv_warning=true`。实测使用了这个选项。程序不会根据发电量推算收益或把软件中的 0 年解读为立即回本。

3. 在 `state=exported` 且 `export_verified=true` 后调用 `native_pv_yield`。指定报告任务号才会核对 Word。此步不再运行计算。

```json
{"drawing":"Solar/Trial.dwg","report_run":"替换为BPV报告run","export_csv":true,"export_board":true}
```

| 实机步骤 | 本次观察 |
| --- | --- |
| 光伏发电、经济效益、报告 | 一次请求按 `LJ_RZ_GFFD`、`LJ_RZ_JJXY`、`LJ_RZ_GFBG` 顺序完成，约 96 秒。此时间不含登录、准备图纸、转换 PDF |
| 原生输入 | 北京样图，393 块组件，143.28 kWp。遮挡物选择回执 398。首年衰减 5% |
| 逐时发电 | 无时间戳的原生 CSV 共 8,760 行，合计约 159,322.936 kWh。按每 24 行一天汇总，扣除首年衰减后与 XML 每月合计核对。不能据此确认小时排序 |
| 首年 | XML 各月合计 151.3568 MWh，Word 显示 151.36 MWh。12 个月的交流发电量、辐照量与占比逐项核对 |
| 逐年 | 经济分析 XML 的 25 个年发电量逐个与发电表和收益表对照。两表累计均为 3,482.49 MWh。原文提示经济效益低、投资未收回。未取得 BPV 原生 Excel |

`source_bound` 表示报告任务固定了原始数据摘要。`continuous_report` 还要求该任务确实调用了联合计算并核对数据。`word_totals_match` 只表示总量等字段相符。`word_months_checked` 和 `word_years_checked` 分别记录实际校验行数。`word_tables_match` 要求月表与两张逐年表均完成核对。没有相应表格或源数据时不会凭年总量判定逐项一致。

- `pv_hourly.csv` 保留源行号与电量，`pv_monthly.csv` 是按月汇总。对应表格通过核对时，另有 `pv_word_months.csv`、`pv_word_years.csv`，差值均为报告值减 XML 值。四份导出表和发电图为连接器派生成果。
- 匹配表头、单位、月份、年度、累计行及两张逐年表的对应列。逐行容差为月发电量 0.0051 MWh、月辐照量 0.0505 kWh/m²、占比 0.051 个百分点、年发电量 0.0055 MWh。总计单独按原生来源精度核对。容差只用于文件显示与舍入核对。
- 同一图纸、Word 和数据须保持原样。归档时重新读取源文件核验。未知格式、缺少配对表格、年份乱序或值不一致时请复查原文，不对调列或补值。

## 从已核验的 Word 提取原图

调用 `native_report_images`。`run` 可以是 `native_report` 的 Word 任务号，也可以是 `native_pdf_export` 的已验 WPS 转换任务号，后一种使用转换前的 Word。

```json
{"run":"替换为文稿或转换任务号","min_side_px":120,"execute":false}
```

预览返回 `word_sha256`、`images`、`skipped`。根据预览里的 `number` 选图，序号按正文首次引用的媒体部件排列，可能跳号。下例中的序号仅演示用法。省略 `numbers` 会选择符合尺寸要求的全部受支持原图。

```json
{"run":"与预览相同的任务号","min_side_px":120,"numbers":[2,4],"expected_word_sha256":"替换为预览返回的word_sha256","execute":true}
```

- 只读取正文内嵌的 PNG、JPEG 和 BMP。相同部件被多次引用时保留一份并记录引用次数。不会访问外链或渲染 WMF，不执行文档内的脚本。保留原始字节，裁切、图上标注或组合方式可能与 Word 排版不同。
- 提取时校验解码、体积、像素数与哈希。BPV 的 `same_bytes_as` 表示与已识别的工程原文件逐字节相同。示例有 6 张匹配。其他图片需自行对照图题和图例。不能把厂商标识、示意图和渲染图计为独立模拟。
- 用 `native_delivery` 传入此次 `export_id`。按需同时传入 WPS 转换任务号以附上原报告和 PDF。接收方解压后在首页展开对应模块即可查看和下载图片。

| 原生 Word 来源 | SPON | BECH | BPV | BECS | BESI | ITES | TERA | PHES | 合计 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 正文内部引用 | 15 | 9 | 15 | 10 | 9 | 89 | 4 | 9 | 160 |
| 不重复媒体部件 | 15 | 9 | 14 | 10 | 9 | 88 | 4 | 9 | 158 |
| 短边至少 120 像素的已验原图 | 12 | 8 | 12 | 4 | 8 | 81 | 3 | 8 | 136 |

排除了 14 个不支持的部件和 8 张较小的图片。原图、报告和图纸都保留在测试机，不包含在仓库中。

## 海绵专篇的工程资料

`native_profile` 返回 `automation.report.sponge_overview`。`native_report` 允许通过同名参数补齐已有工程概况的空栏。只提交来自真实项目的已确认信息，数字以不含单位的字符串传入。省略整个对象表示沿用完整的原有资料。

| 参数 | 原生字段 | 要求 |
| --- | --- | --- |
| address | 项目地址 | 单行 |
| land_use | 用地性质 | 单行 |
| building_use | 建设功能 | 单行 |
| floor_area_m2 | 总建筑面积 | 正数，m² |
| green_percent | 绿地率 | 0 到 100 的数值，不加百分号 |
| standard | 设计目标制定依据的标准 | 单行，须按项目确定 |

核对已有内容、空白字段以及原生窗口中的控制率区域。缺项时查看 `missing_inputs`。同一字段已有不同值则停止。写入前和每次填写后，对照其余字段是否发生变化。不会自行选择控制率区、地点、雨量资料或措施。已有部分输入的弹窗保留给使用者检查。

本机实际测试了两份图。第一份工程概况六项为空，停止导出。第二份办公样图内已有 97,500 m²、38% 绿地率和五项措施，生成 Word，退出专篇对话框，WPS 转出 17 页。六项补填动作另以模拟控件测试，尚缺真实空白工程上完整的补填实测。

## 切换副本和排查停滞

批量测试同一模块时，先等待上一份 `native_report` 结束。要在同一中望实例中打开另一份工作图，调用 `native_prepare`，传入上一份已结束报告的 `after_report`。默认预览。

```json
{"module":"SPON","drawing":"WaterB/Planning.dwg","after_report":"替换为前一份报告任务号","ignore_missing_shx":false,"execute":false}
```

- 只在原宿主仍运行、上一工作图仍为活动图、文件摘要一致、CAD 空闲并使用多文档模式时加开新标签。新副本须使用不同目录和文件名。保留已有标签，不保存、不关闭。实测保留了被中望标记为修改过的原测试图。
- 对最小化标题中的 `P~.dwg` 等缩写，先核对完整 COM 文件名、配置、宿主进程和活动子窗口，命令期间继续检查同一子窗口。标题缩写本身不能作为身份依据。
- 实测一份副本启用了 `ignore_missing_shx=true`，只对当前打开操作忽略缺失字库，保留“始终执行我的当前选择”为未选中。缺字会影响出图，正式项目请补齐字体。
- BPV 原生导出两份图纸。DWG 由中望重读，DXF 由 ezdxf 独立读回，模型空间均为 485 个实体。DXF 的 `cad_reopened=false`，未将中望重读计作通过。
- SPON 曾出现“找不到该产品授权信息”，连接器停止派发。后续已登录会话完成导出。该提示单独不能说明账号密码是否正确。登录和授权仍由用户在厂商软件处理。
- CEEB 实测已到 `LJ_BSBB` 模版选择，超时后未确认新 Word。后续检查发现所选专篇的 DWG 模版正在等待插入点。`cad_stage=ceeb_reference_carbon` 仅表示 `LASTPROMPT` 中上一次输出的类别。查看原任务和 CAD 当前提示，不重复计算。0.11.1 起，Word 报告书改用 `LJ_TPBG`。见[报告入口表](report-routes.md)。
