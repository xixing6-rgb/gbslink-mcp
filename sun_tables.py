"""Read-only SUN table evidence. Values from the DWG, never an assumed new simulation."""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from zipfile import ZipFile

import handoff as h

ORDER = ("shade", "window", "units")
HEADS = {"shade": "被遮挡建筑", "window": "日照时数", "units": "楼号"}
NAMES = ("遮挡关系表", "窗照分析表", "建筑统计表")
COLUMNS = ["楼号", "层数", "户数/层", "总户数", "达标户数", "不达标户数", "达标率"]
BANDS = ("≥3小时", "2~3小时", "1~2小时", "不足1小时", "不满足要求")
BAD = "需要同一工作图内完整且唯一的遮挡关系表、窗照分析表和建筑统计表"
COUNTS = "日照分栋、时数分档或原始合计不一致"
WORD = "日照报告的名称、户数或遮挡关系与 CAD 原表不符"
SOURCE = "日照工作图、表格快照、选择回执或原始报告已改变"
LIMIT = 8_200_000
TRACE = "未核实日照命令三次实际选中的表格编号"
NOTE = "来自工作图既有日照表，未重算。核对原图和报告后再用于项目评价。"


def require(ok, why=BAD):
    if not ok:
        raise ValueError(why)


def compact(value):
    return "".join(unicodedata.normalize("NFKC", value).split())


def value(s):
    require(bool(re.fullmatch(r"0|[1-9][0-9]{0,6}", s)), COUNTS)
    return int(s)


def percentage(n, total, precision=1):
    require(total > 0 and 0 <= n <= total, COUNTS)
    return float((Decimal(n * 100) / total).quantize(Decimal(1).scaleb(-precision), rounding=ROUND_HALF_UP))


def decode(raw):
    require(0 < len(raw) <= LIMIT)
    try:
        lines = raw.decode("ascii").splitlines()
        require(1 < len(lines) < 40000 and lines[0] == "GBSSUN1")
        result = {}
        handles = set()
        current = None
        for line in lines[1:]:
            args = line.split("\t")
            if args[0] == "S":
                require(
                    len(args) == 6
                    and len(result) < 3
                    and re.fullmatch(r"[A-F0-9]{1,16}", args[1])
                    and args[1] not in handles
                )
                handles.add(args[1])
                require(all(re.fullmatch(r"-?[0-9]{1,11}\.[0-9]{4}", v) for v in args[2:]))
                x0, y0, x1, y1 = map(float, args[2:])
                require(x0 < x1 and y0 < y1)
                current = {"handle": args[1], "box": [x0, y0, x1, y1], "text": []}
                result[args[1]] = current
            else:
                require(args[0] == "T" and current and len(args) == 4 and len(args[3]) <= 6000)
                require(all(re.fullmatch(r"-?[0-9]{1,11}\.[0-9]{4}", v) for v in args[1:3]))
                text = base64.b64decode(args[3], validate=True).decode("utf8").strip()
                require(0 < len(text) <= 1024 and text.isprintable())
                current["text"].append(text)
        require(len(result) == 3)
        groups = {}
        for rec in result.values():
            cells = rec["text"]
            require(cells)
            if cells[:3] == ["遮挡关系表", "被遮挡建筑", "遮挡物建筑"]:
                key = "shade"
            elif cells[:5] == ["日照时数", "总户数", "比例", "栋号", "户数"]:
                key = "window"
            elif cells[1:8] == COLUMNS and cells[0].endswith("日照分析结果统计"):
                key = "units"
            else:
                raise ValueError(BAD)
            require(key not in groups)
            groups[key] = rec
        return groups
    except (UnicodeError, binascii.Error) as exc:
        raise ValueError(BAD) from exc


