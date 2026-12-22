"""Read the SPON 2025 design report without choosing between conflicting native tables."""

from __future__ import annotations

import hashlib
import re
import zipfile
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from defusedxml import ElementTree as ET

import handoff as h
import sponge_profile as profile

SHAPE = "海绵专篇的分区、设施或指标表与支持的格式不符"
ECHO = "海绵专篇正文与工程概况不符，请检查输入和生成的文稿"
SOURCE = "需提供工作图及原始 Word 未变的 SPON 本机报告任务"
MISMATCH = "海绵图表、原始报告或导出回执不符"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ITEMS = ["年径流总量控制率", "年径流污染控制率", "下沉式绿地率", "透水铺装率", "种植屋面率"]


def require(ok, message=SHAPE):
    if not ok:
        raise ValueError(message)


def number(val, high=1e10, *, positive=False):
    require(isinstance(val, str) and re.fullmatch(r"[0-9]{1,11}(?:\.[0-9]{1,6})?", val))
    out = float(val)
    require(out <= high and (out > 0 or not positive))
    return out


def pct(val):
    return number(val, 100)


def rounded(val):
    return float(Decimal(str(val)).quantize(Decimal(".01"), rounding=ROUND_HALF_UP))


def text(el):
    return "".join(k.text or "" for k in el.iter(W + "t")).strip()


def fingerprints(fields):
    require(set(fields) == profile.FIELDS.keys(), ECHO)
    return {key: hashlib.sha256(value.encode("utf-8")).hexdigest() for key, value in fields.items()}


def root_of(path, sha):
    import native_excel

    require(
        path.is_file() and 0 < path.stat().st_size <= native_excel.MAX_SIZE and h.digest(path) == sha, SOURCE
    )
    native_excel.office_zip(path)
    with zipfile.ZipFile(path) as z:
        name = "word/document.xml"
        require(z.namelist().count(name) == 1 and z.getinfo(name).file_size <= 32 * 1024 * 1024)
        root = ET.fromstring(z.read(name), forbid_dtd=True)
    require(h.digest(path) == sha, SOURCE)
    return root


def paragraphs(root):
    return [text(p) for p in root.iter(W + "p")]


def unique(values, message=SHAPE):
    require(len(values) == 1, message)
    return values[0]


def check_overview(ps, rec):
    """Compare values in their own labelled positions. Never return project names or addresses."""
    lines = [p for p in ps if p.startswith("本项目位于") and "总建筑面积为" in p]
    match = re.fullmatch(
        r"本项目位于(.+?)，项目用地性质为(.+?)，建设功能为(.+?)，总用地面积为([0-9.]+)㎡，"
        r"总建筑面积为([0-9.]+)㎡，绿地率为([0-9.]+)%。",
        unique(lines, ECHO),
    )
    require(match, ECHO)
    grounds = unique(
        [x for p in ps for x in re.findall(r"^本项目位于.+?，用地性质为.+?，根据(.+?)，要求的控制目标为", p)],
        ECHO,
    )
    address, use, fn, area, floor, green = match.groups()
    actual = {
        "address": address,
        "land_use": use,
        "building_use": fn,
        "floor_area_m2": floor,
        "green_percent": green,
        "standard": grounds,
    }
    require(all(profile.valid(k, v) for k, v in actual.items()), ECHO)
    input_values = rec.get("sponge_overview", {})
    filled = rec.get("overview_filled", [])
    settings = rec.get("settings", {})
    require(
        isinstance(input_values, dict)
        and isinstance(filled, list)
        and isinstance(settings, dict)
        and all(isinstance(k, str) and k in input_values for k in filled)
        and len(set(filled)) == len(filled)
        and all(k in actual and v == actual[k] for k, v in input_values.items())
        and all(settings.get(k) == actual[k] for k in profile.NUMBERS),
        ECHO,
    )
    signed = "overview_sha256" in rec
    if signed:
        require(fingerprints(actual) == rec["overview_sha256"], ECHO)
    keys = set(actual) if signed else set(input_values) | profile.NUMBERS
    return {
        "confirmed": [k for k in profile.FIELDS if k in keys],
        "provided": [k for k in profile.FIELDS if k in input_values],
        "filled": [k for k in profile.FIELDS if k in filled],
        "all_read_back": signed,
        "area_m2": number(area, positive=True),
        "floor_area_m2": number(floor, positive=True),
        "green_pct": pct(green),
    }


def confirm(rec, evidence):
    root = root_of(Path(evidence["path"]), evidence["sha256"])
    evidence["sponge_echo"] = check_overview(paragraphs(root), rec)


