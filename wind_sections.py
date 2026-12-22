"""Horizontal sections of verified VENT recovery fields in their solver coordinate frame.

Each cut cell is constant. Intersect cell edges at the requested plane and stitch actual
segments by vertex IDs. Reject open contours and ambiguous faces instead of filling gaps.
"""

from __future__ import annotations
import csv
from collections import defaultdict
import hashlib
import math
import re

import numpy as np
import vent_native as vent

CLASSES = {
    "points": "vectorField",
    "faces": "faceList",
    "owner": "labelList",
    "neighbour": "labelList",
    "U": "volVectorField",
    "p": "volScalarField",
}
DIMENSIONS = {"U": [0, 1, -1, 0, 0, 0, 0], "p": [0, 2, -2, 0, 0, 0, 0]}


def block(path, sha):
    if path.resolve() != path or not 0 < path.stat().st_size <= 96 * 1024**2:
        raise ValueError("截面输入文件路径异常或超过 96 MiB")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError("计算截面前网格或场文件已变动")
    data = data.replace(b"\r", b"")
    key = path.name
    head, sep, rest = data.partition(b"\n(\n")
    if not sep or len(head) > 32000:
        raise ValueError("无效的 OpenFOAM ASCII 列表")
    for prop, name in (("format", "ascii"), ("object", key), ("class", CLASSES[key])):
        if not re.search(rb"(?m)^\s*" + prop.encode() + rb"\s+" + name.encode() + rb"\s*;", head):
            raise ValueError("网格或场文件类型不匹配")
    if key in DIMENSIONS:
        match = re.search(rb"(?m)^\s*dimensions\s+\[([0-9 \t-]+)\];", head)
        expected = b"vector" if key == "U" else b"scalar"
        if (
            not match
            or list(map(int, match[1].split())) != DIMENSIONS[key]
            or not re.search(rb"(?m)^\s*internalField\s+nonuniform\s+List<" + expected + rb">", head)
        ):
            raise ValueError("场文件量纲或数据布局不符")
    n = int(head.rsplit(b"\n", 1)[-1])
    rows, end, _ = rest.partition(b"\n)\n")
    if not end or not 0 < n <= 3000000 or rows.count(b"\n") + 1 != n:
        raise ValueError("网格列表记录数异常或格式不适用")
    return n, rows


def load(path, sha):
    n, data = block(path, sha)
    key = path.name
    if key == "faces":
        sizes = np.fromiter((int(line.partition(b"(")[0]) for line in data.splitlines()), dtype=np.int64)
        if (sizes < 3).any() or (sizes > 512).any() or sizes.sum() > 16000000:
            raise ValueError("网格面顶点数超出处理范围")
        # Each line is N(id0 ... idN-1). The extra count token also checks per-face offsets.
        tokens = np.fromstring(data.replace(b"(", b" ").replace(b")", b" "), sep=" ", dtype=np.int64)
        starts = np.cumsum(sizes + 1) - sizes - 1
        if tokens.size != n + sizes.sum() or not np.array_equal(tokens[starts], sizes):
            raise ValueError("面索引记录不完整")
        ids = np.delete(tokens, starts)
        return sizes, ids
    numeric = key in ("points", "U", "p")
    width = 3 if key in ("points", "U") else 1
    if width == 3:
        data = data.replace(b"(", b" ").replace(b")", b" ")
    values = np.fromstring(data, sep=" ", dtype=float if numeric else np.int64)
    if values.size != n * width or not np.isfinite(values).all():
        raise ValueError("场或网格数据缺失或非有限数")
    return values.reshape(n, 3) if width == 3 else values


