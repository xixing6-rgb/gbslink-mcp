"""Cross-check the BPV 2025 report tables against full precision source series.

All values are read in document order. Never infer missing months, sort a shifted year
sequence into place, or equate the rounded table sum to the total printed by BPV.
"""

from __future__ import annotations

import re
from math import fsum
from unicodedata import normalize

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MONTH = ["月份", "太阳能总辐照量kWh/m2", "交流发电量MWh", "占全年百分比%"]
ANNUAL = ["年", "组件衰减率(%)", "年发电量(MWh)", "发电利用小时数(h)"]
BALANCE = ANNUAL[:3] + ["收益(万元)", "收益平衡(万元)", ANNUAL[-1]]
# Half a unit in the reported decimal place plus the precision of the native source.
MONTH_MWH = 0.0051
RADIATION = 0.0505
SHARE_POINT = 0.051
YEAR_MWH = 0.0055


def _word_tables(root):
    def text(cell):
        value = "".join(n.text or "" for n in cell.iter(W + "t"))
        return "".join(normalize("NFKC", value).split())

    result = {}
    for table in root.iter(W + "tbl"):
        rows = [[text(c) for c in row.findall(W + "tc")] for row in table.findall(W + "tr")]
        if not rows or not rows[0]:
            continue
        head = rows[0]
        if head == MONTH:
            kind = "monthly"
        elif head == ANNUAL:
            kind = "annual"
        elif head == BALANCE:
            kind = "balance"
        elif head[0] == "月份" or any("年发电量" in x or "组件衰减率" in x for x in head[1:]):
            raise ValueError("光伏报告的月表或逐年表列名、单位与已验证版本不符")
        else:
            continue
        if kind in result:
            raise ValueError("光伏报告包含重复的发电量表")
        result[kind] = rows[1:]
    return result


def _check(raw, expected, tolerance, label, unit=""):
    if not re.fullmatch(r"[0-9]{1,16}(?:\.[0-9]{1,12})?" + re.escape(unit), raw):
        raise ValueError(f"光伏报告的{label}格式或单位异常")
    value = float(raw.removesuffix(unit))
    if abs(value - expected) > tolerance + 1e-10:
        raise ValueError(f"光伏报告的{label}与原生数据不一致")
    return value


def _months(rows, info):
    months, total = info["monthly"], info["first_year_mwh"]
    if len(rows) != 14 or len(months) != 12 or total <= 0:
        raise ValueError("光伏报告需要十二个月及年合计")
    result = []
    for i, (row, source) in enumerate(zip(rows[:12], months), 1):
        label = f"{i}月"
        if len(row) != 4 or row[0] != label or source["month"] != i:
            raise ValueError("光伏报告中的月份缺失、重复或错序")
        val = source["first_year_mwh"]
        radiation = source["irradiation_kwh_m2"]
        pct = val / total * 100
        energy = _check(row[2], val, MONTH_MWH, label + "交流发电量")
        result.append(
            {
                "month": i,
                "hours": source["hours"],
                "raw_kwh": source["raw_kwh"],
                "xml_mwh": val,
                "word_mwh": energy,
                "word_minus_xml_mwh": round(energy - val, 9),
                "xml_kwh_m2": radiation,
                "word_kwh_m2": _check(row[1], radiation, RADIATION, label + "总辐照量"),
                "xml_percent": round(pct, 9),
                "word_percent": _check(row[3], pct, SHARE_POINT, label + "占比"),
            }
        )
    annual, repeated = rows[-2:]
    if len(annual) != 4 or annual[0] != "全年" or len(repeated) != 2 or repeated[0] != "年总发电量":
        raise ValueError("光伏报告的年度合计行缺失")
    irradiance = fsum(m["irradiation_kwh_m2"] for m in months)
    # Each month in the project XML has limited precision, so compare the separately
    # rounded Word total with the XML sum, not the sum of displayed Word rows.
    yearly_rad = _check(annual[1], irradiance, 0.05 + 12 * 0.0005, "全年辐照量")
    yearly = _check(annual[2], total, 0.005 + 12 * 0.0001, "全年发电量")
    _check(annual[3], 100, 0, "全年占比")
    _check(repeated[1], yearly, 0, "年总发电量", "MWh")
    return {
        "word_months": result,
        "word_first_year_mwh": yearly,
        "word_irradiation_kwh_m2": yearly_rad,
        "word_months_checked": len(result),
    }


def _years(primary, secondary, info):
    values = info["economics"]["generation_kwh"]
    n = len(values)
    if not 1 <= n <= 100 or len(primary) != n + 1 or len(secondary) != n + 1:
        raise ValueError("光伏报告的逐年表、收益表与经济分析年数不符")
    result = []
    for i, (raw, a, b) in enumerate(zip(values, primary, secondary), 1):
        label = f"第{i}年"
        if len(a) != 4 or len(b) != 6 or a[0] != label or b[0] != label:
            raise ValueError("光伏报告的年度缺失、重复或错序")
        k = _check(a[2], raw / 1000, YEAR_MWH, label + "发电量")
        same = _check(b[2], k, 0, label + "收益表发电量")
        if a[1] != b[1] or a[-1] != b[-1]:
            raise ValueError("光伏报告两张逐年表的衰减率或利用小时数不一致")
        result.append(
            {
                "year": i,
                "xml_kwh": raw,
                "word_mwh": k,
                "balance_word_mwh": same,
                "word_minus_xml_mwh": round(k - raw / 1000, 9),
            }
        )
    a, b = primary[-1], secondary[-1]
    if len(a) != 4 or a[0] != "总计" or len(b) != 3 or b[0] != f"{n}年总计":
        raise ValueError("光伏报告缺少逐年发电总计")
    total = _check(a[2], fsum(values) / 1000, 0.005 + 0.0005 * n, "全周期总量", "MWh")
    _check(b[1], total, 0, "收益表全周期总量", "MWh")
    return {"word_years": result, "word_lifetime_mwh": total, "word_years_checked": n}


def compare(root, info):
    """Return explicit coverage. Older templates with no matching table yield zero checks."""
    tables = _word_tables(root)
    checks = {"word_months_checked": 0, "word_years_checked": 0}
    if "monthly" in tables:
        checks.update(_months(tables["monthly"], info))
    if ("annual" in tables) != ("balance" in tables):
        raise ValueError("光伏报告缺少配对的逐年发电表或收益表")
    if "annual" in tables and info.get("economics"):
        checks.update(_years(tables["annual"], tables["balance"], info))
        if checks.get("word_months") and checks["word_first_year_mwh"] != checks["word_years"][0]["word_mwh"]:
            raise ValueError("光伏报告月表和逐年表的首年发电量不一致")
    checks["word_tables_match"] = bool(checks["word_months_checked"] and checks["word_years_checked"])
    return checks
