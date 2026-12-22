"""Read GBSSUNCSV as evidence. Repeated sweeps are structural candidates, never invented time periods."""

from __future__ import annotations

import csv
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
import hashlib
import io
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import bridge as b
import handoff as h

COLUMNS = ("handle", "x_mm", "y_mm", "z_mm", "label", "aci")
LIMIT_BYTES = 32_000_000
LIMIT_ROWS = 250_000
LIMIT_GROUPS = 12
LABEL = re.compile(r"[0-9]{1,2}(?:[.:][0-9]{1,5})?\+?")
POSITION = re.compile(r"-?[0-9]{1,12}(?:\.[0-9]{1,4})?")
HANDLES = re.compile(r"[0-9A-Fa-f]{1,16}")


@dataclass(frozen=True, slots=True)
class Mark:
    raw: tuple[str, ...]
    handle: int
    x: int
    y: int
    z: int

    @property
    def xy(self):
        return self.x, self.y

    @property
    def tag(self):
        return self.raw[4]


def mark(row):
    if len(row) != len(COLUMNS) or not HANDLES.fullmatch(row[0]) or not int(row[0], 16):
        raise ValueError("日照标注行的列数或对象句柄无效")
    if not all(POSITION.fullmatch(v) for v in row[1:4]):
        raise ValueError("要求 GBSSUNCSV 导出的毫米坐标，最多四位小数")
    if not LABEL.fullmatch(row[4]):
        raise ValueError("存在不支持的日照标注")
    if not re.fullmatch(r"-?[0-9]{1,3}", row[5]) or not -256 <= int(row[5]) <= 256:
        raise ValueError("无效的图元颜色编号")
    # GBSSUNCSV uses F4. Keep all four places until rendering, including large CAD offsets.
    return Mark(tuple(row), int(row[0], 16), *(int(Decimal(v) * 10000) for v in row[1:4]))


@dataclass
class Source:
    raw: bytes
    sha: str
    rows: list[Mark]
    size: int
    repeats: int
    multiple_labels: int
    problem: str

    @property
    def total(self):
        return 0 if self.problem else len(self.rows) // self.size

    def group(self, index):
        if self.problem:
            raise ValueError(self.problem)
        if type(index) is not int or not 1 <= index <= self.total:
            raise ValueError("标注组号应从 1 开始，且不得超出已核对的组数")
        return self.rows[(index - 1) * self.size : index * self.size]

    def choice(self, group, expected_sha):
        if type(group) is not int or group < 0:
            raise ValueError("标注组号应为非负整数")
        if expected_sha and expected_sha != self.sha:
            raise ValueError("标注源文件摘要不匹配，请重新核对导出表")
        if group:
            if expected_sha != self.sha:
                raise ValueError("指定组号时应同时提供完整源表的 SHA-256")
            self.group(group)
            return group
        return 1 if self.total == 1 else None


def load(path: Path, expected_sha=""):
    if path.resolve() != path or not path.is_file() or not 0 < path.stat().st_size <= LIMIT_BYTES:
        raise ValueError("日照标注导出表路径或大小异常")
    with path.open("rb") as f:
        raw = f.read(LIMIT_BYTES + 1)
    sha = hashlib.sha256(raw).hexdigest()
    if len(raw) > LIMIT_BYTES or expected_sha and expected_sha != sha:
        raise ValueError("导出表已改变或超过大小限制")
    stream = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    if tuple(next(stream, ())) != COLUMNS:
        raise ValueError("请提供未改动的 GBSSUNCSV 导出表头")
    rows = []
    handles = set()
    counts = Counter()
    first = {}
    changed = set()
    for row in stream:
        if len(rows) >= LIMIT_ROWS:
            raise ValueError("单次最多 250,000 条标注")
        item = mark(row)
        if item.handle in handles:
            raise ValueError("图元句柄重复，无法核对来源")
        handles.add(item.handle)
        rows.append(item)
        counts[item.xy] += 1
        if first.setdefault(item.xy, item.tag) != item.tag:
            changed.add(item.xy)
    if not rows:
        raise ValueError("没有日照标注")
    n = len(counts)
    repeats = sum(v > 1 for v in counts.values())
    problem = ""
    if any(p.z != rows[0].z for p in rows):
        problem = "文字中心有多个 Z 值，请分层导出"
    elif repeats:
        if n < 2 or len(set(counts.values())) != 1:
            problem = "仅有局部重叠或重复次数不一致，请使用独立工作图重新导出"
        elif len(rows) // n > LIMIT_GROUPS:
            problem = f"同一平面候选组超过 {LIMIT_GROUPS} 组，请拆分工作图"
        elif any(a.handle >= z.handle for a, z in zip(rows, rows[1:])):
            problem = "重复图层的句柄顺序不连续递增，无法区分各组"
        elif len({r.xy for r in rows[:n]}) != n or any(p.xy != rows[i % n].xy for i, p in enumerate(rows)):
            problem = "各组平面坐标或导出次序不完全一致，拒绝推测分组"
    return Source(raw, sha, rows, n, repeats, len(changed), problem)


