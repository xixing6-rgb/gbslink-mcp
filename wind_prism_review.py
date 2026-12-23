"""Rebuild every chart and table from pinned wind fields before local delivery."""

from __future__ import annotations

import csv
import io
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

import bridge as b
import light_model as lm
import wind_prism_job as work
import wind_prism_model as model
from verify_package import ensure

PIN = ("job", "input_sha256", "result_sha256", "params_sha256", "runtime_sha256")
RES = ("Ux", "Uy", "Uz", "p", "k", "epsilon")


def pin(data):
    return {k: data["info"][k] for k in PIN}


def ready(job_id, compare_with=""):
    def get(job):
        folder, info = work.read_state(job)
        ensure(info["state"] in work.FINISHED, "请等待成功完成再制图")
        return work.review(folder, info)

    a = get(job_id)
    c = None
    if compare_with:
        info = a["info"]
        _, other = work.read_state(compare_with)
        p = info["parameters"]
        q = other["parameters"]
        ensure(
            info["state"] == other["state"] == "done"
            and info["input_sha256"] == other["input_sha256"]
            and info["runtime_sha256"] == other["runtime_sha256"]
            and p["preset"] != q["preset"]
            and {**p, "preset": q["preset"]} == q,
            "工程风场对照须为同一模型、求解器、来流、迭代上限和剖面，仅网格档不同且全部工况通过",
        )
        c = get(compare_with)
    return a, c


def csv_bytes(rows):
    out = io.StringIO(newline="")
    writer = csv.writer(out, lineterminator="\r\n")
    for row in rows:
        writer.writerow([format(v, ".10g") if isinstance(v, (float, np.floating)) else v for v in row])
    return out.getvalue().encode("utf-8-sig")


def audit(sources):
    yield [
        "任务",
        "网格档",
        "方案",
        "风来自",
        "入口 m/s",
        "标称网格 m",
        "空气单元",
        "剔除气穴单元",
        "有效薄片",
        "薄片最大高差 m",
        "薄片离散面积 m²",
        "挡片设计面积 m²",
        "挡片离散面积 m²",
        "迭代上限",
        "末步",
        "求解器声明收敛",
        "残差限值",
        *[k + " 末步初残差" for k in RES],
        "最后一步局部误差",
        "局部误差限值",
        "累计误差",
        "入口 m³/s",
        "出口 m³/s",
        "出口反流 m³/s",
        "相对通量差",
        "相对通量差限值",
        "限幅记录数",
        "可用于本次对照",
        "耗时 s",
        "模型 SHA256",
        "运行环境 SHA256",
        "速度场 SHA256",
        "压力场 SHA256",
    ]
    for src in sources:
        info = src["info"]
        p = info["parameters"]
        for case in src["cases"]:
            q = case["quality"]
            m = case["mesh"]
            step = q["step"]
            yield [
                info["job"],
                p["preset"],
                case["variant"],
                p["wind_from"],
                p["speed_m_s"],
                m["pitch_m"],
                m["cells"],
                m["excluded_cells"],
                m["active_plates"],
                m["plate_z_error_m"],
                m["plate_mesh_area_m2"],
                m["screen_design_area_m2"],
                m["screen_interface_area_m2"],
                p["iteration_cap"],
                step,
                int(q["solver_reported_convergence"]),
                q["residual_limit"],
                *[q["final_step_initial_residuals"][k] for k in RES],
                q["local_error"],
                q["local_limit"],
                q["cumulative_error"],
                q["inlet_m3_s"],
                q["outlet_m3_s"],
                q["outlet_reverse_m3_s"],
                q["relative_imbalance"],
                q["relative_mass_limit"],
                q["bounding_count"],
                int(q["accepted"]),
                case["seconds"],
                info["input_sha256"],
                info["runtime_sha256"],
                case["outputs"][f"{step}/U"],
                case["outputs"][f"{step}/p"],
            ]


def residuals(sources):
    yield [
        "网格档",
        "方案",
        "步",
        *[k + " 初残差" for k in RES],
        "局部连续性误差",
        "全局连续性误差",
        "累计误差",
    ]
    for src in sources:
        for case, detail in zip(src["cases"], src["data"], strict=True):
            for i, cont in enumerate(detail["continuity"]):
                yield [
                    src["info"]["parameters"]["preset"],
                    case["variant"],
                    i + 1,
                    *[detail["residuals"][var][i] for var in RES],
                    *cont,
                ]


def probes(sources):
    yield [
        "网格档",
        "方案",
        "区域",
        "区内编号",
        "原 X",
        "原 Y",
        "原 Z",
        "空气格编号 0 起",
        "格心 X",
        "格心 Y",
        "格心 Z",
        "Ux m/s",
        "Uy m/s",
        "Uz m/s",
        "p 除以密度 m²/s²",
        "风速 m/s",
        "风速比",
        "较首案差 m/s",
    ]
    for src in sources:
        for case, detail in zip(src["cases"], src["data"], strict=True):
            for g, z in enumerate(detail["probes"]):
                ref = src["data"][0]["probes"][g]["speed"]
                for i, pt in enumerate(z["points"]):
                    yield [
                        src["info"]["parameters"]["preset"],
                        case["variant"],
                        z["name"],
                        i + 1,
                        *pt,
                        z["cell"][i],
                        *z["centre"][i],
                        *z["U"][i],
                        z["p"][i],
                        z["speed"][i],
                        z["ratio"][i],
                        z["speed"][i] - ref[i],
                    ]


