"""Validate local source provenance before a VENT chart is included in a new delivery."""

from __future__ import annotations

import csv
import hashlib
import io
import math
from pathlib import Path

import bridge as b
import handoff as h
import vent_native as v
import wind_audit as audit
import wind_quality as qa
import wind_reference
from verify_package import ensure

MISMATCH = "通风来源、诊断值或结果清单有变化，请从原参数记录重新核对"
SECTION = "截面 CSV 与风场工况或统计值不相符"


def require(ok):
    ensure(ok, MISMATCH)


def close(a, b):
    return math.isclose(a, b, abs_tol=1e-10, rel_tol=1e-10)


def check_shapes(polygons, weights, item):
    import numpy as np
    import shapely as geo

    # Sharing a point is valid. A duplicate, overlapping region or misaligned edge
    # invalidates the footprint, even if the sum of the supplied weights is correct.
    shapes = geo.from_wkt(polygons, on_invalid="ignore")
    types = geo.get_type_id(shapes)
    ensure(
        len(shapes) == item["section"]["section_cells"]
        and np.isin(types, (3, 6)).all()
        and int((types == 6).sum()) == item.get("contour", {}).get("multi_part_cells", 0)
        and not geo.is_empty(shapes).any()
        and not geo.has_z(shapes).any()
        and geo.is_valid(shapes).all()
        and not geo.get_num_interior_rings(geo.get_parts(shapes)).any()
        and np.allclose(geo.area(shapes), weights, atol=1e-8, rtol=1e-8)
        and geo.coverage_is_valid(shapes),
        SECTION,
    )
    if "xy_bounds_m" in item["section"]:
        ensure(
            np.allclose(geo.total_bounds(shapes), item["section"]["xy_bounds_m"], atol=1e-8, rtol=1e-10),
            SECTION,
        )


def check_section(path, item, cap, run=None):
    summary = item["section"]
    polygons, weights = [], []
    changes = []
    base = None
    if run:
        from wind_sections import load

        work = v.recovery_path(run, item["case"], cap)
        step = str(item["iteration"])
        actual_u = load(work / step / "U", item["field_velocity"]["sha256"])
        actual_p = load(work / step / "p", item["field_pressure"]["sha256"])
        require(len(actual_u) == len(actual_p) == item["cells"])
    if "speed_change" in summary:
        import wind_delta

        require(run and cap and "baseline_u_sha256" in item)
        base = wind_delta.original_velocity(run, item)
    area, speed, pressure = 0.0, 0.0, 0.0
    seen = set()
    lo, hi = math.inf, -math.inf
    plo, phi = math.inf, -math.inf
    with path.open(encoding="utf-8-sig", newline="") as stream:
        for line in csv.DictReader(stream):
            cell = int(line["cell_id"])
            weight = float(line["area_m2"])
            u = float(line["speed_m_s"])
            p = float(line["p_m2_s2"])
            magnitude = math.hypot(*(float(line["U" + axis + "_m_s"]) for axis in "xyz"))
            ensure(
                line["case"] == item["case"]
                and line["iteration"] == str(item["iteration"])
                and line["cap"] == str(cap or "original")
                and line["solver_reported_convergence"] == str(item["solver_reported_convergence"])
                and 0 <= cell < item["cells"]
                and cell not in seen
                and 0 < weight < math.inf
                and math.isfinite(u)
                and math.isfinite(p)
                and close(magnitude, u)
                and float(line["z_m"]) == summary["z_m"]
                and line["polygon_xy_m"].startswith(("POLYGON ((", "MULTIPOLYGON (((")),
                SECTION,
            )
            seen.add(cell)
            polygons.append(line["polygon_xy_m"])
            weights.append(weight)
            if run:
                ensure(
                    all(
                        float(line[f"U{axis}_m_s"]) == component
                        for axis, component in zip("xyz", actual_u[cell], strict=True)
                    )
                    and p == actual_p[cell],
                    SECTION,
                )
            if base is not None:
                old = math.hypot(*base[cell])
                ensure(
                    int(line["baseline_iteration"]) == item["baseline_iteration"]
                    and old == float(line["baseline_speed_m_s"])
                    and u - old == float(line["delta_speed_m_s"]),
                    SECTION,
                )
                changes.append((weight, old, u))
            area += weight
            speed += weight * u
            pressure += weight * p
            lo, hi = min(lo, u), max(hi, u)
            plo, phi = min(plo, p), max(phi, p)
    ensure(len(seen) == summary["section_cells"] and area > 0 and close(area, summary["area_m2"]), SECTION)
    check_shapes(polygons, weights, item)
    if base is not None:
        ensure(wind_delta.summarise(changes) == summary["speed_change"], SECTION)
    for name, a, bottom, top in (
        ("speed_m_s", speed, lo, hi),
        ("kinematic_pressure_m2_s2", pressure, plo, phi),
    ):
        data = summary[name]
        ensure(
            close(data["area_mean"], a / area) and data["minimum"] == bottom and data["maximum"] == top,
            SECTION,
        )


