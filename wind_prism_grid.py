"""Orthogonal air cells with solid masks and paired zero-thickness wall faces."""

import hashlib

import numpy as np
from shapely import Polygon, intersects_xy

from wind_prism_model import PITCHES


def check(cond, message="网格不符合计算要求"):
    if not cond:
        raise ValueError(message)


def stretched(end, last, edge, factor=1.26):
    a = []
    while end - last > edge * factor * 1.5:
        edge *= factor
        last += edge
        a.append(last)
    return [*a, end]


def align(values, anchors, pitch):
    # Keep the same knots across all alternatives, even for the empty reference.
    # Force a node at every end of an axis-aligned curtain. Drop nearby free
    # lines first so sub-cell slits are neither silently sealed nor exaggerated.
    pins = np.array(sorted(anchors), dtype=float)
    if not len(pins):
        return values
    check(
        len(pins) <= 24 and np.all(np.diff(pins) >= 0.32 * pitch - 1e-8),
        "挡片端点过密，请加密网格或调整开口",
    )
    keep = np.min(abs(values[:, None] - pins[None, :]), axis=1) >= 0.4 * pitch - 1e-8
    return np.sort(np.r_[values[keep], pins])


def knots(preset, wind_from, variants=()):
    h = PITCHES[preset]
    x = np.arange(round(62.4 / h) + 1, dtype=float) * h

    def both(end):
        v = np.r_[x, stretched(end, 62.4, h)]
        return np.round(np.r_[-v[:0:-1], v], 8)

    low = np.arange(-4, 0, dtype=float) * 0.15
    lower = np.arange(9) * 0.6
    upper = np.linspace(4.8, 16.8, 13 if preset == "screen" else 21)[1:]
    z = np.round(np.r_[low, lower, upper, stretched(108, 16.8, upper[1] - upper[0])], 8)
    stream = both(312)
    lateral = both(168)
    x, y = (stream, lateral) if wind_from in ("W", "E") else (lateral, stream)
    walls = [wall for alt in variants for wall in alt["walls"]]
    ax = {v[i] for v in walls for i in (0, 2)}
    ay = {v[i] for v in walls for i in (1, 3)}
    return align(x, ax, h), align(y, ay, h), z


def middle(p):
    return (p[1:] + p[:-1]) * 0.5


def imprint(vertices, xc, yc):
    poly = Polygon(vertices)
    lo, bot, hi, top = poly.bounds
    i = np.flatnonzero((xc >= lo) & (xc <= hi))
    j = np.flatnonzero((yc >= bot) & (yc <= top))
    a = np.zeros((len(yc), len(xc)), bool)
    if len(i) and len(j):
        a[np.ix_(j, i)] = intersects_xy(poly, xc[i][None, :], yc[j, None])
    return a


def stamp(grid, wall, faces):
    x, y, z = grid
    X, Y, Z = map(middle, grid)
    x1, y1, x2, y2, z1, z2 = wall
    kk = np.flatnonzero((Z >= z1) & (Z < z2))
    if abs(y1 - y2) > 1e-7:
        jj = np.flatnonzero((Y >= min(y1, y2)) & (Y < max(y1, y2)))
        ii = np.searchsorted(X, x1 + (x2 - x1) * (Y[jj] - y1) / (y2 - y1))
        faces[0][kk[:, None], jj, ii] = True
    if abs(x1 - x2) > 1e-7:
        ii = np.flatnonzero((X >= min(x1, x2)) & (X < max(x1, x2)))
        jj = np.searchsorted(Y, y1 + (y2 - y1) * (X[ii] - x1) / (x2 - x1))
        faces[1][kk[:, None], jj, ii] = True


def air_index(air):
    n = np.count_nonzero(air)
    ids = np.full(air.shape, -1, np.int32)
    ids[air] = np.arange(n, dtype=np.int32)
    return ids