def tables(root):
    values = []
    for table in root.iter(W + "tbl"):
        rows = [[text(c) for c in r.findall(W + "tc")] for r in table.findall(W + "tr")]
        require(rows and len(rows) <= 2500 and len(values) < 200)
        values.append(rows)
    return values


def pick(data, *headers, optional=False):
    choices = [(i, t) for i, t in enumerate(data, 1) if all(x in t[0] for x in headers)]
    if optional and not choices:
        return None, []
    return unique(choices)


def areas(data):
    idx, rows = pick(data, "所需调蓄容积（m³）", "设计年径流控制率（%）")
    require(
        rows[0]
        == [
            "汇水分区",
            "面积（m2）",
            "综合雨量径流系数（φ）",
            "设计年径流控制率（%）",
            "设计降雨量（mm）",
            "所需调蓄容积（m³）",
        ]
    )
    require(2 <= len(rows) <= 102)
    zones = {}
    for row in rows[1:]:
        require(len(row) == 6 and row[0] not in zones and row[0] and len(row[0]) <= 80)
        zones[row[0]] = {
            "area_m2": number(row[1], positive=True),
            "coefficient": number(row[2], 1),
            "target_pct": pct(row[3]),
            "rain_mm": number(row[4], 5000),
            "required_m3": number(row[5]),
        }
    require(rows[-1][0] == "项目整体")
    overall = zones["项目整体"]
    if len(zones) > 1:
        zones.pop("项目整体")
        for key in ("area_m2", "required_m3"):
            require(abs(sum(x[key] for x in zones.values()) - overall[key]) <= 0.006 * (len(zones) + 1))
    return idx, overall, zones


def facilities(data, zones):
    idx, t = pick(data, "海绵设施类型", "调蓄容积(m³)")
    require(
        t[0][:5] == ["汇水分区", "海绵设施类型", "设施规模（㎡）", "有效调蓄深度/深度（m）", "SS去除率（%）"]
        and t[0][5:]
        in (["有效系数", "调蓄容积(m³)"], ["碎石层厚度（m）", "孔隙率", "有效系数", "调蓄容积(m³)"])
    )
    entries = []
    zone = ""
    sub = {}
    total = None
    start = 0
    for row in t[1:]:
        require(len(row) >= 2 and total is None)
        if len(row) == 2 and row[0] == "项目整体":
            require(not zone and len(zones) > 1)
            total = number(row[1])
        elif row[1] == "小计":
            require(zone in zones and zone not in sub and not row[0] and len(row) >= 3 and not any(row[2:-1]))
            sub[zone] = number(row[-1])
            require(
                abs(sum(x["storage_m3"] for x in entries[start:]) - sub[zone])
                <= 0.006 * (1 + len(entries) - start)
            )
            start = len(entries)
            zone = ""
        else:
            require(len(row) == len(t[0]) and row[1] and len(row[1]) <= 80)
            if row[0]:
                require(not zone and row[0] in zones and row[0] not in sub)
                zone = row[0]
            require(zone)
            # Treat the last column as the native quantity, without assuming the order of added layers.
            entries.append(
                {
                    "zone": list(zones).index(zone) + 1,
                    "type": row[1],
                    "area_m2": number(row[2]),
                    "depth_m": number(row[3]),
                    "removal_pct": pct(row[4]),
                    "storage_m3": number(row[-1]),
                }
            )
    require(not zone and entries and set(sub) == set(zones))
    if total is None:
        require(len(zones) == 1)
        total = sum(sub.values())
    require(abs(sum(sub.values()) - total) <= 0.006 * (1 + len(sub)))
    return idx, entries, sub, total


