"""Parse the SEDU 2025 fixed fine-grid profile and compare against its own report.
Only along-line points contribute to the 1.5 m building table. Never score the model.
"""

from __future__ import annotations

import re
import zipfile
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

import handoff as h

PLAN, FACE, LINE, SECTION, MAXIMA = (
    "平面网格点",
    "建筑物立面点",
    "建筑物沿线点",
    "垂向网格点",
    "建筑物噪声极值点",
)
KINDS = (PLAN, FACE, LINE, SECTION)
REPORT_PICS = {
    f"{view}_{period}": f"场地噪声{caption}图（{time}）.bmp"
    for view, caption in (("plan", "平面"), ("3d", "三维"))
    for period, time in (("day", "昼间"), ("night", "夜间"))
}
MAX_XML = 25_000_000
EXPECT = "计算范围应与原生对话框的万平方米显示值一致，noise_area_m2 须为 100 至 9999900 的整百平方米"


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def area_input(value):
    check(type(value) is int and 100 <= value <= 9_999_900 and value % 100 == 0, EXPECT)
    return value


def round_to(value, units=1):
    return int((Decimal(str(value)) / units).quantize(Decimal(1), rounding=ROUND_HALF_UP)) * units


def source_files(path):
    folder = path.with_suffix("")
    report = folder / "ReportPics"
    return {
        "points": folder / "colormap.xml",
        "settings": report / "计算参数.txt",
        **{key: report / name for key, name in REPORT_PICS.items()},
        "day": path.parent / "Noise-day.bmp",
        "night": path.parent / "Noise-night.bmp",
    }


def require_empty(path):
    parent = path.with_suffix("")
    check(
        parent.resolve() == parent and (not parent.exists() or parent.is_dir() and not any(parent.iterdir())),
        "声环境计算要求独立副本，图纸同名目录必须为空",
    )
    for item in source_files(path).values():
        check(item.resolve() == item and not item.exists(), "声环境已有原图或路径异常，不覆盖")


def one(group, tag):
    nodes = group.findall(tag)
    check(len(nodes) == 1, "声环境数据字段缺失或重复")
    return nodes[0]


def number(text):
    check(
        isinstance(text, str) and re.fullmatch(r"-?[0-9]{1,10}(?:\.[0-9]{1,7})?", text),
        "声环境数值缺失或格式错误",
    )
    return float(text)


def values(node, n=5):
    raw = (node.text or "").strip().split(",")
    check(len(raw) == n and not len(node), "声环境点列数不符")
    return tuple(number(x) for x in raw)


def count(group, field, items):
    n = one(group, field).text or ""
    check(re.fullmatch(r"[1-9][0-9]{0,5}", n) and int(n) == len(items), "声环境原生点数与记录不符")