def tag_key(value):
    # Conventional display order only. Colon labels are never added, averaged or converted to hours.
    stem = value.rstrip("+")
    return int(re.split(r"[.:]", stem)[0]), stem, value.endswith("+")


def describe(src, choice):
    result = dict(
        state="ambiguous_grid"
        if src.problem
        else ("single_grid" if src.total == 1 else ("group_selected" if choice else "repeated_grids")),
        sha256=src.sha,
        total_labels=len(src.rows),
        distinct_positions=src.size,
        repeated_positions=src.repeats,
        disagreement_count=src.multiple_labels,
        group_count=src.total,
        selected_group=choice,
        native_verified=False,
        simulation_verified=False,
        groups=[],
        note=src.problem
        or "取文字外包框中心。组号仅指源表中的排列顺序，不能推断工况、计算时刻或优先级。保留原标记，不折算小时数或达标率。",
    )
    first = {}
    base = None
    for i in range(1, src.total + 1):
        block = src.group(i)
        tags = tuple(p.tag for p in block)
        if base is None:
            base = tags
        counts = Counter(tags)
        group = dict(
            group=i,
            first_handle=block[0].raw[0],
            last_handle=block[-1].raw[0],
            source_data_rows=[(i - 1) * src.size + 1, i * src.size],
            samples=src.size,
            same_labels_as=first.get(tags),
            different_from_first=sum(l != r for l, r in zip(tags, base)),
            counts={k: counts[k] for k in sorted(counts, key=tag_key)},
        )
        first.setdefault(tags, i)
        result["groups"].append(group)
        if i == choice:
            result.update(samples=src.size, counts=group["counts"])
    return result


def tables(folder, src, choice, info):
    original = folder / "labels.csv"
    original.write_bytes(src.raw)
    if src.problem:
        return [original]
    filenames = [original]
    multi = src.total > 1
    if multi:
        for i in range(1, src.total + 1):
            name = folder / f"grid_{i:02d}.csv"
            with name.open("x", encoding="utf-8-sig", newline="") as stream:
                w = csv.writer(stream)
                w.writerow(COLUMNS)
                w.writerows(item.raw for item in src.group(i))
            filenames.append(name)
        diff = folder / "positions.csv"
        with diff.open("x", encoding="utf-8-sig", newline="") as stream:
            w = csv.writer(stream)
            w.writerow(
                [
                    "x_mm",
                    "y_mm",
                    "z_mm",
                    "distinct_labels",
                    *[k for i in range(1, src.total + 1) for k in (f"handle_{i:02d}", f"label_{i:02d}")],
                ]
            )
            for matches in zip(*(src.group(i) for i in range(1, src.total + 1))):
                w.writerow(
                    [
                        *matches[0].raw[1:4],
                        len({p.tag for p in matches}),
                        *[v for p in matches for v in (p.raw[0], p.tag)],
                    ]
                )
        filenames.append(diff)
    frequency = folder / "counts.csv"
    with frequency.open("x", encoding="utf-8-sig", newline="") as stream:
        w = csv.writer(stream)
        w.writerow([*(() if choice else ("group",)), "label", "count", "share_percent"])
        for block in info["groups"]:
            if choice and block["group"] != choice:
                continue
            for name, count in block["counts"].items():
                w.writerow(
                    [*(() if choice else (block["group"],)), name, count, round(100 * count / src.size, 3)]
                )
    filenames.append(frequency)
    return filenames


def export(path, out, group=0, sha256="", drawing=None):
    if out.resolve() != out or out.exists():
        raise ValueError("输出目录异常或已存在")
    drawing_sha = h.digest(drawing) if drawing else None
    src = load(path, sha256)
    chosen = src.choice(group, sha256)
    info = describe(src, chosen)
    if drawing_sha:
        info["drawing_sha256"] = drawing_sha
    out.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=out.parent, prefix=".sun-") as tmp:
        pending = Path(tmp) / "records"
        pending.mkdir()
        generated = tables(pending, src, chosen, info)
        if not src.problem:
            from sun_board import render

            files = render(pending, src, chosen, info)
            generated.extend(files)
            info["table"] = str(out / "counts.csv")
            for ext in ("png", "svg"):
                pages = [str(out / p.name) for p in files if p.suffix == "." + ext]
                if pages:
                    info[ext] = pages[0]
                    info[ext + "_pages"] = pages
        info.update(
            outputs=[dict(file=str(out / f.name), sha256=h.digest(f)) for f in generated],
            summary=str(out / "result.json"),
            export_id=out.name,
        )
        b.save(pending / "result.json", info)
        if (
            path.resolve() != path
            or h.digest(path) != src.sha
            or (drawing and (drawing.resolve() != drawing or h.digest(drawing) != drawing_sha))
        ):
            raise ValueError("制图期间图纸或源表发生变化")
        if out.resolve() != out or out.exists() or pending.resolve() != pending:
            raise ValueError("导出路径已改变")
        pending.rename(out)
    return info