def read_units(cells):
    name = cells[0].removesuffix("日照分析结果统计").strip()
    require(0 < len(name) <= 80 and cells[-4] == "合计")
    rows = {}
    items = cells[8:-4]
    require(7 <= len(items) <= 6 * 400 + 1 and len(items) % 6 == 1)
    ratio = items.pop(6)
    for i in range(0, len(items), 6):
        label = items[i]
        require(re.fullmatch(r"[0-9]{1,5}#", label) and label not in rows)
        floors, units, total, passed, failed = map(value, items[i + 1 : i + 6])
        require(floors * units == total == passed + failed and total > 0, COUNTS)
        rows[label] = {
            "floors": floors,
            "per_floor": units,
            "units": total,
            "passed": passed,
            "failed": failed,
        }
    t, a, b = map(value, cells[-3:])
    require([t, a, b] == [sum(r[k] for r in rows.values()) for k in ("units", "passed", "failed")], COUNTS)
    pct = percentage(a, t)
    require(ratio in {f"{a}/{t}={pct:.1f}%", f"{a}/{t}={pct:g}%"}, COUNTS)
    return {
        "project": name,
        "buildings": rows,
        "units": t,
        "passed": a,
        "failed": b,
        "pass_percent": pct,
        "printed_ratio": ratio,
    }


def read_shade(cells, rows):
    require(len(cells) == 3 + len(rows) * 2)
    seen = set()
    for i in range(3, len(cells), 2):
        label = cells[i]
        require(label in rows and label not in seen)
        seen.add(label)
        names = compact(cells[i + 1]).split(",")
        require(
            len(names) == len(set(names))
            and label not in names
            and all(re.fullmatch(r"[\w][\w.()#-]{0,63}", v) for v in names)
        )
        rows[label]["shaded_by"] = names


def read_bands(cells, result):
    rows = result["buildings"]
    require(cells[-3:] == ["总计", str(result["units"]), "100%"], COUNTS)
    pos = 5
    bands = []
    for tag in BANDS:
        require(
            pos + 3 <= len(cells) - 3 and cells[pos] == tag and re.fullmatch(r"[0-9]{1,3}%", cells[pos + 2])
        )
        n = value(cells[pos + 1])
        printed = value(cells[pos + 2][:-1])
        pos += 3
        split = {}
        while pos < len(cells) - 3 and cells[pos] in rows:
            require(pos + 1 < len(cells) - 3 and cells[pos] not in split)
            split[cells[pos]] = value(cells[pos + 1])
            pos += 2
        require(n == sum(split.values()) and printed <= 100, COUNTS)
        pct = percentage(n, result["units"], 2)
        bands.append(
            {
                "label": tag,
                "units": n,
                "printed_percent": printed,
                "percent": pct,
                "review_percent": percentage(n, result["units"], 0) != printed,
            }
        )
        for label, row in rows.items():
            row.setdefault("bins", []).append(split.get(label, 0))
    require(pos == len(cells) - 3)
    for row in rows.values():
        d = row["bins"]
        require(row["passed"] == d[0] and row["failed"] == d[4] == sum(d[1:4]), COUNTS)
    result["bands"] = bands
    result["review_percent"] = [d["label"] for d in bands if d["review_percent"]]


def parse(raw):
    tables = decode(raw)
    result = read_units(tables["units"]["text"])
    read_shade(tables["shade"]["text"], result["buildings"])
    read_bands(tables["window"]["text"], result)
    result["sheets"] = {
        k: {"handle": t["handle"], "box": t["box"], "texts": len(t["text"])} for k, t in tables.items()
    }
    result["snapshot_sha256"] = hashlib.sha256(raw).hexdigest()
    return result


def read_file(file):
    require(file.is_file() and file.resolve() == file and 0 < file.stat().st_size <= LIMIT, SOURCE)
    return parse(file.read_bytes())


def table_path(path, rec):
    name = rec["sun_snapshot"]
    require(
        isinstance(name, str)
        and re.fullmatch(re.escape(path.stem) + r"\.sun-tables-[0-9a-f]{32}\.txt", name),
        SOURCE,
    )
    return path.parent / name


def events(sheets):
    lines = ["BEGIN"]
    for key in ORDER:
        code = sheets[key]["handle"]
        lines.extend(["ASK\t" + key, "ADD\t" + code, "TAKE\t" + code])
    return lines + ["END"]