def check_case(bundle, run, cap, origin, item, original):
    name = origin["case"]
    require(
        origin["matched"] is True
        and item["case"] == name
        and (str(origin["season"]), item["season"]) == qa.SEASONS[name[-1]]
        and item["wind_speed_m_s"] == qa.number(origin["speed"])
        and item["direction_deg"] == qa.number(origin["direction"])
        and item["ini_sha256"] == origin["ini_sha256"]
        and item["queue_state"] == origin["state"]
        and item["queue_cells"] == origin.get("queue_cells")
        and item["state"] == "diagnosed"
        and item.get("iteration_cap", 0) == cap
        and item["native_verified"] is False
        and item["simulation_verified"] is False
    )
    path = h.case_path("VENT", original["drawing"])
    src = path.parent / "ov_cases" / path.stem / name
    require(src in v.folders(path) and v.manifest(src) == original["inputs"][name])
    bundle.pin(src / "paras.fcmn.ini", origin["ini_sha256"])
    for rel, stamp in original["inputs"][name].items():
        bundle.pin(src / rel, stamp)
    if (src / "log.txt.StaInfo").is_file():
        bundle.pin(src / "log.txt.StaInfo")
    work = v.recovery_path(run, name, cap)
    bundle.pin(work / "state.json")
    result = v.recover(run, name, iteration_cap=cap)
    require(
        result["state"] == "fields_read"
        and result["iteration"] == item["iteration"]
        and item["field_velocity"] == result["velocity"]
        and item["field_pressure"] == result["pressure"]
        and result["velocity"]["count"] == result["pressure"]["count"] == item["cells"]
        and item["solver_files_bound_at_run"] == ("solver_files" in result)
    )
    proofs = v.evidence_hashes(work, result)
    require(proofs == item["solver_files"] and (work / "solver.log").stat().st_size <= qa.MAX_LOG)
    for rel, sha in proofs.items():
        bundle.pin(work / rel, sha)
    raw = (work / "solver.log").read_bytes()
    verify, rows, series = qa.history(raw, result["iteration"])
    if "residual_reference" in item:
        require(wind_reference.compare(work, proofs, series) == item["residual_reference"])
    require(all(item[k] == value for k, value in verify.items()))
    mesh_log = raw
    controls = dict(original["inputs"][name])
    if cap:
        base = v.recovery_path(run, name)
        bundle.pin(base / "state.json")
        initial = v.recover(run, name)
        require(initial["state"] == "fields_read" and initial["iteration"] == item["baseline_iteration"])
        hashes = v.evidence_hashes(base, initial)
        if "checkpoint" in item:
            recheck = qa.checkpoint(work, initial["iteration"], hashes)
            require(recheck == item["checkpoint"])
            for kind, stamp in recheck["sha256"].items():
                bundle.pin(work / str(initial["iteration"]) / kind, stamp)
        if "baseline_u_sha256" in item:
            require(hashes[f"{initial['iteration']}/U"] == item["baseline_u_sha256"])
        require(
            hashes == result["comparison"]["baseline_files"]
            and hashes["solver.log"] == item["baseline_log_sha256"]
            and (base / "solver.log").stat().st_size <= qa.MAX_LOG
            and all(sha == hashes[rel] for rel, sha in proofs.items() if rel.startswith("constant/polyMesh/"))
        )
        for rel, sha in hashes.items():
            bundle.pin(base / rel, sha)
        control = (base / "system/controlDict").read_bytes()
        require(hashes["system/controlDict"] == controls["system/controlDict"])
        controls["system/controlDict"] = hashlib.sha256(
            v.change_cap(control, initial["iteration"], cap)
        ).hexdigest()
        mesh_log = (base / "solver.log").read_bytes()
        first, old, _ = qa.history(mesh_log, initial["iteration"])
        require(
            not first["solver_reported_convergence"]
            and item["baseline_reported_convergence"] is False
            and item["baseline_residuals_match"]
            == (old == [r for r in rows if r["step"] <= initial["iteration"]])
        )
    for rel, stamp in controls.items():
        if rel != "constant/polyMesh/boundary":
            bundle.pin(work / rel, stamp)
    if "mesh_audit" in item:
        require(audit.inspect(mesh_log, work, result, src, origin["ini_sha256"]) == item["mesh_audit"])