def parse(raw):
    check(0 < len(raw) <= MAX_XML, "声环境原生 XML 为空或过大")
    try:
        text = raw.decode("gb18030" if b"GB2312" in raw[:100].upper() else "utf-8-sig")
        root = ET.fromstring(text, forbid_dtd=True)
    except (UnicodeError, DefusedXmlException, ET.ParseError, LookupError) as exc:
        raise ValueError("声环境原生 XML 无效") from exc
    keys = {"粗算", "平移基点", "计算区域", *KINDS, MAXIMA}
    check(
        root.tag == "室外噪声彩图数据"
        and one(root, "粗算").text == "0"
        and not root.attrib
        and not (root.text or "").strip(),
        "仅支持 SEDU 室外噪声精算结果",
    )
    check(set(item.tag for item in root) == keys and len(root) <= 12000, "声环境结果类型不完整或超限")
    check(
        all(
            not item.attrib
            and not (item.tail or "").strip()
            and (not len(item) or not (item.text or "").strip())
            for item in root.iter()
        ),
        "声环境原始数据含额外字段",
    )
    base = one(root, "平移基点")
    check(len(base) == 1, "声环境平移基点不唯一")
    origin = values(one(base, "点坐标"), 3)
    area = one(root, "计算区域")
    corners = [values(v, 3) for v in area.findall("点坐标")]
    count(area, "顶点数", corners)
    xs, ys, zs = [sorted(set(col)) for col in zip(*corners)]
    check(
        len(corners) == len(set(corners)) == 4
        and len(area) == 5
        and len(xs) == len(ys) == 2
        and zs == [0]
        and all(a[0] == b[0] or a[1] == b[1] for a, b in zip(corners, corners[1:] + corners[:1])),
        "当前仅核验矩形声环境计算区域",
    )
    size = round((xs[1] - xs[0]) * (ys[1] - ys[0]), 6)
    groups = {tag: [] for tag in KINDS}

    def point(v):
        row = values(v)
        check(all(-50 <= a <= 220 for a in row[3:]), "噪声结果包含无效点")
        return row

    for group in root:
        tag = group.tag
        if tag not in KINDS:
            continue
        items = [point(v) for v in group.findall("点值")]
        count(group, "点数", items)
        extra = 0
        if tag == FACE:
            contour = [values(v) for v in group.findall("轮廓点")]
            count(group, "轮廓点数", contour)
            extra = len(contour) + 1
        check(len(group) == len(items) + 1 + extra, "声环境分组含未知字段")
        if tag in (LINE, PLAN):
            check(all(p[2] == 1.5 for p in items), "仅支持距地 1.5 米的平面和沿线结果")
        if tag == PLAN:
            check(
                all(xs[0] <= p[0] <= xs[1] and ys[0] <= p[1] <= ys[1] for p in items)
                and len({p[:2] for p in items}) == len(items),
                "平面网格点重复或超出原生范围",
            )
        groups[tag].append(items)
    counts = {k: sum(map(len, v)) for k, v in groups.items()}
    check(len(groups[PLAN]) == 1 and sum(counts.values()) <= 300_000, "声环境网格重复或过大")
    extremes = one(root, MAXIMA)
    pairs = list(extremes)[1:]
    names = extremes.findall("名称")
    count(extremes, "点数", names)
    check(
        extremes[0].tag == "点数"
        and len(pairs) == 2 * len(names) == 2 * len(groups[LINE])
        and len(names) <= 4096,
        "参评楼栋数量不符",
    )
    buildings = {}
    for k in range(0, len(pairs), 2):
        item, pt = pairs[k : k + 2]
        name = item.text or ""
        check(
            item.tag == "名称"
            and not len(item)
            and pt.tag == "点值"
            and name not in buildings
            and re.fullmatch(r"[\w\u4e00-\u9fff][\w\u4e00-\u9fff.#\-()（）]{0,63}", name),
            "声环境参评楼名称无效或重复",
        )
        x, y, z, day, night = point(pt)
        check(z > 0, "声环境参评楼高度无效")
        buildings[name] = {"x": x, "y": y, "height_m": z, "day": day, "night": night}
    # XML does not identify the along-line series by name. Require BOTH spatial
    # containment and paired day/night maxima. Ambiguous matches fail closed.
    for index, series in enumerate(groups[LINE], 1):
        a, b, _, d, n = zip(*series)
        x0, y0, x1, y1 = min(a), min(b), max(a), max(b)
        maxima = max(d), max(n)
        candidates = [
            row
            for row in buildings.values()
            if x0 <= row["x"] <= x1 and y0 <= row["y"] <= y1 and (row["day"], row["night"]) == maxima
        ]
        check(len(candidates) == 1 and "group" not in candidates[0], "沿线点与参评楼的极值或坐标不匹配")
        candidates[0].update(group=index, points=len(series))
    plan = groups[PLAN][0]
    return {
        "area_m2": size,
        "bounds": [xs[0], ys[0], xs[1], ys[1]],
        "origin": list(origin),
        "counts": counts,
        "point_count": sum(counts.values()),
        "buildings": buildings,
        "plan_day": [min(p[3] for p in plan), max(p[3] for p in plan)],
        "plan_night": [min(p[4] for p in plan), max(p[4] for p in plan)],
    }, groups