def edges(points, sizes, vertices, owner, neighbour, height):
    if (
        len(sizes) != len(owner)
        or len(neighbour) > len(owner)
        or sizes.sum() != len(vertices)
        or vertices.min() < 0
        or vertices.max() >= len(points)
        or np.any(owner[: len(neighbour)] == neighbour)
    ):
        raise ValueError("网格面连接关系异常")
    if not points[:, 2].min() < height < points[:, 2].max():
        raise ValueError("水平截面不在当前网格高度范围内")
    last = np.cumsum(sizes) - 1
    other = np.roll(vertices, -1)
    other[last] = vertices[last + 1 - sizes]
    below = points[:, 2] < height
    hits = np.flatnonzero(below[vertices] != below[other])
    if not 0 < len(hits) <= 2500000:
        raise ValueError("平面没有截交网格或交点数量过多")
    # Identical keys on adjacent faces make rounding independent of edge orientation.
    a = np.minimum(vertices[hits], other[hits])
    z = np.maximum(vertices[hits], other[hits])
    face = np.searchsorted(last, hits)
    unit = len(points)
    keys = a * unit + z
    for ids in (a, z):
        exact = points[ids, 2] == height
        keys[exact] = ids[exact] * (unit + 1)
    unique = np.unique(keys)
    lo, hi = np.divmod(unique, unit)
    xyz = points[lo].copy()
    mask = lo != hi
    delta = points[hi[mask]] - points[lo[mask]]
    xyz[mask] += delta * ((height - xyz[mask, 2]) / delta[:, 2])[:, None]
    if not np.isfinite(xyz).all():
        raise ValueError("网格截点异常")
    locations = {int(k): (float(x), float(y)) for k, (x, y, _) in zip(unique, xyz)}
    groups = defaultdict(list)
    for face_id, key in zip(face.tolist(), keys.tolist()):
        groups[face_id].append(key)
    segments = defaultdict(list)
    for f, cuts in groups.items():
        if len(cuts) % 2:
            raise ValueError("存在未配对网格边")
        distinct = set(cuts)
        if len(distinct) < 2:
            continue
        if len(distinct) != 2:
            raise ValueError("局部非凸面存在多重截交，暂不拼接")
        segment = tuple(sorted(distinct))
        segments[int(owner[f])].append(segment)
        if f < len(neighbour):
            segments[int(neighbour[f])].append(segment)
    return locations, segments


def polygon(lines, points):
    graph = defaultdict(set)
    for a, c in lines:
        graph[a].add(c)
        graph[c].add(a)
    if len(graph) < 3:
        return None
    if any(len(v) != 2 for v in graph.values()):
        raise ValueError("截交轮廓不闭合或有歧义")
    cur = min(graph)
    seen = set()
    order = []
    while cur not in seen:
        seen.add(cur)
        order.append(points[cur])
        valid = graph[cur] - seen
        if not valid:
            break
        cur = min(valid)
    if len(order) != len(graph) or min(graph) not in graph[cur]:
        raise ValueError("网格截交有多个轮廓，停止绘制")
    # Translation reduces loss of precision for large global coordinates.
    x0, y0 = order[0]
    points2 = [(x - x0, y - y0) for x, y in order]
    area = abs(math.fsum(x * v - y * u for (x, y), (u, v) in zip(points2, points2[1:] + points2[:1]))) / 2
    if not math.isfinite(area):
        raise ValueError("无效的截交面积")
    if area <= 1e-12:
        return None
    return order, area


def internal_neighbours(path, sha, face_count, neighbour):
    """VENT can pad the neighbour list with one -1 for every boundary face."""
    if path.resolve() != path or not 0 < path.stat().st_size <= 8 * 1024**2:
        raise ValueError("网格边界文件路径或大小异常")
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != sha:
        raise ValueError("网格边界已改变")
    starts = list(map(int, re.findall(rb"(?m)^[ \t]*startFace\s+(\d+)\s*;", raw)))
    counts = list(map(int, re.findall(rb"(?m)^[ \t]*nFaces\s+(\d+)\s*;", raw)))
    if not starts or len(starts) != len(counts):
        raise ValueError("网格边界片段缺失")
    first = starts[0]
    if [s + n for s, n in zip(starts, counts)] != starts[1:] + [face_count]:
        raise ValueError("边界面片不连续")
    if (
        len(neighbour) not in (first, face_count)
        or np.any(neighbour[first:] != -1)
        or np.any(neighbour[:first] < 0)
    ):
        raise ValueError("网格边界与邻接表不一致")
    return neighbour[:first]