def interfaces(ids, blocks, dim):
    a = np.pad(ids, tuple((1, 1) if k == 2 - dim else (0, 0) for k in range(3)), constant_values=-1)
    lower = np.swapaxes(a, 0, 2 - dim)
    u = np.swapaxes(lower[:-1], 0, 2 - dim)
    v = np.swapaxes(lower[1:], 0, 2 - dim)
    return u, v, blocks[dim]


def linked(air, blocks):
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components

    ids = air_index(air)
    pairs = []
    for dim in range(3):
        u, v, mask = interfaces(ids, blocks, dim)
        keep = (u >= 0) & (v >= 0) & ~mask
        pairs.append(np.stack((u[keep], v[keep])))
    edges = np.hstack(pairs)
    n = np.count_nonzero(air)
    graph = coo_matrix((np.ones(edges.shape[1], np.int8), edges), shape=(n, n)).tocsr()
    counts, groups = connected_components(graph, directed=False)
    if counts > 1:
        main = groups[-1]
        air[air] = groups == main
    return int(counts) - 1, int(n) - int(np.count_nonzero(air))


def geometry(spec, index, level, wind_from):
    variant = spec["variants"][index]
    grid = knots(level, wind_from, spec["variants"])
    x, y, z = grid
    X, Y, Z = map(middle, grid)
    bottom = np.zeros((len(Y), len(X)))
    for h, vertices in spec["terrain"]:
        m = imprint(vertices, X, Y)
        bottom[m] = np.minimum(bottom[m], h)
    air = Z[:, None, None] >= bottom[None, :, :]
    for lo, hi, vertices in spec["prisms"]:
        sel = (Z >= lo) & (Z < hi)
        mask = imprint(vertices, X, Y)
        if not np.any(sel) or not np.any(mask):
            raise ValueError("建筑体量小于所选网格，请提高网格精度")
        air[sel] &= ~mask
    nz, ny, nx = air.shape
    blocks = [np.zeros(shape, bool) for shape in [(nz, ny, nx + 1), (nz, ny + 1, nx), (nz + 1, ny, nx)]]
    plates = []
    for h, vertices in spec["plates"]:
        layer = int(np.argmin(abs(z - h)))
        mask = imprint(vertices, X, Y)
        count = int(mask.sum())
        if count == 0:
            raise ValueError("水平薄片在所选网格中未保留，请提高网格精度")
        active = mask & air[layer - 1] & air[layer] & ~blocks[2][layer]
        plates.append([int(active.sum()), count, round(float(z[layer] - h), 5)])
        blocks[2][layer] |= mask
    for wall in spec["walls"]:
        stamp(grid, wall, blocks)
    former = [l.copy() for l in blocks[:2]]
    footprints = []
    for wall in variant["walls"]:
        dim = int(wall[0] != wall[2])
        mask = blocks[dim]
        before = mask.copy()
        stamp(grid, wall, blocks)
        added = np.nonzero(mask & ~before)
        check(len(added[0]) > 0, "一片新增挡片在当前网格中消失或重叠，请调整几何")
        footprints.append((dim, added))
    components, removed = linked(air, blocks)
    ids = air_index(air)
    for d, idx in footprints:
        u, v, _ = interfaces(ids, blocks, d)
        check(((u[idx] >= 0) & (v[idx] >= 0)).all(), "新增挡片穿入体量或封闭气穴，请调整位置")
    panels = [0, 0]
    hashed = hashlib.sha256()
    effective_plates = 0
    face_area = 0.0
    for layer, m in enumerate(blocks[2][1:-1], 1):
        active = m & (ids[layer - 1] >= 0) & (ids[layer] >= 0)
        effective_plates += int(active.sum())
        j, i = np.nonzero(active)
        face_area += float((np.diff(x)[i] * np.diff(y)[j]).sum())
    exposure = 0.0
    for dim in range(2):
        u, v, m = interfaces(ids, blocks, dim)
        k, j, i = np.nonzero(m & ~former[dim] & (u >= 0) & (v >= 0))
        for ind in (k, j, i):
            hashed.update(np.asarray(ind, dtype="<i4").tobytes() + b"|")
        panels[dim] = len(k)
        exposure += float((np.diff(z)[k] * (np.diff(x)[i] if dim else np.diff(y)[j])).sum())
    if variant["walls"] and not sum(panels):
        raise ValueError("新增挡片在当前网格内没有形成双面遮挡，请检查位置及尺寸")
    n = int(air.sum())
    check(
        effective_plates == sum(t[0] for t in plates) and all(t[0] > 0 for t in plates),
        "有水平薄片完全被遮蔽或封闭，请核对高度、间隙和网格精度",
    )
    screen_area = sum((abs(a - c) + abs(b - d)) * (t - s) for a, b, c, d, s, t in variant["walls"])
    check(0 < n <= 2800000, "气体网格数量超出上限")
    meta = dict(
        cells=n,
        shape_xyz=[nx, ny, nz],
        pitch_m=PITCHES[level],
        bounds_m=[[float(a[0]), float(a[-1])] for a in grid],
        min_steps_m=[round(float(np.min(np.diff(a))), 7) for a in grid],
        pockets=components,
        excluded_cells=removed,
        plate_projection_cells=sum(t[1] for t in plates),
        paired_plate_faces=sum(t[0] for t in plates),
        active_plates=sum(int(t[0] > 0) for t in plates),
        plate_z_error_m=max([abs(t[2]) for t in plates] + [0]),
        plate_mesh_area_m2=round(face_area, 6),
        screen_interface_faces=sum(panels),
        screen_interface_area_m2=round(exposure, 7),
        screen_design_area_m2=round(screen_area, 7),
        screen_sha256=hashed.hexdigest(),
    )
    return grid, ids, blocks, meta


