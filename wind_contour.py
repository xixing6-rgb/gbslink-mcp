"""Resolve a transverse plane cut through a strictly convex-in-XY, warped quadrilateral.

Only four alternating crossings enter this path. Both incident cells share the same two
polylines. The saddle sign determines which edge intersections lie on the same branch.
The bilinear patch is a geometric convention for the face, not a reconstruction of U or p.
"""

from __future__ import annotations

import math

AMBIGUOUS = "截面经过鞍点、退化面或多重交点，无法唯一判定交线"
BROKEN = "多段网格截面未闭合、相交或嵌套，停止绘制"
TOLERANCE = 1e-4


class Components(tuple):
    """Disjoint rings belonging to one field sample. Never count that sample twice."""


def rings(xy):
    return xy if isinstance(xy, Components) else (xy,)


def check(ok):
    if not ok:
        raise ValueError(AMBIGUOUS)


def split_quad(points, height, cuts, locations, face):
    check(len(points) == len(cuts) == len(set(cuts)) == 4)
    xy = [(float(x), float(y)) for x, y, _ in points]
    z = [float(p[2]) - height for p in points]
    # Resolve a tied u/v span in a coordinate frame independent of which corner or
    # incident cell came first in the file. cuts[i] belongs to edge i -> (i+1)%4.
    first = min(range(4), key=xy.__getitem__)
    direction = 1 if xy[(first + 1) % 4] < xy[first - 1] else -1
    order = [(first + direction * i) % 4 for i in range(4)]
    xy = [xy[i] for i in order]
    z = [z[i] for i in order]
    cuts = [cuts[i if direction == 1 else (i - 1) % 4] for i in order]
    check(all(math.isfinite(x) for x in z) and all(z[i] * z[i - 1] < 0 for i in range(4)))
    scale = max(math.dist(a, b) for a in xy for b in xy)
    cross = []
    for i, (x, y) in enumerate(xy):
        a, b = xy[i - 1], xy[(i + 1) % 4]
        cross.append((x - a[0]) * (b[1] - y) - (y - a[1]) * (b[0] - x))
    check(0 < scale < math.inf and (min(cross) > 1e-12 * scale**2 or max(cross) < -1e-12 * scale**2))
    a, b, c, d = z
    det = a * c - b * d
    check(abs(det) > 1e-11 * (abs(a * c) + abs(b * d)))
    twist = a - b + c - d
    saddle = det / twist
    corners = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))
    uv = []
    for i, v in enumerate(z):
        j = (i + 1) % 4
        t = v / (v - z[j])
        uv.append(tuple(corners[i][k] * (1 - t) + corners[j][k] * t for k in (0, 1)))

    def midpoint(left, right):
        u, v = ((left[i] + right[i]) * 0.5 for i in (0, 1))
        if abs(left[0] - right[0]) >= abs(left[1] - right[1]):
            denom = (d - a) + twist * u
            check(denom != 0)
            v = -(a + (b - a) * u) / denom
        else:
            denom = (b - a) + twist * v
            check(denom != 0)
            u = -(a + (d - a) * v) / denom
        check(all(min(l, r) - 1e-10 <= k <= max(l, r) + 1e-10 for l, r, k in zip(left, right, (u, v))))
        weights = ((1 - u) * (1 - v), u * (1 - v), u * v, (1 - u) * v)
        pos = tuple(math.fsum(p[k] * w for p, w in zip(xy, weights)) for k in (0, 1))
        return (u, v), pos

    segments = []
    number = 0

    def follow(i, j, left, right, depth):
        nonlocal number
        check(depth <= 24 and number < 2046)
        uv_mid, mid = midpoint(left, right)
        x, y = locations[i]
        dx, dy = locations[j][0] - x, locations[j][1] - y
        span = math.hypot(dx, dy)
        check(span > 0)
        offset = abs(dx * (mid[1] - y) - dy * (mid[0] - x)) / span
        if depth and offset <= scale * TOLERANCE:
            segments.append((i, j))
            return
        number += 1
        ident = -(face * 2048 + number)
        check(ident not in locations)
        locations[ident] = mid
        follow(i, ident, left, uv_mid, depth + 1)
        follow(ident, j, uv_mid, right, depth + 1)

    for i, z_i in enumerate(z):
        if z_i * saddle < 0:
            follow(cuts[i - 1], cuts[i], uv[i - 1], uv[i], 0)
    return segments


def components(lines, points, polygon):
    from shapely.geometry import MultiPolygon, Polygon

    graph = {}
    for i, j in lines:
        graph.setdefault(i, set()).add(j)
        graph.setdefault(j, set()).add(i)
    if any(len(n) != 2 for n in graph.values()) or len(lines) != len(graph):
        raise ValueError(BROKEN)
    pending = set(graph)
    parts = []
    while pending:
        stack = [min(pending)]
        chunk = set()
        while stack:
            current = stack.pop()
            if current not in pending:
                continue
            chunk.add(current)
            pending.remove(current)
            stack.extend(graph[current])
        result = polygon([(a, b) for a, b in lines if a in chunk], points)
        if not result:
            raise ValueError(BROKEN)
        parts.append(result)
    parts.sort(key=lambda p: -p[1])
    shape = MultiPolygon([Polygon(xy) for xy, _ in parts])
    area = math.fsum(a for _, a in parts)
    if (
        not shape.is_valid
        or shape.is_empty
        or not math.isclose(area, shape.area, rel_tol=1e-8, abs_tol=1e-10)
    ):
        raise ValueError(BROKEN)
    return (Components(xy for xy, _ in parts) if len(parts) > 1 else parts[0][0]), area


def geometry(xy):
    def ring(pts):
        return "(" + ", ".join(f"{x:.12g} {y:.12g}" for x, y in pts + [pts[0]]) + ")"

    if isinstance(xy, Components):
        return "MULTIPOLYGON (" + ", ".join("(" + ring(pts) + ")" for pts in xy) + ")"
    return "POLYGON (" + ring(xy) + ")"