def facade_groups(raw, summary, groups):
    """Attach facade points only for closed, non-shared SEDU wall rings with a unique matching building."""
    check(0 < len(raw) <= MAX_XML, "声环境原生 XML 为空或过大")
    text = raw.decode("gb18030" if b"GB2312" in raw[:100].upper() else "utf-8-sig")
    root = ET.fromstring(text, forbid_dtd=True)
    buildings = summary["buildings"]
    faces = root.findall(FACE)
    current = []
    vertices = []
    result = {}
    height = 0
    for idx, face in enumerate(faces, 1):
        edges = [values(v) for v in face.findall("轮廓点")]
        if len(edges) != 4:
            return {}
        a, b, c, d = edges
        if (
            not (a[2] == b[2] == 0 and c[2] == d[2] > 0 and c[:2] == b[:2] and d[:2] == a[:2])
            or a[:2] == b[:2]
            or (current and (a[:2] != vertices[-1] or c[2] != height))
        ):
            return {}
        height = c[2]
        current.append(idx)
        if not vertices:
            vertices.append(a[:2])
        vertices.append(b[:2])
        if vertices[0] != vertices[-1]:
            continue
        xs, ys = zip(*vertices)
        matched = [
            k
            for k, v in buildings.items()
            if v["height_m"] == height and min(xs) <= v["x"] <= max(xs) and min(ys) <= v["y"] <= max(ys)
        ]
        if (
            len(matched) != 1
            or matched[0] in result
            or len(set(vertices)) != len(current)
            or len(current) < 3
        ):
            return {}
        name = matched[0]
        block = [p for pos in current for p in groups[FACE][pos - 1]]
        levels = {p[2] for p in block}
        xy = {p[:2] for p in block}
        if (
            len({p[:3] for p in block}) != len(block)
            or len(levels) * len(xy) != len(block)
            or min(levels) < 0
            or max(levels) > height
            or not all(min(xs) - 1 <= x <= max(xs) + 1 and min(ys) - 1 <= y <= max(ys) + 1 for x, y in xy)
        ):
            return {}
        samples = {p[:2] for p in groups[LINE][buildings[name]["group"] - 1]}
        if not xy.intersection(samples):
            return {}
        result[name] = {
            "groups": current,
            "points": len(block),
            "levels": sorted(levels),
            "positions": len(xy),
            "day": max(v[3] for v in block),
            "night": max(v[4] for v in block),
        }
        current = []
        vertices = []
    return result if not current and len(result) == len(buildings) else {}


def check_image(path):
    from PIL import Image

    from artifact_tools import raster

    check(54 < path.stat().st_size <= 64_000_000 and path.resolve() == path, "噪声 BMP 超限或路径异常")
    size = raster(path, "BMP")
    with Image.open(path, formats=["BMP"]) as img:
        check(
            min(img.size) >= 180 and img.mode == "RGB" and any(lo < hi for lo, hi in img.getextrema()),
            "噪声 BMP 为空图或格式不明",
        )
    return [size["width"], size["height"]]