def validate(bundle, rec, folder):
    run = b.valid(rec["run"])
    original = bundle.read(b.BASE / "studies" / run / "parameters.json")
    require(
        original.get("dwg_sha256")
        and original.get("inputs")
        and rec["simulation_verified"] is False
        and rec["native_verified"] is False
    )
    bundle.pin(h.case_path("VENT", original["drawing"]), original["dwg_sha256"])
    inputs = sorted(v.status(run)["cases"], key=lambda r: list(qa.SEASONS).index(r["case"][-1]))
    if "selected_case" in rec:
        require(rec["source_cases"] == len(inputs) and len(rec["recoveries"]) == 1)
        inputs = [item for item in inputs if item["case"] == rec["selected_case"]]
    records = rec["recoveries"]
    cap = rec["iteration_cap"]
    require(
        len(inputs) == len(records) == rec["diagnosed"]
        and len({r["case"][-1] for r in inputs}) == len(records)
    )
    for before, item in zip(inputs, records, strict=True):
        check_case(bundle, run, cap, before, item, original)
    names = {Path(e["file"]).name for e in rec["outputs"]}
    suffix = f"_limit_{cap}" if cap else ""
    have_mesh = all("mesh_audit" in item for item in records)
    have_reference = all(item.get("residual_reference") for item in records)
    have_section = any("section" in item for item in records)
    delta = any("speed_change" in item.get("section", {}) for item in records)
    if delta:
        require(
            cap and all("speed_change" in item["section"] and "baseline_u_sha256" in item for item in records)
        )
    want_csv = any(name.endswith(".csv") for name in names)
    want_board = any(name.endswith((".png", ".svg")) for name in names)
    expected = set()
    if have_section:
        require(
            all(
                "section" in item and item["section"]["z_m"] == records[0]["section"]["z_m"]
                for item in records
            )
        )
    if want_csv:
        expected.add("wind_residuals" + suffix + ".csv")
        if have_reference:
            file = "wind_reference" + suffix + ".csv"
            expected.add(file)
            bundle.pin(folder / file, hashlib.sha256(wind_reference.csv_bytes(records)).hexdigest())
        if have_mesh:
            file = "wind_checks" + suffix + ".csv"
            expected.add(file)
            stream = io.StringIO(newline="")
            rows = audit.table(records)
            writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
            bundle.pin(folder / file, hashlib.sha256(stream.getvalue().encode("utf-8-sig")).hexdigest())
        if have_section:
            for item in records:
                file = "section_" + item["case"] + ".csv"
                expected.add(file)
                bundle.pin(folder / file)
                check_section(folder / file, item, cap, run)
    if want_board:
        types = ["residuals"]
        if have_reference:
            types.append("reference")
        if have_mesh:
            types.append("checks")
        if have_section:
            types.extend(("speed", "pressure"))
        if delta:
            types.append("delta")
        expected.update(
            "wind_" + t + suffix + ext
            for t in types
            for ext in (".svg", ".png")
            if ext == ".svg" or any(n.endswith(".png") for n in names)
        )
    require(expected == names)