def flow_rates(data, zones, overall, storage, entries, warnings):
    poll_idx, rows = pick(data, "污染物去除率（%）", "年径流污染去除率（%）")
    require(
        rows[0]
        == [
            "汇水分区",
            "设施类型",
            "调蓄容积（m³）",
            "污染物去除率（%）",
            "总调蓄容积（m³）",
            "年径流总量控制率（%）",
            "年径流污染去除率（%）",
        ]
    )
    require(len(rows) == 1 + len(entries) and all(len(x) == 7 for x in rows) and rows[1][0] == "项目整体")
    require(number(rows[1][4]) == storage)
    a = sorted((x["type"], x["storage_m3"], x["removal_pct"]) for x in entries)
    b = sorted((x[1], number(x[2]), pct(x[3])) for x in rows[1:])
    require(a == b)
    control, removal = pct(rows[1][5]), pct(rows[1][6])
    idx, by_zone = pick(data, "面积权重", "场地年径流总量控制率(%)", optional=True)
    recalculated = None
    if by_zone:
        require(
            by_zone[0]
            == [
                "汇水分区",
                "面积（㎡）",
                "综合径流系数",
                "调蓄容积(m³)",
                "年径流总量控制率(%)",
                "面积权重",
                "场地年径流总量控制率(%)",
            ]
        )
        require(
            len(by_zone) == len(zones) + 1
            and all(len(x) == 7 for x in by_zone)
            and set(x[0] for x in by_zone[1:]) == set(zones)
        )
        weighted = 0
        for row in by_zone[1:]:
            zone = zones[row[0]]
            require(number(row[1]) == zone["area_m2"] and number(row[2], 1) == zone["coefficient"])
            zone["rate_pct"] = pct(row[4])
            zone["weight"] = number(row[5], 1)
            zone["control_table_m3"] = number(row[3])
            weighted += zone["rate_pct"] * zone["area_m2"]
        recalculated = rounded(weighted / overall["area_m2"])
        require(pct(unique([x[6] for x in by_zone[1:] if x[6]])) == control)
    else:
        require(len(zones) == 1)
        next(iter(zones.values()))["rate_pct"] = control
    factor = sum(a["storage_m3"] * a["removal_pct"] / 100 for a in entries)
    check = rounded(control * factor / storage) if storage else None
    if any("control_table_m3" in z and z["control_table_m3"] != z["storage_m3"] for z in zones.values()):
        warnings.append("分区控制率表与设施表列示的调蓄容积不同，分栏保留。")
    return [(control, idx or poll_idx, recalculated), (removal, poll_idx, check)], poll_idx


def ecological(data):
    output = []
    for keys in (
        ["下沉式绿地(㎡)", "绿地面积（㎡）", "下沉式绿地率（%）"],
        ["透水铺装面积(㎡)", "硬化地面总面积（㎡）", "透水铺装率（%）"],
        ["绿色屋面面积（㎡）", "屋面总面积（㎡）", "绿色屋顶率(%)"],
    ):
        idx, tab = pick(data, *keys)
        require(tab[0] == ["汇水分区", *keys])
        row = unique([x for x in tab[1:] if len(x) == 4 and x[0] == "项目整体"])
        part, whole = number(row[1]), number(row[2])
        require(part <= whole)
        output.append((pct(row[3]), idx, rounded(100 * part / whole) if whole else None))
    return output


def unit_volume(data, storage, entries, warnings):
    idx, t = pick(data, "单位硬化面积调蓄容积（m³/1000㎡）", "硬化面积（㎡）")
    require(
        t[0]
        == ["汇水分区", "设施类型", "调蓄容积（m³）", "硬化面积（㎡）", "单位硬化面积调蓄容积（m³/1000㎡）"]
    )
    row = unique([x for x in t[1:] if x and x[0] == "项目整体"])
    require(len(row) in (3, 5))
    area = number(row[-2], positive=True)
    value = number(row[-1])
    lines = [x for x in t[1:] if len(x) == 5]
    require(len(lines) == len(entries) and sorted(x[1] for x in lines) == sorted(x["type"] for x in entries))
    subtotal = rounded(sum(number(x[2]) for x in lines))
    if subtotal != storage:
        warnings.append(
            f"单位硬化表设施列合计 {subtotal:.2f} m³，调蓄设施表合计 {storage:.2f} m³，需核对口径。"
        )
    calculated = rounded(storage / area * 1000)
    if abs(calculated - value) > 0.010001:
        warnings.append("单位硬化面积调蓄容积与设施表合计复算差异超过 0.01。")
    return {
        "table": idx,
        "subtotal_m3": subtotal,
        "impervious_m2": area,
        "printed": value,
        "recomputed": calculated,
    }


def assessment(data, rates, ps, warnings):
    idx, t = pick(data, "上位规划", "方案设计")
    require(t[0] == ["序号", "指标类型", "指标名称", "上位规划", "方案设计"] and len(t) == 7)
    require(all(len(x) == 5 and x[0] == str(i) for i, x in enumerate(t[1:], 1)) and "重现期" in t[3][2])
    last, end = pick(data, "类型", "指标", "备注")
    if not t[3][3] or not t[3][4]:
        warnings.append("暴雨重现期有空项，保留空白。")
    period = {k: number(x) if x else None for k, x in zip(("target_y", "design_y"), t[3][3:])}
    prose = []
    for pattern in (r"实际控制率([0-9.]+)%", r"年径流污染削减率达到([0-9.]+)%"):
        matches = [pct(v) for line in ps for v in re.findall(pattern, line)]
        prose.append(unique(matches) if matches else None)
    result = []
    for j, (name, pos, (rate, src, check)) in enumerate(zip(ITEMS, (1, 2, 4, 5, 6), rates, strict=True)):
        row = t[pos]
        require(name in row[2])
        final = unique([x for x in end[1:] if len(x) == 4 and name in x[1]])
        target, design = pct(row[3]), pct(row[4])
        final_target, final_val = pct(final[2]), pct(final[3])
        delta = rounded(rate - design)
        if delta:
            warnings.append(f"{name}计算表 {rate:.2f}% 与汇总表 {design:.2f}% 不一致。")
        if final_val != design or final_target != target:
            warnings.append(f"{name}自评表与汇总表不一致。")
        if check is not None and abs(rate - check) > 0.010001:
            warnings.append(f"{name}计算表与显示精度复算相差超过 0.01 个百分点。")
        stated = prose[j] if j < 2 else None
        if stated is not None and stated != rate and stated != design:
            warnings.append(f"{name}正文与两张表均不一致。")
        result.append(
            {
                "name": name,
                "table": src,
                "detail_pct": rate,
                "summary_pct": design,
                "summary_target_pct": target,
                "delta_pp": delta,
                "check_pct": check,
                "self_pct": final_val,
                "self_target_pct": final_target,
                "body_pct": stated,
            }
        )
    return result, period, idx, last