def read_sources(path, started, area_m2):
    files = source_files(path)
    hashes = {}
    shapes = {}
    for k, p in files.items():
        check(
            p.is_file() and p.resolve() == p and p.stat().st_mtime >= started - 2,
            "本次声环境原生文件不完整或日期异常",
        )
        size = p.stat().st_size
        check(size <= ({"settings": 65536, "points": MAX_XML}.get(k, 64_000_000)), "声环境输出过大")
        hashes[k] = h.digest(p)
        if k not in ("points", "settings"):
            shapes[k] = check_image(p)
    check(
        shapes["day"] == shapes["night"] and len(set(hashes.values())) == len(hashes),
        "昼夜图片大小不对应或原生文件重复",
    )
    text = "".join(files["settings"].read_bytes().decode("gb18030").split())
    phrases = (
        "平面网格间距：20×20米",
        "平面网格离地高度：1.5米",
        "立面网格间距：3×3米",
        "取距离建筑物底标高1.5米沿线点",
    )
    check(all(text.count(v) == 1 for v in phrases), "原生声环境计算参数与支持的精算工况不符")
    summary, groups = parse(files["points"].read_bytes())
    check(round_to(summary["area_m2"], 100) == area_input(area_m2), "声环境矩形范围与已确认范围不符")
    check(all(hashes[k] == h.digest(f) for k, f in files.items()), "复核期间声环境原件已变动")
    summary.update(image_sizes=shapes)
    return hashes, summary, groups


def match_tables(tables, buildings):
    def unique(head):
        tables_found = [t for t in tables if t and t[0] == head]
        check(len(tables_found) == 1, "噪声报告的楼栋、极值或统计表不唯一")
        return tables_found[0][1:]

    heights = unique(["名称", "建筑高度(米)", "底标高(米)"])
    limits = ["2类噪声限值", "3类噪声限值", "得分情况"]
    pairs = unique(["建筑名称", "时段", "1.5米高度噪声最大值", *limits])
    stat = unique(["时段", "噪声最大值", *limits])
    check(
        len(buildings) == len(heights)
        and len(pairs) == len(heights) * 2
        and len(stat) == 2
        and all(len(x) == 3 for x in heights)
        and {x[0] for x in heights} == set(buildings),
        "噪声报告参评数量不符",
    )
    for name, level, base in heights:
        check(number(base) == 0 and number(level) == buildings[name]["height_m"], "参评楼高度或底标高不符")
    checked = {}
    for d, n in zip(pairs[::2], pairs[1::2]):
        check(
            len(d) == len(n) == 6
            and d[0] not in checked
            and d[0] in buildings
            and n[0] == ""
            and d[1] == "昼间"
            and n[1] == "夜间"
            and re.fullmatch("[0-9]{1,2}", d[5])
            and n[5] == "",
            "声环境报告时段或楼栋不符",
        )
        name = d[0]
        for i, (kind, row) in enumerate((("day", d), ("night", n))):
            check(
                len(stat[i]) == 5
                and row[1] == stat[i][0]
                and row[3:5] == stat[i][2:4]
                and all(re.fullmatch("[0-9]{1,3}", v) for v in row[3:5])
                and str(round_to(buildings[name][kind])) == row[2],
                "报告与原生 1.5 米沿线点或限值列不符",
            )
        checked[name] = {"day": int(d[2]), "night": int(n[2]), "score": int(d[5])}
    for i, k in enumerate(("day", "night")):
        check(str(max(x[k] for x in checked.values())) == stat[i][1], "噪声总表与分楼昼夜值不一致")
    check(re.fullmatch(r"[0-9]{1,2}分", stat[0][4]) and stat[1][4] == "", "无法核对报告中的得分格式")
    return {
        "reported_buildings": checked,
        "reported_score": stat[0][4],
        "reported_max": [int(row[1]) for row in stat],
    }


VECTORS = {
    "model": "模型平面图.wmf",
    "line_day": "沿线声压（昼间）.wmf",
    "line_night": "沿线声压（夜间）.wmf",
}


def vector_files(path):
    return {k: path.with_suffix("") / "ReportPics" / name for k, name in VECTORS.items()}