def groups(sources):
    yield [
        "网格档",
        "方案",
        "区域",
        "点数",
        "独立空气格",
        "最大水平偏移 m",
        "最大高度偏移 m",
        "点均 m/s",
        "格均 m/s",
        "最小 m/s",
        "P95 m/s",
        "测点峰值 m/s",
        "平均风速比",
        "峰值风速比",
        "峰值点号",
        "点均较首案差 m/s",
        "峰值较首案差 m/s",
    ]
    for src in sources:
        for case in src["cases"]:
            for i, z in enumerate(case["zones"]):
                ref = src["cases"][0]["zones"][i]
                yield [
                    src["info"]["parameters"]["preset"],
                    case["variant"],
                    z["name"],
                    z["n"],
                    z["distinct_cells"],
                    z["max_xy_error_m"],
                    z["max_z_error_m"],
                    z["mean_m_s"],
                    z["cell_mean_m_s"],
                    z["min_m_s"],
                    z["p95_m_s"],
                    z["peak_m_s"],
                    z["mean_ratio"],
                    z["peak_ratio"],
                    z["peak_sample"],
                    z["mean_m_s"] - ref["mean_m_s"],
                    z["peak_m_s"] - ref["peak_m_s"],
                ]


def changes(main, other):
    out = []
    for i, case in enumerate(main["cases"]):
        for j, v in enumerate(case["zones"]):
            b = other["cases"][i]["zones"][j]
            dmain = v["mean_m_s"] - main["cases"][0]["zones"][j]["mean_m_s"]
            dother = b["mean_m_s"] - other["cases"][0]["zones"][j]["mean_m_s"]
            delta = np.abs(main["data"][i]["probes"][j]["speed"] - other["data"][i]["probes"][j]["speed"])
            out.append(
                dict(
                    variant=case["variant"],
                    zone=v["name"],
                    n=v["n"],
                    mean_delta_m_s=v["mean_m_s"] - b["mean_m_s"],
                    peak_delta_m_s=v["peak_m_s"] - b["peak_m_s"],
                    point_mae_m_s=float(np.mean(delta)),
                    max_point_delta_m_s=float(np.max(delta)),
                    effect_m_s=dmain,
                    other_effect_m_s=dother,
                    effect_reversed=(dmain * dother < 0),
                )
            )
    return out


def sensitivity(main, other, delta):
    yield [
        "主网格",
        "对照网格",
        "方案",
        "区域",
        "点数",
        "主减对照均速 m/s",
        "主减对照峰值 m/s",
        "逐点平均绝对差 m/s",
        "逐点最大绝对差 m/s",
        "主网格相对首案均速差 m/s",
        "对照网格相对首案均速差 m/s",
        "变化正负相反",
    ]
    for item in delta:
        yield [main["info"]["parameters"]["preset"], other["info"]["parameters"]["preset"], *item.values()]


def slices(main, index, kind):
    plane = main["data"][index][kind]
    baseline = main["data"][0][kind]
    speed = main["info"]["parameters"]["speed_m_s"]
    axis = "Y" if kind == "plan" else "Z"
    yield [
        "X 格心 m",
        axis + " 格心 m",
        ("Z" if kind == "plan" else "Y") + " 取样层 m",
        "X 宽 m",
        axis + " 宽 m",
        "空气格编号 0 起",
        "Ux m/s",
        "Uy m/s",
        "Uz m/s",
        "p 除以密度 m²/s²",
        "风速 m/s",
        "风速比",
        "较首案差 m/s",
    ]
    v = np.linalg.norm(plane["U"], axis=-1)
    ref = np.linalg.norm(baseline["U"], axis=-1)
    ensure(
        all(np.array_equal(plane[k], baseline[k]) for k in ("ae", "be", "fixed")), "各方案剖切网格不一致"
    )
    dx, dy = np.diff(plane["ae"]), np.diff(plane["be"])
    for j, y in enumerate(plane["b"]):
        for i, x in enumerate(plane["a"]):
            k = plane["cell"][j, i]
            row = [x, y, plane["fixed"], dx[i], dy[j]]
            if k < 0:
                yield [*row, "非流体", *([""] * 7)]
            else:
                delta = v[j, i] - ref[j, i] if baseline["cell"][j, i] >= 0 else ""
                yield [*row, k, *plane["U"][j, i], plane["p"][j, i], v[j, i], v[j, i] / speed, delta]