def section(run, info, height):
    folder = vent.recovery_path(run, info["case"], info.get("iteration_cap", 0))
    expected = info["solver_files"]

    def fetch(rel):
        return load(folder / rel, expected[rel])

    iteration = info["iteration"]
    u = fetch(f"{iteration}/U")
    pressure = fetch(f"{iteration}/p")
    points = fetch("constant/polyMesh/points")
    owner = fetch("constant/polyMesh/owner")
    bname = "constant/polyMesh/boundary"
    neighbour = internal_neighbours(
        folder / bname, expected[bname], len(owner), fetch("constant/polyMesh/neighbour")
    )
    if (
        len(u) != len(pressure)
        or len(u) != info["cells"]
        or owner.min() < 0
        or max(owner.max(), neighbour.max(initial=-1)) != len(u) - 1
    ):
        raise ValueError("网格单元与场记录不符")
    sizes, vertices = fetch("constant/polyMesh/faces")
    coords, segments = edges(points, sizes, vertices, owner, neighbour, height)
    cells = []
    for idx, lines in sorted(segments.items()):
        poly = polygon(lines, coords)
        if poly is None:
            continue
        xy, area = poly
        values = tuple(map(float, u[idx]))
        cells.append((idx, xy, area, *values, math.hypot(*values), float(pressure[idx])))
    if not cells:
        raise ValueError("没有可绘制的有效截面")
    if (
        vent.evidence_hashes(
            folder,
            {"iteration": iteration, "velocity": info["field_velocity"], "pressure": info["field_pressure"]},
        )
        != expected
    ):
        raise ValueError("截取期间网格或场文件发生变化")
    return cells


def stats(cells):
    area = math.fsum(c[2] for c in cells)
    bounds = [
        min(pt[0] for c in cells for pt in c[1]),
        min(pt[1] for c in cells for pt in c[1]),
        max(pt[0] for c in cells for pt in c[1]),
        max(pt[1] for c in cells for pt in c[1]),
    ]
    if area > (bounds[2] - bounds[0]) * (bounds[3] - bounds[1]) * 1.00001:
        raise ValueError("截交总面积大于边界面积，拒绝重复计数")

    def values(index):
        return dict(
            minimum=min(c[index] for c in cells),
            maximum=max(c[index] for c in cells),
            area_mean=math.fsum(c[index] * c[2] for c in cells) / area,
        )

    return dict(
        section_cells=len(cells),
        area_m2=area,
        xy_bounds_m=bounds,
        speed_m_s=values(6),
        kinematic_pressure_m2_s2=values(7),
    )


def emit(folder, run, summaries, height, write_csv, write_board):
    if isinstance(height, bool) or not isinstance(height, (int, float)) or not math.isfinite(height):
        raise ValueError("水平截面 Z 坐标必须是有限数值")
    maps = []
    outputs = []
    for info in summaries:
        items = section(run, info, height)
        info["section"] = dict(z_m=height, **stats(items))
        maps.append((info, items))
        if write_csv:
            filename = folder / ("section_" + info["case"] + ".csv")
            with filename.open("x", encoding="utf-8-sig", newline="") as fp:
                writer = csv.writer(fp)
                writer.writerow(
                    [
                        "case",
                        "iteration",
                        "cap",
                        "solver_reported_convergence",
                        "cell_id",
                        "z_m",
                        "area_m2",
                        "Ux_m_s",
                        "Uy_m_s",
                        "Uz_m_s",
                        "speed_m_s",
                        "p_m2_s2",
                        "polygon_xy_m",
                    ]
                )
                for i, xy, area, *values in items:
                    geometry = "POLYGON ((" + ", ".join(f"{x:.12g} {y:.12g}" for x, y in xy + [xy[0]]) + "))"
                    writer.writerow(
                        [
                            info["case"],
                            info["iteration"],
                            info.get("iteration_cap", "original"),
                            info["solver_reported_convergence"],
                            i,
                            height,
                            area,
                            *values,
                            geometry,
                        ]
                    )
            outputs.append(filename)
    if write_board:
        from wind_maps import render

        outputs.extend(render(folder, maps, height))
    return outputs
