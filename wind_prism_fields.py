"""Independent readback of finite-volume fields, mass fluxes and SIMPLE history."""

from __future__ import annotations

import re

import numpy as np

import light_model as lm
import wind_quality
from verify_package import ensure
from wind_prism_grid import locate, middle

DIM = {"U": "0 1 -1", "p": "0 2 -2", "k": "0 2 -2", "epsilon": "0 2 -3", "nut": "0 2 -1", "phi": "0 3 -1"}
# Conservative diagnostic limits for this particular fixed input family.
TOL = 1e-4
MASS_TOL = 1e-5
LOCAL_TOL = 1e-5
CONTINUITY = re.compile(
    rb"(?m)^time step continuity errors : sum local = ([^,\s]+), global = ([^,\s]+), cumulative = (\S+)\s*$"
)


def logs(raw, step):
    summary, rows, series = wind_quality.history(raw, step)
    ensure(
        set(series) == {"Ux", "Uy", "Uz", "p", "k", "epsilon"} and len(rows) == 6 * step,
        "每一步须有完整的速度、压力和湍流残差",
    )
    cont = []
    # A duplicated row cannot compensate for the next iteration's missing row.
    current = 0
    ended = False
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith(b"Time ="):
            current += 1  # wind_quality.history already validates step numbers.
        elif line.startswith((b"SIMPLE solution converged", b"End")):
            ended = True
        elif line.startswith(b"time step continuity errors"):
            match = CONTINUITY.fullmatch(line)
            ensure(match and not ended and current == len(cont) + 1, "连续性误差与迭代步不符")
            cont.append(match.groups())
    ensure(len(cont) == step, "缺少逐步连续性误差")
    values = np.asarray(cont, dtype=float)
    ensure(np.isfinite(values).all() and np.min(values[:, 0]) >= 0, "连续性误差异常")
    local, glob, cum = values[-1].tolist()
    summary.update(
        local_error=local,
        global_error=glob,
        cumulative_error=cum,
        residual_limit=TOL,
        residuals_below_limit=max(summary["final_step_initial_residuals"].values()) <= TOL,
        bounding_count=len(re.findall(rb"(?m)^bounding ", raw)),
    )
    return summary, series, values


def values(raw, n, vector):
    # Restrict the grammar before conversion. np.fromstring alone accepts trailing garbage.
    raw = raw.replace(b"\r\n", b"\n")
    ensure(
        n > 0
        and raw.count(b"\n") == n
        and raw.translate(None, b".-+Ee0123456789") == (b"(  )\n" if vector else b"\n") * n,
        "场数据行数或格式异常",
    )
    if vector:
        ensure(
            raw.startswith(b"(") and raw.count(b"\n(") == n - 1 and raw.count(b")\n") == n,
            "场数据行数或格式异常",
        )
        raw = raw.translate(None, b"()")
    a = np.fromstring(raw, dtype=float, sep=" ")
    ensure(a.size == n * (3 if vector else 1) and np.isfinite(a).all(), "场数据不完整或非有限")
    return a.reshape(n, 3) if vector else a


def field(raw, name, n):
    head = raw[:2000].replace(b"\r", b"")
    ty = b"vector" if name == "U" else b"scalar"
    cls = (
        b"surfaceScalarField" if name == "phi" else b"volVectorField" if name == "U" else b"volScalarField"
    )
    ensure(
        re.search(rb"\bobject\s+" + name.encode("ascii") + rb"\s*;", head)
        and re.search(rb"\bclass\s+" + cls + rb"\s*;", head)
        and re.search(rb"\bdimensions\s+\[" + DIM[name].encode("ascii") + rb" 0 0 0 0\]\s*;", head),
        "原始场名、类型或量纲不符",
    )
    start = re.search(
        rb"(?m)^internalField\s+nonuniform\s+List<" + ty + rb">\s+(\d+)\s+\(\r?\n", raw[:2000]
    )
    ensure(start and int(start[1]) == n, "场长度与网格不一致")
    tail = raw.find(b"\n)", start.end())
    ensure(
        tail > start.end() and re.match(rb"\)\s*;\s*boundaryField\s*\{", raw[tail + 1 : tail + 180]),
        "缺少完整内场或边界",
    )
    boundary = raw[tail + 1 :]
    # All six output fields must have a complete, closed patch dictionary.
    # The packaged solver writes a short optional OpenFOAM divider after it.
    end = boundary.rfind(b"}")
    ensure(
        end > 0
        and boundary.count(b"{") == boundary.count(b"}") == 5
        and re.fullmatch(rb"\s*(?://[ *]+//\s*)?", boundary[end + 1 :])
        and re.findall(rb"(?m)^\s*(\w+)\s*\{", boundary)
        == [b"boundaryField", b"inlet", b"outlet", b"far", b"walls"],
        "缺少完整内场或边界",
    )
    return values(raw[start.end() : tail + 1], n, name == "U"), boundary