def trace(path, sheets, *, complete=False):
    expected = events(sheets)
    require(path.is_file() and path.resolve() == path and 0 < path.stat().st_size <= 2048, TRACE)
    raw = path.read_bytes()
    try:
        lines = raw.decode("ascii").splitlines()
    except UnicodeError as e:
        raise ValueError(TRACE) from e
    require(lines and len(lines) <= len(expected), TRACE)
    for i, line in enumerate(lines):
        # ZWCAD OEM may not provide a caption on this API. The caller additionally
        # checks the active command, CAD prompt, object class, title and both handles.
        require(line == expected[i] or (line == "ASK\tunknown" and expected[i].startswith("ASK\t")), TRACE)
    if complete:
        require(len(lines) == len(expected), TRACE)
    return len(lines), hashlib.sha256(raw).hexdigest()


def issues(text):
    text = compact(text)
    warnings = []
    if "分析软件:日照分析Sun2020" in text:
        warnings.append("报告正文写有 Sun2020，请核对原生模板和实际版本。")
    if "分析标准:城市名称:" in text:
        warnings.append("正文中的分析标准留空。")
    if "城市名称:经度:" in text:
        warnings.append("正文中的城市名称留空，请同时核对经纬度。")
    if "日照情况:9.2" in text or text.endswith("日照情况:"):
        warnings.append("末尾的日照分析结论存在空项，需按实际项目复核填写。")
    return warnings


def compare_word(word, summary):
    import native_excel
    from carbon_report import _tables
    from report_source import xml_part

    native_excel.office_zip(word)
    with ZipFile(word) as pack:
        body = xml_part(pack, "word/document.xml", 32_000_000)
    tables = _tables(body)
    text = "".join(v.text or "" for v in body.iter() if v.tag.endswith("}t"))
    project = compact(summary["project"])
    require(
        tables
        and tables[0][0] == ["项目名称:", project + "(章)"]
        and project + "日照分析结果统计" in compact(text),
        WORD,
    )

    def table(head):
        candidates = [t[1:] for t in tables if t and t[0] == head]
        require(len(candidates) == 1, WORD)
        return candidates[0]

    units = table(COLUMNS + [""])
    shade = table(["被遮挡建筑", "遮挡物建筑"])
    buildings = summary["buildings"]
    require(len(units) == len(buildings) + 2 and len(shade) == len(buildings), WORD)
    totals = [str(summary[k]) for k in ("units", "passed", "failed")]
    require(units[-2] == ["合计", "", "", *totals, "", ""] and units[-1] == [""] * 8, WORD)
    linked = {}
    for row in shade:
        require(len(row) == 2 and row[0] not in linked, WORD)
        linked[row[0]] = compact(row[1]).split(",")
    for i, (key, row) in enumerate(buildings.items()):
        counts = [str(row[k]) for k in ("floors", "per_floor", "units", "passed", "failed")]
        require(
            units[i] == [key, *counts, summary["printed_ratio"] if i == 0 else "", ""]
            and linked.get(key) == row["shaded_by"],
            WORD,
        )
    return {
        "tables": len(tables),
        "rows_checked": len(buildings),
        "shade_links": sum(map(len, linked.values())),
        "warnings": issues(text),
    }


def confirm(path, rec, evidence):
    source = table_path(path, rec)
    word = Path(evidence["path"])
    require(h.digest(path) == rec["drawing_sha256"] and h.digest(word) == evidence["sha256"], SOURCE)
    result = read_file(source)
    require(result == rec["sun_summary"] and rec["cover_accepted"] is True, SOURCE)
    _, digest = trace(source.with_suffix(".evt"), result["sheets"], complete=True)
    require(digest == rec["sun_trace_sha256"], TRACE)
    matched = compare_word(word, result)
    require(h.digest(word) == evidence["sha256"] and h.digest(source) == result["snapshot_sha256"], SOURCE)
    if "sun_word" in evidence:
        require(matched == evidence["sun_word"], WORD)
    evidence.update(sun_word=matched, sun_totals_checked=True)
    return result
