"""Data reduction and receipt validation for independent daylight comparisons."""

from __future__ import annotations

import csv
import io
import statistics
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

import bridge as b
import light_model as m
import light_radiance as r
import light_study as work
from verify_package import ensure


def source(job):
    folder, info = work.read_state(job)
    ensure(info["state"] == "done", "请等待成功完成再制图")
    summary, bundle = work.review(folder, info)
    return {**bundle, "job": job, "totals": summary, "info": info, "params": info["parameters"]}


def ready(job, compare_with=""):
    main = source(job)
    compare = None
    if compare_with:
        ensure(job != compare_with, "复算对照须来自另一任务")
        compare = source(compare_with)
        ensure(
            main["info"]["input_sha256"] == compare["info"]["input_sha256"]
            and main["result"]["runtime"] == compare["result"]["runtime"]
            and main["result"]["sky"] == compare["result"]["sky"]
            and all(main["params"][k] == compare["params"][k] for k in ("latitude", "target_pct")),
            "两次运行须使用同一份几何、求解器、天空、纬度与参考线，仅精度可变化",
        )
        for a, c in zip(main["data"], compare["data"], strict=True):
            ensure(a["solar"] == c["solar"], "相同几何的室外直射标记在两次运行间不一致")
    return main, compare


def indoor_rows(bundle, j):
    model = bundle["model"]
    z = model["zones"][j]
    offset = sum(len(v["points"]) for v in model["zones"][:j])
    n = len(z["points"])
    for item in bundle["data"]:
        values = item["readings"][offset : offset + n]
        ref = sum(item["refs"]) / 2
        yield values, ref, [v * 100 / ref for v in values]


def outdoor_rows(bundle, j, key):
    model = bundle["model"]
    z = model["outdoor"][j]
    offset = sum(len(v["points"]) for v in model["outdoor"][:j])
    n = len(z["points"])
    for item in bundle["data"]:
        stream = item["solar"][key][offset * r.STEPS : (offset + n) * r.STEPS]
        bits = [stream[i : i + r.STEPS] for i in range(0, len(stream), r.STEPS)]
        hrs = [s.count(b"1") / 6 for s in bits]
        shares = [stream[t :: r.STEPS].count(b"1") / n for t in range(r.STEPS)]
        yield bits, hrs, shares


def sensitivity(a, c, cut):
    ensure(len(a) == len(c) > 0, "比较时测点数不一致")
    delta = [abs(x - y) for x, y in zip(a, c)]
    return {
        "mean_shift": statistics.fmean(a) - statistics.fmean(c),
        "mae": statistics.fmean(delta),
        "max_abs": max(delta),
        "up": sum(x >= cut > y for x, y in zip(a, c)),
        "down": sum(x < cut <= y for x, y in zip(a, c)),
    }


def to_csv(rows):
    f = io.StringIO(newline="")
    writer = csv.writer(f, lineterminator="\r\n")
    for row in rows:
        writer.writerow(
            [
                format(c, ".12g")
                if type(c) is float
                else "'" + c
                if isinstance(c, str) and c.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
                else c
                for c in row
            ]
        )
    return f.getvalue().encode("utf-8-sig")


def metadata(bundle, role):
    d = bundle["model"]
    p = bundle["params"]
    report = bundle["result"]
    fields = {
        "source": "Radiance independent model comparison",
        "native_verified": False,
        "compliance_verified": False,
        "model_sha256": report["input_sha256"],
        "job_id": "job-" + bundle["job"],
        "result_sha256": bundle["info"]["result_sha256"],
        "schema": d["schema"],
        "units": "metre",
        "north": "Y",
        "up": "Z",
        "version": report["version"],
        "sky": "gensky -c -B 100 -g 0",
        "geometry_rays_per_point": r.DIAGNOSTIC,
        "reference_z_m": bundle["info"]["plan"]["reference_z_m"],
        "ratios": "neutral indoor response / average of two horizontal open references x 100",
        "threshold": "unrounded ratio >= target_pct (study only)",
        "preset": p["preset"],
        "divisions": p["ad"],
        "bounces": p["ab"],
        "aa": 0,
        "as": p["ad"] // 4,
        "lw": float(format(0.1 / p["ad"], ".11g")),
        "latitude_deg": p["latitude"],
        "target_pct": p["target_pct"],
        "solar_clock": "09-15 apparent solar time, 10 min midpoint, binary first sky hit",
        "solar_declination": "winter -23.44, summer +23.44 (northern labels)",
        "variants": len(d["variants"]),
        "base_faces": len(d["base"]["triangles"]),
    }
    for i, (k, v) in enumerate(d["materials"]):
        fields[f"material_{i}_{k}"] = v
    for k, v in report["runtime"].items():
        fields[k + "_sha256"] = v
    for i, case in enumerate(report["cases"]):
        v = d["variants"][i]
        for k, value in (
            ("name", v["name"]),
            ("faces", len(v["mesh"]["triangles"])),
            ("scene_sha256", case["scene_sha256"]),
            ("first_hit_openings", case["open_rays"]),
            ("ref_first", case["references"][0]),
            ("ref_last", case["references"][1]),
        ):
            fields[f"v{i + 1}_{k}"] = value
        for k, v in case["files"].items():
            fields[k + "_sha256"] = v
    for key, value in fields.items():
        yield (role, key, value)