def fluxes(boundary, meta, speed):
    blocks = re.findall(rb"(?m)^\s*(\w+)\s*\{([^{}]*)\}", boundary)
    # boundaryField contains nested braces. Only the four leaf patches are expected.
    ensure(
        [k.decode("ascii") for k, _ in blocks] == ["inlet", "outlet", "far", "walls"], "流量边界集合不符"
    )
    sums = {}
    for key, block in blocks:
        name = key.decode("ascii")
        if name in ("far", "walls"):
            ensure(
                re.fullmatch(rb"\s*type\s+calculated;\s*value\s+uniform\s+0(?:\.0+)?;\s*", block),
                "壁面或远场存在未识别的穿流",
            )
            continue
        match = re.fullmatch(
            rb"\s*type\s+calculated;\s*value\s+nonuniform\s+List<scalar>\s+(\d+)\s+\(\r?\n(.*?)\)\s*;\s*",
            block,
            re.S,
        )
        count = meta["patches"][name]
        ensure(match and int(match[1]) == count, "进出口流量数量不符")
        a = values(match[2], count, False)
        if name == "inlet":
            ensure(np.all(a < 0), "入口流向异常")
        else:
            reversed_flow = float(-a[a < 0].sum())
        sums[name] = float(a.sum())
    qin, qout = -sums["inlet"], sums["outlet"]
    expected = 336 * 108 * speed
    ensure(abs(qin - expected) / expected <= 1e-6 and qout > 0, "进出口通量与来流条件不符")
    return dict(
        inlet_m3_s=qin,
        outlet_m3_s=qout,
        relative_imbalance=abs(qin - qout) / qin,
        outlet_reverse_m3_s=reversed_flow,
        relative_mass_limit=MASS_TOL,
    )


def read(case, step, meta, speed):
    log = lm.read_bytes(case / "solver.log", case, wind_quality.MAX_LOG)
    q, series, cont = logs(log, step)
    folder = case / str(step)
    ensure(folder.resolve() == folder and folder.is_dir(), "风场结果目录异常")
    digests = {"solver.log": lm.sha(log)}
    bounds = {}
    stored = {}
    for name in DIM:
        count = meta["internal_faces" if name == "phi" else "cells"]
        raw = lm.read_bytes(
            folder / name, folder, min(280_000_000, count * (85 if name == "U" else 33) + 20_000_000)
        )
        digests[f"{step}/{name}"] = lm.sha(raw)
        arr, boundary = field(raw, name, count)
        del raw
        if name == "phi":
            q.update(fluxes(boundary, meta, speed))
        if name in ("U", "p"):
            stored[name] = arr
        magnitudes = np.linalg.norm(arr, axis=1) if name == "U" else arr
        lo, hi = float(magnitudes.min()), float(magnitudes.max())
        ensure(
            np.isfinite([lo, hi]).all() and (name not in ("k", "epsilon", "nut") or lo >= 0),
            "场范围异常或湍流量为负",
        )
        bounds[name] = [lo, hi]
        del arr, magnitudes
    ensure(bounds["U"][1] > 0 and bounds["p"][0] < bounds["p"][1], "风场没有有效变化")
    q.update(step=step, ranges=bounds, local_limit=LOCAL_TOL)
    q["accepted"] = bool(
        q["solver_reported_convergence"]
        and q["residuals_below_limit"]
        and q["local_error"] <= LOCAL_TOL
        and q["relative_imbalance"] <= MASS_TOL
    )
    return q, digests, dict(**stored, residuals=series, continuity=cont)


def result_data(payload, model, params, result):
    grid, ids, blocks, meta = payload
    ref = params["speed_m_s"]
    u, p = result["U"], result["p"]
    summaries = []
    detail = []
    for zone in model["zones"]:
        original = zone["points"]
        loc, snapped = locate(grid, ids, original)
        v = np.linalg.norm(u[loc], axis=1)
        distinct = np.unique(loc)
        unique_v = np.linalg.norm(u[distinct], axis=1)
        summaries.append(
            dict(
                name=zone["name"],
                **meta["probes"][zone["name"]],
                mean_m_s=float(v.mean()),
                min_m_s=float(v.min()),
                peak_m_s=float(v.max()),
                p95_m_s=float(np.percentile(v, 95)),
                mean_ratio=float(v.mean() / ref),
                peak_ratio=float(v.max() / ref),
                cell_mean_m_s=float(unique_v.mean()),
                peak_sample=int(np.argmax(v)) + 1,
            )
        )
        detail.append(
            dict(
                name=zone["name"],
                points=original,
                cell=loc,
                centre=snapped,
                U=u[loc],
                p=p[loc],
                speed=v,
                ratio=v / ref,
            )
        )
    x, y, z = grid
    extent = lambda a: np.flatnonzero(np.abs(middle(a)) < 62.4)
    ix, iy, iz = extent(x), extent(y), np.flatnonzero(middle(z) < 16.8)
    kz = int(np.searchsorted(z, 1.5, side="right")) - 1
    jy = int(np.searchsorted(y, params["section_y_m"], side="right")) - 1

    def slice_at(a, b, ind, fixed, first, second):
        safe = np.maximum(ind, 0)
        return dict(
            a=middle(a)[first],
            b=middle(b)[second],
            ae=a[first[0] : first[-1] + 2],
            be=b[second[0] : second[-1] + 2],
            fixed=float(fixed),
            cell=ind,
            U=np.where((ind >= 0)[:, :, None], u[safe], 0.0),
            p=np.where(ind >= 0, p[safe], 0.0),
        )

    plan = slice_at(x, y, ids[kz][np.ix_(iy, ix)], middle(z)[kz], ix, iy)
    section = slice_at(x, z, ids[:, jy, :][np.ix_(iz, ix)], middle(y)[jy], ix, iz)

    # Visible paired wall faces at the actual grid cuts. Include horizontal
    # eaves and the bridge in section, which are absent from a cell mask.
    def interfaces(a, b, vertical, horizontal):
        walls = []
        for j, i in zip(*np.nonzero(vertical)):
            walls.append((a[i], b[j], a[i], b[j + 1]))
        for j, i in zip(*np.nonzero(horizontal)):
            walls.append((a[i], b[j], a[i + 1], b[j]))
        return walls

    plan["walls"] = interfaces(x, y, blocks[0][kz], blocks[1][kz])
    section["walls"] = interfaces(x, z, blocks[0][:, jy, :], blocks[2][:, jy, :])
    return summaries, dict(
        probes=detail,
        plan=plan,
        section=section,
        residuals=result["residuals"],
        continuity=result["continuity"],
    )