def products(main, other):
    sources = [main, other] if other else [main]
    tables = {
        "wind_audit.csv": csv_bytes(audit(sources)),
        "wind_residuals.csv": csv_bytes(residuals(sources)),
    }
    names = dict(
        wind_audit="网格、收敛和进出口通量核对表",
        wind_residuals="逐步残差与连续性误差",
        wind_quality="求解收敛与流量核对",
    )
    delta = []
    if main["result"]["accepted"]:
        tables.update(
            {"wind_zones.csv": csv_bytes(groups(sources)), "wind_points.csv": csv_bytes(probes(sources))}
        )
        names.update(
            wind_zones="分区均速和峰值表",
            wind_points="测点与实际采样格心表",
            wind_comparison="各分区风速与方案差值",
        )
        for i, case in enumerate(main["cases"]):
            tag = chr(65 + i)
            prefix = "flow_" + tag
            names[prefix] = f"{tag} · {case['variant']} · 风速平面与剖面"
            for kind, title in (("plan", "1.5 m 水平截面"), ("section", "东西向剖面")):
                stem = f"{prefix}_{kind}"
                names[stem] = f"{tag} · {case['variant']} · {title}逐格数据"
                tables[stem + ".csv"] = csv_bytes(slices(main, i, kind))
        if len(main["cases"]) > 1:
            names["wind_difference"] = "各方案相对首案的风速变化"
        if other:
            delta = changes(main, other)
            names.update(wind_grid_check="两档网格逐区敏感性表", wind_grids="两档网格的均速与变化方向核对")
            tables["wind_grid_check.csv"] = csv_bytes(sensitivity(main, other, delta))
    return tables, names, delta


def board(job_id, compare_with=""):
    import wind_prism_board as charts

    main, other = ready(job_id, compare_with)
    tables, names, delta = products(main, other)
    parent = b.BASE / "exports"
    ensure(parent.resolve() == parent, "制图目录已重定向")
    folder = parent / uuid.uuid4().hex
    folder.mkdir(parents=True)
    made = []
    for name, raw in tables.items():
        work.write(folder / name, raw)
        made.append(folder / name)
    made.extend(charts.render(folder, main, other, delta))
    ensure({f.stem for f in made} == set(names), "工程风场制图文件不完整")
    receipt = dict(
        **model.FLAGS,
        state="rendered",
        export_id=folder.name,
        accepted=main["result"]["accepted"],
        sources=[pin(src) for src in (main, other) if src],
        files={f.name: lm.digest(f) for f in made},
    )
    b.save(folder / "prism.json", receipt)
    note = model.NOTE if receipt["accepted"] else "本组未全部通过质量校核。仅提供收敛诊断，未比较风速。"
    return dict(**receipt, folder=str(folder), note=note, sensitivity=delta)


def pin_sources(owner, src):
    info = src["info"]
    root = work.job_dir(info["job"])
    owner.pin(root / "wind.json")
    for name, key in (
        ("scene.json", "input_sha256"),
        ("params.json", "params_sha256"),
        ("result.json", "result_sha256"),
    ):
        owner.pin(root / name, info[key])
    for i, row in enumerate(src["cases"]):
        owner.pin(root / f"v{i}.json", info["checkpoints"][i])
        for rel, digest in {**row["inputs"], **row["outputs"]}.items():
            owner.pin(root / f"v{i}" / rel, digest)


def collect(owner, run, file):
    import wind_prism_board as charts

    rec = owner.read(file)
    ensure(
        rec["state"] == "rendered"
        and rec["export_id"] == run
        and all(rec.get(k) == v and type(rec.get(k)) is type(v) for k, v in model.FLAGS.items())
        and isinstance(rec["sources"], list)
        and 1 <= len(rec["sources"]) <= 2,
        "工程风场制图回执不符",
    )
    main, other = ready(*(item["job"] for item in rec["sources"]))
    ensure(
        rec["accepted"] is main["result"]["accepted"]
        and rec["sources"] == [pin(src) for src in (main, other) if src],
        "工程风场与来源任务不一致",
    )
    for src in (main, other):
        if src:
            pin_sources(owner, src)
    tables, names, delta = products(main, other)
    with TemporaryDirectory() as tmp:
        regenerated = {p.name: lm.digest(p) for p in charts.render(Path(tmp), main, other, delta)}
    expected = {**regenerated, **{k: lm.sha(v) for k, v in tables.items()}}
    ensure(
        rec["files"] == expected and {Path(k).stem for k in expected} == set(names),
        "工程风场图表与原始文件重新制图不符",
    )
    p = main["info"]["parameters"]
    title = "独立风场试算" if rec["accepted"] else "风场诊断"
    msg = f"{p['preset']} · {p['wind_from']} 来风 {p['speed_m_s']:g} m/s · {len(main['cases'])} 方案。"
    if other:
        msg += f"与 {other['info']['parameters']['preset']} 同点核对。"
    if not rec["accepted"]:
        msg += "未全部通过质量检查，只导出诊断。"
    owner.start(run, "VENT", title, msg + model.NOTE, file)
    for name, digest in rec["files"].items():
        path = file.parent / name
        owner.add(path, digest, names[path.stem], file.parent, chart=True)