def surface(d, idx, sign, sh):
    k, j, i = idx
    nz, ny, nx = sh
    dy = nx + 1
    dz = dy * (ny + 1)
    q = np.asarray(k * dz + j * dy + i, dtype=np.int32)
    m, n = ((dy, dz), (dz, 1), (1, dy))[d]
    if sign < 0:
        m, n = n, m
    return np.stack((q, q + m, q + m + n, q + n), axis=1)


def poly(ids, blocks, wind_from):
    stream = 0 if wind_from in ("W", "E") else 1
    sign = 1 if wind_from in ("W", "S") else -1
    walls = {key: [] for key in ("inlet", "outlet", "far", "walls")}
    inner = []
    for dim in range(3):
        u, v, m = interfaces(ids, blocks, dim)
        keep = (u >= 0) & (v >= 0) & ~m
        inner.append(np.column_stack((u[keep], v[keep], surface(dim, np.nonzero(keep), 1, ids.shape))))
        for own, direction in ((u, 1), (v, -1)):
            exposed = (own >= 0) & ~keep
            idx = np.nonzero(exposed)
            outer = idx[2 - dim] == (ids.shape[2 - dim] if direction == 1 else 0)
            group = "far"
            if dim == stream:
                group = "inlet" if -sign == direction else "outlet"
            if dim == 2 and direction < 0:
                group = "walls"
            pieces = np.column_stack((own[idx], surface(dim, idx, direction, ids.shape)))
            walls[group].append(pieces[outer])
            walls["walls"].append(pieces[~outer])
    ii = np.concatenate(inner)
    ii = ii[np.lexsort((ii[:, 1], ii[:, 0]))]
    check((ii[:, 0] < ii[:, 1]).all(), "内部面方向错误")
    order = np.concatenate([np.concatenate(v) for v in walls.values()])
    length = [sum(len(w) for w in v) for v in walls.values()]
    owner = np.r_[ii[:, 0], order[:, 0]]
    neighbour = ii[:, 1].copy()
    panels = np.vstack([ii[:, 2:], order[:, 1:]])
    nc = int(ids.max()) + 1
    totals = np.bincount(owner, minlength=nc) + np.bincount(neighbour, minlength=nc)
    check((totals == 6).all(), "六面体网格关联不完整")
    check(min(length) > 0, "缺少外部边界")
    return owner, neighbour, panels, dict(zip(walls, length))