def check_vector(raw):
    """Accept only observed placeable polyline/polygon diagrams. Never render a WMF here."""
    import struct

    check(46 <= len(raw) <= 16_000_000 and raw[:4] == b"\xd7\xcd\xc6\x9a", "声环境 WMF 格式不符")
    checksum = 0
    for n in struct.unpack_from("<11H", raw):
        checksum ^= n
    check(checksum == 0, "声环境 WMF 图头校验失败")
    tp, head, ver, words, objects, longest, reserved = struct.unpack_from("<HHHIHIH", raw, 22)
    check(
        (tp, head, ver, reserved) == (1, 9, 768, 0) and 22 + 2 * words == len(raw) and 0 < objects < 4096,
        "声环境 WMF 长度或版本不符",
    )
    pos, count_ops, max_len, lines = 40, 0, 0, 0
    sizes = {0: 3, 0x103: 4, 0x104: 5, 0x20B: 5, 0x20C: 5, 0x12D: 4, 0x1F0: 4, 0x2FA: 8, 0x2FC: 7}
    while pos + 6 <= len(raw) and count_ops < 500_000:
        size, code = struct.unpack_from("<IH", raw, pos)
        check(3 <= size <= longest and pos + size * 2 <= len(raw), "声环境 WMF 记录长度不符")
        if code in (0x324, 0x325):
            check(
                size >= 6 and size == 4 + 2 * struct.unpack_from("<H", raw, pos + 6)[0],
                "声环境 WMF 折线数据不符",
            )
            lines += 1
        else:
            check(sizes.get(code) == size, "声环境 WMF 含未知绘图记录")
        pos += size * 2
        max_len = max(max_len, size)
        count_ops += 1
        if code == 0:
            check(pos == len(raw) and lines and max_len == longest, "声环境 WMF 尾部不符")
            return
    raise ValueError("声环境 WMF 无结束记录")


def verify_vectors(path, started, z, parts):
    media = {}
    for name in parts:
        if name.lower().endswith(".wmf") and 46 <= z.getinfo(name).file_size <= 16_000_000:
            raw = z.read(name)
            check_vector(raw)
            media[sha256(raw).hexdigest()] = name
    vectors = {}
    for key, p in vector_files(path).items():
        check(
            p.resolve() == p
            and p.is_file()
            and 46 <= p.stat().st_size <= 16_000_000
            and p.stat().st_mtime >= started - 2,
            "本次声环境原生矢量图不完整",
        )
        digest = h.digest(p)
        check(digest in media, "声环境 Word 未引用本次原生矢量图")
        vectors[key] = {"sha256": digest, "part": media[digest]}
    check(len({d["part"] for d in vectors.values()}) == len(VECTORS), "声环境矢量图重复")
    return vectors


def confirm_report(path, rec, evidence):
    from pathlib import Path

    import native_excel
    from carbon_report import _tables
    from report_images import _references
    from report_source import xml_part

    word = Path(evidence["path"])
    check(
        h.digest(path) == rec["drawing_sha256"] and h.digest(word) == evidence["sha256"],
        "声环境图纸或报告已变更",
    )
    hashes, summary, groups = read_sources(path, rec["noise_started"], rec["noise_area_m2"])
    import noise_input

    noise_input.compare(rec["noise_input"], summary)
    check(hashes == rec["noise_sources"] and summary == rec["noise_summary"], "声环境原生文件已变更")
    native_excel.office_zip(word)
    with zipfile.ZipFile(word) as z:
        body = xml_part(z, "word/document.xml", 32_000_000)
        matched = match_tables(_tables(body), summary["buildings"])
        parts, _ = _references(z)
        matched["vectors"] = verify_vectors(path, rec["noise_started"], z, parts)
        media = {
            sha256(z.read(k)).hexdigest(): k
            for k in parts
            if k.lower().endswith(".bmp") and z.getinfo(k).file_size <= 40_000_000
        }
        check(all(hashes[k] in media for k in REPORT_PICS), "声环境 Word 正文未引用本次四张原生彩图")
        matched["body_parts"] = {k: media[hashes[k]] for k in REPORT_PICS}
    check(h.digest(word) == evidence["sha256"], "声环境 Word 在复核期间发生变化")
    if "noise_word" in evidence:
        check(evidence["noise_word"] == matched, "声环境原文稿回执已改变")
    evidence.update(noise_word=matched, noise_totals_checked=True)
    return summary, groups
