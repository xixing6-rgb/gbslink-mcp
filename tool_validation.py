"""Forward anticipated validation errors through MCP without disclosing exception data."""

from __future__ import annotations

import re
from functools import wraps

from mcp.server.mcpserver.exceptions import ToolError
from suite_profiles import REPORTS, report_menu_error, report_route

# Never relay arbitrary ValueError text. XML errors, paths, prompts and project
# metadata can all be local to the caller. Only reviewed static messages pass.
_MENU_ERRORS = frozenset(
    report_menu_error(module, step)
    for module in REPORTS
    for calculate in (True, False)
    for step in report_route(module, {}, calculate)
)
_PUBLIC = _MENU_ERRORS | frozenset(
    {
        "需要有效的 32 位任务或会话编号",
        "layout 只接受 cells 或 grid",
        "preview_rows 应为 0 至 5",
        "预览文本请指定 1 至 5 个正文表号",
        "正文表号必须是非空且不重复的正整数列表",
        "指定的正文表号不存在",
        "正文含嵌套或容器表，无法保证表号",
        "正文表格导出超过限制，请分批选择",
        "正文文本仅支持预览，导出时请将 preview_rows 设为 0",
        "正文没有可导出的表格",
        "表格回执未确认",
        "表格与源文稿或导出回执不符",
        "展示表格原文需要选取 native_report_tables 的导出编号",
        "表格原文超过首页容量，请分批或关闭 include_table_text",
        "离线目录过大，请分批导出",
        "Word 纵向合并与上一行不匹配",
        "Word 行列数与声明的网格不匹配",
        "表格含未支持的修订、隐藏内容或旧式横向合并",
        "任务不存在或目录异常",
        "任务记录不匹配",
        "正文与本机厂商模板或章节相同，不能作为已生成的报告",
        "碳排放合计栏缺值或格式不明，请核对原生报告",
        "碳排放对照表的列顺序或单位不匹配",
        "碳排放合计行缺少、重复或列数异常",
        "未识别填有数据的碳排放对照表或运行碳排放合计",
        "只允许 cases/对应模块 内的 DWG 副本",
        "本机任务目录异常",
        "请使用已知的 kind 和 view",
        "limit 为 1 至 32，offset 为非负分页位置",
        "按工作副本筛选时请指定模块",
        "记录数量或体积超过索引上限，未返回不完整的列表",
        "未找到可关联的任务号",
        "查询期间图纸发生变化，请重新核对",
        "转换回执缺少页数，请用原文稿重新转换",
        "旧图表缺少导出记录路径，请从已核对的源数据重新出图",
        "风场图记录缺少迭代上限，请核对原工况并重新出图",
        "原生报告未确认导出",
        "文件摘要与任务记录不符",
        "成果文件缺失或不在本任务允许的目录内",
        "文稿仍有变化，保留副本供检查",
        "编号没有唯一的可归档回执。制图请传 export_id，文稿请传 run，CAD 请传 job_id。",
        "来源、标题或选择顺序已变化，请重新预览",
        "标题请控制在 58 字内，勿填写路径、账号或电话",
        "预览摘要应为 64 位小写 SHA-256",
        "每次可选择 1 至 32 个本地任务号",
        "任务号无效或重复",
        "请提供本机归档 run 或 incoming 中的 ZIP 文件名，两者选一",
        "仅支持 incoming 目录下的 ZIP 文件名",
        "报告和所选工作图不匹配",
        "中望导出未取得完成回执",
        "仅 ITES、PHES、BECH、BPV、CEEB、SEDU 有联合计算入口",
        "计算范围应与原生对话框的万平方米显示值一致，noise_area_m2 须为 100 至 9999900 的整百平方米",
        "noise_area_m2 仅用于 SEDU 声环境新计算",
        "声环境计算要求独立副本，图纸同名目录必须为空",
        "声环境已有原图或路径异常，不覆盖",
        "需要本机 SEDU 联合计算、昼夜存图和 Word 全部完成的任务号",
        "声环境源文件、图纸或报告不再匹配",
        "声环境原生文件已变更",
        "声环境图纸或报告已变更",
        "声环境原生数据与复核图表回执不符",
        "本次声环境原生文件不完整或日期异常",
        "报告与原生 1.5 米沿线点或限值列不符",
        "声环境 Word 正文未引用本次四张原生彩图",
        "声环境 Word 未引用本次原生矢量图",
        "声环境报告的沿线图超出页面，需从原生 Word 重新转换",
        "声环境 PDF 未核实两张沿线图的页内矢量内容",
        "声环境 WMF 图头校验失败",
        "声环境展板点数过多，请先导出 CSV",
        "声环境参评楼高度无效",
        "声环境阶段不完整",
        "上一任务未结束、无宿主记录或模块不一致",
        "成果任务未派发或对应命令不可用",
        "下一份样图需要不同的目录和图名",
        "碳排计算需要无旧结果的独立工作副本",
        "碳排计算目录异常",
        "只可接续 15 分钟内在派发时中断的 CEEB 碳排计算探测任务",
        "本任务已经请求关闭结果页，禁止重复确认",
        "未见原副本的碳排结果页，未关闭",
        "需要 CEEB 联合计算且已核对设计与参照强度的报告任务",
        "碳排参照强度非正，不能作为有效降碳结果归档",
        "碳排原始结果文件已变化",
        "碳排数据与复核图表回执不符",
        "碳排计算图纸已改变",
        "碳排报告分项与原生计算数据不一致",
        "需要唯一的设计和参照碳排结果",
        "碳排 Word 与两套原生计算的设计或参照强度不符",
        "照明分月数据无法与全年合计对应",
        "目前仅核对两组供冷、供暖与照明的快速计算报告",
        "碳排报告的分项、对照表或目标不唯一",
        "PHES 需显式允许随报告计算负荷和能耗",
        "气象地点核对仅用于 BECH、BPV 新计算",
        "BPV 整图精算要求指定原生气象地点 weather_site，程序不会代选城市",
        "暖通支持 excel 或 word，其余模块仅支持 word",
        "经济效益警告只适用于 BPV",
        "该模块没有此授权菜单项",
        "不要在任务中填写账号或凭据",
        "请提供简短的单行文字",
    }
)


def public_message(error):
    text = str(error)
    if text == "Unknown module":
        return "未知模块，请先用 suite_modules 核对模块代码"
    item = re.fullmatch(r"(第 (?:[1-9]|[12][0-9]|3[0-2]) 项无法归档。)(.+)", text, re.DOTALL)
    if item:
        why = (
            item[2] if item[2] in _PUBLIC else "请核对原任务、文件及摘要，使用 native_history 查找可用编号。"
        )
        return item[1] + why
    return text if text in _PUBLIC else ""


def explain(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except ValueError as error:
            message = public_message(error)
            if not message:
                raise
            raise ToolError(message) from None

    return wrapped