def head(cl, file, details=""):
    return (
        "FoamFile\n{\n version 2.0;\n format ascii;\n class "
        + cl
        + ';\n location "constant/polyMesh";\n object '
        + file
        + ";\n"
        + details
        + "}\n"
    )


def write_list(folder, file, cl, shape, fmt, note=""):
    with (folder / file).open("x", encoding="ascii", newline="\n") as f:
        f.write(head(cl, file, note) + str(len(shape)) + "\n(\n")
        np.savetxt(f, shape, fmt=fmt)
        f.write(")\n")


def save(folder, payload, direction):
    grid, ids, blocks, meta = payload
    folder.mkdir(parents=True, exist_ok=False)
    owner, neighbour, panels, patches = poly(ids, blocks, direction)
    x, y, z = grid
    n = len(x) * len(y) * len(z)
    used = np.flatnonzero(np.bincount(panels.ravel(), minlength=n))
    conv = np.full(n, -1, np.int32)
    conv[used] = np.arange(len(used), dtype=np.int32)
    point = conv[panels]
    check(point.min() == 0 and point.max() == len(used) - 1)
    k, j, i = np.unravel_index(used, tuple(len(a) for a in (z, y, x)))
    points = np.column_stack((x[i], y[j], z[k]))
    first = len(neighbour)
    meta.update(points=len(points), faces=len(owner), internal_faces=first, patches=patches)
    note = f' note "nPoints: {len(points)} nCells: {meta["cells"]} nFaces: {len(owner)} nInternalFaces: {first}";\n'
    write_list(folder, "points", "vectorField", points, "(%.10g %.10g %.10g)")
    write_list(folder, "faces", "faceList", point, "4(%d %d %d %d)")
    write_list(folder, "owner", "labelList", owner, "%d", note)
    write_list(folder, "neighbour", "labelList", neighbour, "%d", note)
    with (folder / "boundary").open("x", encoding="ascii", newline="\n") as f:
        f.write(head("polyBoundaryMesh", "boundary") + str(len(patches)) + "\n(\n")
        for k, c in patches.items():
            ty = "wall" if k == "walls" else "patch"
            f.write(f"{k}\n{{\n type {ty};\n nFaces {c};\n startFace {first};\n}}\n")
            first += c
        f.write(")\n")
    check(first == len(owner))
    return meta


def locate(grid, ids, points):
    p = np.asarray(points, dtype=float)
    i, j, k = [np.searchsorted(q, p[:, a], side="right") - 1 for a, q in enumerate(grid)]
    loc = ids[k, j, i]
    check(np.all(loc >= 0), "有测点落在实体或封闭气穴内，不能作为风速样本")
    centre = np.column_stack([middle(q)[index] for q, index in zip(grid, (i, j, k))])
    return loc, centre


def monitor(payload, spec):
    grid, ids, blocks, meta = payload
    groups = {}
    for zone in spec["zones"]:
        points = zone["points"]
        loc, centres = locate(grid, ids, points)
        error = np.abs(centres - np.asarray(points))
        groups[zone["name"]] = dict(
            n=len(loc),
            distinct_cells=len(np.unique(loc)),
            max_z_error_m=round(float(np.max(error[:, 2])), 6),
            max_xy_error_m=round(float(np.max(np.linalg.norm(error[:, :2], axis=1))), 6),
        )
    meta["probes"] = groups
    return meta


def preflight(model, params):
    alternatives = []
    keys = set()
    for i, var in enumerate(model["variants"]):
        payload = geometry(model, i, params["preset"], params["wind_from"])
        meta = monitor(payload, model)
        check(meta["screen_sha256"] not in keys, "当前网格上的有效挡片相同，请提高精度或调整开口")
        keys.add(meta["screen_sha256"])
        alternatives.append(meta)
        del payload
    return alternatives