def parse(data, ps, rec):
    overview = check_overview(ps, rec)
    existing = rec.get("report", {}).get("sponge_echo")
    if "overview_sha256" in rec or existing is not None:
        require(existing == overview, ECHO)
    warnings = []
    need_idx, overall, zones = areas(data)
    require(overview["area_m2"] == overall["area_m2"])
    facility_idx, entries, subs, storage = facilities(data, zones)
    for name, z in zones.items():
        z["storage_m3"] = subs[name]
        z["difference_m3"] = rounded(subs[name] - z["required_m3"])
    overall = dict(overall, storage_m3=storage, difference_m3=rounded(storage - overall["required_m3"]))
    flow, poll_idx = flow_rates(data, zones, overall, storage, entries, warnings)
    rates, period, summary_idx, final_idx = assessment(data, flow + ecological(data), ps, warnings)
    unit = unit_volume(data, storage, entries, warnings)
    region = re.fullmatch(r"[IVX]+区\(([0-9.]+)%≤α≤([0-9.]+)%\)", rec["settings"].get("zone", ""))
    limits = [pct(x) for x in region.groups()] if region else []
    if limits and not limits[0] <= overall["target_pct"] <= limits[1]:
        warnings.append("设计控制率目标在窗体所示分区范围之外，请复核原项目设置。")
    if rates[0]["summary_target_pct"] != overall["target_pct"]:
        warnings.append("汇总表与所需调蓄容积表的控制率目标不同。")
    return {
        "overview": overview,
        "overall": overall,
        "region_limits": limits,
        "areas": list(zones.values()),
        "facilities": entries,
        "indicators": rates,
        "unit_storage": unit,
        "period": period,
        "tables": {
            "required": need_idx,
            "facilities": facility_idx,
            "pollution": poll_idx,
            "summary": summary_idx,
            "final": final_idx,
        },
        "warnings": warnings,
        "disagreements": sum(x["delta_pp"] != 0 for x in rates),
    }


def review(rec):
    import bridge as b

    proof = rec.get("report", {})
    require(
        rec.get("module") == "SPON"
        and rec.get("state") == "exported"
        and rec.get("export_verified") is True
        and rec.get("calculate") is False
        and rec.get("simulation_verified") is False
        and rec.get("format") == "word"
        and rec.get("command") == "LJ_SC_HMZP"
        and "海绵专篇 / 生成专篇" in rec.get("steps", [])
        and proof.get("marker") == "海绵城市设计专篇",
        SOURCE,
    )
    file = Path(proof["path"])
    require(
        file.parent == b.BASE / "studies" / b.valid(rec["run"])
        and file.resolve() == file
        and file.suffix.lower() == ".docx"
        and file.is_file()
        and file.stat().st_size == proof["bytes"],
        SOURCE,
    )
    path = h.case_path("SPON", rec["drawing"])
    require(h.digest(path) == rec["drawing_sha256"], SOURCE)
    root = root_of(file, proof["sha256"])
    result = parse(tables(root), paragraphs(root), rec)
    return dict(
        module="SPON",
        state="sponge_checked",
        report_run=rec["run"],
        word_sha256=proof["sha256"],
        drawing_sha256=rec["drawing_sha256"],
        export_verified=True,
        simulation_verified=False,
        **result,
    )


def notice(result):
    x = result["overview"]
    info = f"本次提供 {len(x['provided'])} 项工程概况，填入 {len(x['filled'])} 项，核对正文 {len(x['confirmed'])} 项。"
    return info + "只核对已有原生专篇，未重新模拟或判定达标。" + "".join(result["warnings"])