def tables(bundle, other=None):
    d = bundle["model"]
    names = [v["name"] for v in d["variants"]]
    cut = bundle["params"]["target_pct"]
    inputs = [("dataset", "key", "value"), *metadata(bundle, "main")]
    if other:
        inputs.extend(metadata(other, "comparison"))
    indoor = [
        (
            "zone",
            "variant",
            "sensor_id",
            "x_m",
            "y_m",
            "z_m",
            "grid_m",
            "neutral_raw",
            "open_ref",
            "ratio_pct",
            "reaches_target",
            "comparison_pct",
            "shift_pp",
            "class_changed",
        )
    ]
    stats = [
        (
            "zone",
            "variant",
            "points",
            "mean_pct",
            "median_pct",
            "minimum_pct",
            "maximum_pct",
            "target_pct",
            "count",
            "point_share_pct",
            "comparison_mean_pct",
            "mean_shift_pp",
            "mae_pp",
            "max_abs_pp",
            "cross_up",
            "cross_down",
        )
    ]
    changes = []
    for j, z in enumerate(d["zones"]):
        name = z["name"]
        old = list(indoor_rows(other, j)) if other else None
        for i, (raw, ref, vals) in enumerate(indoor_rows(bundle, j)):
            now = bundle["totals"][i]["zones"][j]
            compared = old[i][2] if old else None
            metrics = [None] * 6
            if compared:
                pair = sensitivity(vals, compared, cut)
                changes.append({"zone": name, "variant": names[i], **pair})
                metrics = [
                    statistics.fmean(compared),
                    pair["mean_shift"],
                    pair["mae"],
                    pair["max_abs"],
                    pair["up"],
                    pair["down"],
                ]
            stats.append(
                (
                    name,
                    names[i],
                    len(vals),
                    now["mean"],
                    now["median"],
                    now["minimum"],
                    now["maximum"],
                    cut,
                    now["count"],
                    now["share_pct"],
                    *metrics,
                )
            )
            for idx, (p, v) in enumerate(zip(z["points"], vals, strict=True)):
                more = (
                    [compared[idx], v - compared[idx], int((v >= cut) != (compared[idx] >= cut))]
                    if compared
                    else [None] * 3
                )
                indoor.append(
                    (name, names[i], idx + 1, *p, z["spacing_m"], raw[idx], ref, v, int(v >= cut), *more)
                )
    output = {
        "light_method.csv": to_csv(inputs),
        "light_sensors.csv": to_csv(indoor),
        "light_summary.csv": to_csv(stats),
    }
    if d["outdoor"]:
        whole = [
            (
                "zone",
                "variant",
                "season",
                "n",
                "mean_h",
                "min_h",
                "max_h",
                "zero_points",
                "six_hours_points",
                *r.CLOCK,
            )
        ]
        flags = [("zone", "variant", "season", "sensor_id", "x_m", "y_m", "z_m", "hours", *r.CLOCK)]
        for j, z in enumerate(d["outdoor"]):
            for key, _ in r.SEASONS:
                for i, (bits, hrs, shares) in enumerate(outdoor_rows(bundle, j, key)):
                    pre = (z["name"], names[i], key)
                    whole.append(
                        (
                            *pre,
                            len(hrs),
                            statistics.fmean(hrs),
                            min(hrs),
                            max(hrs),
                            hrs.count(0),
                            hrs.count(6),
                            *shares,
                        )
                    )
                    for idx, (p, h, s) in enumerate(zip(z["points"], hrs, bits, strict=True)):
                        flags.append((*pre, idx + 1, *p, h, *[x - 48 for x in s]))
        output["sun_visibility.csv"] = to_csv(flags)
        output["sun_summary.csv"] = to_csv(whole)
    return output, changes


