"""Read-only installation and process summary. Never start CAD or print window content."""

from __future__ import annotations

import argparse
from importlib import metadata
from packaging.requirements import Requirement
import sys

import bridge as b
import cad_runtime as runtime
from native_params import capabilities


def dependencies():
    result = []
    for line in (b.BASE / "requirements.txt").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        spec = Requirement(line)
        if spec.marker and not spec.marker.evaluate():
            continue
        name, wanted = spec.name, str(spec.specifier)
        try:
            actual = metadata.version(name)
        except metadata.PackageNotFoundError:
            actual = None
        result.append(
            dict(
                package=name,
                required=wanted,
                actual=actual,
                matches=actual is not None and actual in spec.specifier,
            )
        )
    return result


def inspect(module="", drawing=""):
    audit = runtime.doctor(module, drawing, probe=True)
    rows = []
    for raw in audit["modules"]:
        m = raw["module"]
        cfg = capabilities(m)
        # Deliberately omit raw titles, account details, file paths, PIDs and session identifiers.
        rows.append(
            dict(
                module=m,
                state=raw["state"],
                installed=raw["installed"],
                name=b.CAT[m]["name"],
                shortcut=raw["shortcut_found"],
                processes=len(raw["pids"]),
                identities=raw["identities"],
                active_command=raw.get("cad_command"),
                idle=raw.get("cad_idle"),
                missing=raw["missing_components"],
                missing_for_report=raw["report_components_missing"],
                plugin=raw["plugin_loaded"],
                next_step=raw["next_step"],
                menu_count=len(b.CAT[m]["actions"]),
                parameter_menus=[p["dialog"] for p in cfg["parameters"] if p["menu_detected"]],
                report_menu=cfg["report"]["menu_detected"],
                report_route=cfg["report"]["menu"],
                calculation_route=cfg["report"]["calculation_route"],
            )
        )
    dll = b.BASE / "native/GBSLink.dll"
    inputs = [b.BASE / "native" / x for x in ("Catalog.cs", "Link.cs", "DrawingExport.cs", "SunGrid.cs")]
    fresh = dll.is_file() and all(
        p.is_file() and p.stat().st_mtime_ns <= dll.stat().st_mtime_ns for p in inputs
    )
    for stem, source in (("GBSParameters", "ParameterModules"), ("GBSSunTables", "SunTables")):
        lib, code = dll.with_name(stem + ".dll"), dll.with_name(source + ".cs")
        fresh = fresh and lib.is_file() and code.is_file() and code.stat().st_mtime_ns <= lib.stat().st_mtime_ns
    return dict(
        python=sys.version.split()[0],
        dependencies=dependencies(),
        modules=rows,
        installed=audit["installed"],
        plugin_build_current=fresh,
        native_verified=False,
    )


def main():
    args = argparse.ArgumentParser()
    args.add_argument("--module", default="")
    args.add_argument("--drawing", default="")
    opts = args.parse_args()
    result = inspect(opts.module, opts.drawing)
    print("GBSLink   /   本机只读诊断")
    print(
        "Python",
        result["python"],
        "   安装模块",
        result["installed"],
        "   插件编译状态",
        "当前" if result["plugin_build_current"] else "缺失或需要更新",
    )
    for row in result["modules"]:
        print(f"{row['module']:5} {row['state']:24}  {row['name']}   菜单 {row['menu_count']}")
        if row["installed"]:
            for item in [row["report_route"], *row["calculation_route"]]:
                if not item["matched"]:
                    print("      报告入口待复核", item["command"], item["label"])
        if row["state"] not in ("not_running", "not_installed"):
            print("      " + row["next_step"])
    missing = [d["package"] for d in result["dependencies"] if not d["matches"]]
    if missing:
        print("依赖不匹配", ", ".join(missing))
    if missing or (result["installed"] and not result["plugin_build_current"]):
        print("请先保存工作并结束已加载旧版插件的测试会话，再运行 01-setup.cmd。")
    b.save(b.BASE / "diagnostics.local.json", result)
    print("已保存 diagnostics.local.json。结果仅用于诊断，不代表模拟已完成。")


if __name__ == "__main__":
    main()
