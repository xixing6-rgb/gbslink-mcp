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
        "仅 ITES、PHES、BECH、BPV 有联合计算入口",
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