def titles(model, compare):
    names = {
        "light_method": "求解条件与原始读数摘要",
        "light_sensors": "室内逐点读数和分类",
        "light_summary": "室内分区与方案统计",
        "light_overview": "采光均值和参考线占比",
    }
    for i, z in enumerate(model["zones"]):
        names[f"light_{i + 1}"] = z["name"] + " · 工作面采光"
    if compare:
        names["light_precision"] = "两次采样的逐区差异"
    if model["outdoor"]:
        names.update(sun_visibility="室外各点逐时直射标记", sun_summary="室外时数与逐时受照点比例")
        for i, z in enumerate(model["outdoor"]):
            for key, season in (("winter", "冬至"), ("summer", "夏至"), ("clock", "分时直射对比")):
                names[f"light_{key}_{i + 1}"] = (
                    z["name"] + " · " + season + ("可见时数" if key != "clock" else "")
                )
    return names


def board(job_id, compare_with=""):
    import light_board

    main, other = ready(job_id, compare_with)
    files, changes = tables(main, other)
    names = titles(main["model"], bool(other))
    root = b.BASE / "exports"
    ensure(root.resolve() == root, "制图目录已重定向")
    folder = root / uuid.uuid4().hex
    folder.mkdir(parents=True)
    made = []
    for name, data in files.items():
        path = folder / name
        work.write(path, data)
        made.append(path)
    made += light_board.render(folder, main, other, changes)
    ensure({p.stem for p in made} == set(names), "制图文件不完整")
    pins = [
        {k: x["info"][k] for k in ("job", "input_sha256", "result_sha256", "params_sha256")}
        for x in (main, other)
        if x
    ]
    receipt = {
        **m.FLAGS,
        "state": "rendered",
        "export_id": folder.name,
        "sources": pins,
        "files": {p.name: m.digest(p) for p in made},
    }
    b.save(folder / "daylight.json", receipt)
    return {
        **receipt,
        "folder": str(folder),
        "sensitivity": changes,
        "note": "统一色标与逐点表。中性阴天比值和室外太阳可见时数分开表达，均为几何试算。",
    }


def collect(owner, run, file):
    rec = owner.read(file)
    ensure(
        rec["state"] == "rendered"
        and rec["export_id"] == run
        and all(rec.get(k) == v for k, v in m.FLAGS.items()),
        "独立采光图表回执不符",
    )
    sources = rec["sources"]
    ensure(isinstance(sources, list) and 1 <= len(sources) <= 2, "采光图表来源数量不符")
    main, other = ready(*[item["job"] for item in sources])
    for pin, src in zip(sources, [main, other]):
        if src is None:
            break
        info = src["info"]
        ensure(
            pin == {k: info[k] for k in ("job", "input_sha256", "result_sha256", "params_sha256")},
            "采光图表与源结果不一致",
        )
        d = work.job_dir(src["job"])
        owner.pin(d / "state.json")
        for name, key in (
            ("scene.json", "input_sha256"),
            ("params.json", "params_sha256"),
            ("result.json", "result_sha256"),
        ):
            owner.pin(d / name, info[key])
        for i, item in enumerate(src["result"]["cases"]):
            for filename, digest in item["files"].items():
                owner.pin(d / filename, digest)
            if "checkpoints" in info:
                owner.pin(d / f"v{i}.json", info["checkpoints"][i])
    files, changes = tables(main, other)
    names = titles(main["model"], bool(other))
    sets = set(names) - {k[:-4] for k in files}
    needed = set(files) | {k + ".svg" for k in sets}
    ensure(set(rec["files"]) in (needed, needed | {k + ".png" for k in sets}), "采光图表清单缺项或含未知文件")
    import light_board

    with TemporaryDirectory() as folder:
        expected = {p.name: m.digest(p) for p in light_board.render(Path(folder), main, other, changes)}
    ensure(
        all(expected.get(name) == digest for name, digest in rec["files"].items() if name not in files),
        "采光图与原始文件重新制图不符",
    )
    p = main["params"]
    msg = (
        f"DALI 随附 Radiance 独立试算 · {len(main['totals'])} 方案 · 采光比较线 {p['target_pct']:g}% · "
        f"{p['preset']}。测点占比仅指采样域。"
    )
    if other:
        msg += "逐点核对 " + other["params"]["preset"] + "。"
    if main["model"]["outdoor"]:
        msg += f"室外按纬度 {p['latitude']:g}°、真太阳时 09–15 时试算。"
    msg += "未运行 CAD 前端，无原生报告或合规判定。"
    owner.start(run, "DALI", "独立光环境试算", msg, file)
    for filename, digest in rec["files"].items():
        if filename in files:
            ensure(m.sha(files[filename]) == digest, "逐点 CSV 与原始文件重新统计不符")
        path = file.parent / filename
        owner.add(path, digest, names[path.stem], file.parent, chart=True)
