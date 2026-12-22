"""Fixed Radiance recipes over validated numeric geometry. Never accept a .rad, expression or command."""

from __future__ import annotations

import math
import os
import re
import subprocess

import light_model as model
from verify_package import ensure

FILES = ("bin/gensky.exe", "bin/oconv.exe", "bin/rtrace.exe", "lib/rayinit.cal", "lib/skybright.cal")
SKY_ARGS = ["3", "21", "12", "-c", "-B", "100", "-g", "0", "-a", "36", "-o", "0", "-m", "0"]
SEASONS = (("winter", -23.44), ("summer", 23.44))
CLOCK = tuple("T%02d%02d" % divmod(t, 60) for t in range(545, 900, 10))
STEPS = len(CLOCK)
TARGET = 100
DIAGNOSTIC = 128
# skybright.cal in this distribution softly blends sky and ground near the horizon.
DOME = "skyfunc glow emission\n0\n0\n4 1 1 1 0\nemission source sky\n0\n0\n4 0 0 1 180\n"


def runtime(root):
    return {f: model.digest(model.plain(root / f, (root / f).parent)) for f in FILES}


def normal(t):
    r = ((1.52 - 1) / (1.52 + 1)) ** 2
    return 2 * t / ((1 - r) ** 2 + math.sqrt((1 - r) ** 4 + 4 * r * r * t * t))


def sky_description(raw):
    lines = [x for x in raw.splitlines() if x.strip() and not x.lstrip().startswith(b"#")]
    flat = b" ".join(lines).split()
    ensure(
        len(flat) == 11 and flat[:9] == b"void brightfunc skyfunc 2 skybr skybright.cal 0 3 2".split(),
        "gensky 未返回约定的阴天分布",
    )
    try:
        z, g = map(float, flat[9:])
    except (ValueError, OverflowError) as exc:
        raise ValueError("天空参数异常") from exc
    ensure(40 < z < 42 and g == 0, "天空亮度或地面设定异常")
    return f"void brightfunc skyfunc\n2 skybr skybright.cal\n0\n3 2 {z} 0\n" + DOME


def scene(d, which, sky):
    # Only numbers, internal indices, controlled primitive types and one vetted sky function get emitted.
    yield sky
    for i, (kind, x) in enumerate(d["materials"]):
        if kind == "diffuse":
            yield f"void plastic m{i}\n0\n0\n5 {x} {x} {x} 0 0\n"
        else:
            v = normal(x)
            yield f"void glass m{i}\n0\n0\n3 {v} {v} {v}\n"
    face = 0
    for geom in (d["base"], d["variants"][which]["mesh"]):
        vs = [" ".join(str(float(x)) for x in p) for p in geom["vertices"]]
        for m, a, b, c in geom["triangles"]:
            yield f"m{m} polygon p{face}\n0\n0\n9 {vs[a]} {vs[b]} {vs[c]}\n"
            face += 1


def sun_vectors(latitude, dec):
    phi = math.radians(latitude)
    d = math.radians(dec)
    for i in range(STEPS):
        h = math.radians((i + 0.5) * 2.5 - 45)
        yield (
            -math.cos(d) * math.sin(h),
            math.cos(phi) * math.sin(d) - math.sin(phi) * math.cos(d) * math.cos(h),
            math.sin(phi) * math.sin(d) + math.cos(phi) * math.cos(d) * math.cos(h),
        )


def combine(pts, vecs):
    return "".join("%.9g %.9g %.9g %.10f %.10f %.10f\n" % (*pt, *v) for pt in pts for v in vecs).encode(
        "ascii"
    )


def parse_rgb(raw, count):
    data = raw.splitlines()
    ensure(len(data) == count + 2, "室内测点或室外参照读数数量不符")
    values = []
    for line in data:
        cols = line.split()
        ensure(len(cols) == 3, "辐照度通道数量不符")
        rgb = list(map(float, cols))
        ensure(
            all(math.isfinite(v) and 0 <= v <= 200 for v in rgb) and max(rgb) - min(rgb) < 1e-4,
            "中性场景通道异常或读数越界",
        )
        values.append(rgb[0])
    refs = [values[0], values[-1]]
    ensure(
        all(abs(v - TARGET) < 2 for v in refs) and abs(refs[0] - refs[1]) < 1,
        "无遮挡水平参照偏离设定或前后不一致",
    )
    return refs, values[1:-1]


def diagnostics(raw, n, face_count):
    # -os gives the FIRST surface, even at glass, independently of its transmittance.
    arr = hits(raw, n * DIAGNOSTIC, face_count)
    return [sum(arr[i : i + DIAGNOSTIC]) for i in range(0, len(arr), DIAGNOSTIC)]


def hits(raw, n, faces):
    tokens = raw.split()
    ensure(len(tokens) == n, "首个交点的数量不符")
    ensure(
        all(x == b"sky" or (re.fullmatch(rb"p[0-9]{1,7}", x) and int(x[1:]) < faces) for x in tokens),
        "射线未命中天空或已知表面",
    )
    return [int(t == b"sky") for t in tokens]


def audit_vectors():
    for i in range(DIAGNOSTIC):
        z = (i + 0.5) / DIAGNOSTIC
        a = (i + 0.5) * math.pi * (3 - math.sqrt(5))
        r = math.sqrt(1 - z * z)
        yield r * math.cos(a), r * math.sin(a), z


TRACE_NOTE = "计算过程、场景或测点与回执不符"
SIGHT = ["-h", "-ab", "0", "-os", "view.oct"]


def trace_args(params):
    ad = params["ad"]
    return [
        "-h",
        "-I+",
        "-aa",
        "0",
        "-ab",
        str(params["ab"]),
        "-ad",
        str(ad),
        "-as",
        str(ad // 4),
        "-lw",
        format(0.1 / ad, ".11g"),
        "-u-",
        "view.oct",
    ]


def check_trace(d, result, params, zref):
    """Bind stored RGB, per-case calls and octree inputs to a freshly serialized source. Do not run it."""
    sky = result["sky"]
    ensure(
        isinstance(sky, str)
        and sky.endswith(DOME)
        and len(sky) < 240
        and sky.isascii()
        and sky == sky_description(sky[: -len(DOME)].encode("ascii")),
        TRACE_NOTE,
    )
    ensure(
        isinstance(result["version"], str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9. +_-]{0,49}", result["version"]),
        TRACE_NOTE,
    )
    calls = result["calls"]
    ensure(isinstance(calls, list) and len(calls) >= 2, TRACE_NOTE)

    def sha(value):
        return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)

    for c in calls:
        ensure(
            isinstance(c, dict)
            and set(c) == {"command", "input", "output", "stderr", "exit"}
            and type(c["exit"]) is int
            and c["exit"] == 0
            and all(sha(c[k]) for k in ("input", "output", "stderr")),
            TRACE_NOTE,
        )
    ensure(
        calls[0]["command"] == ["rtrace", "-version"]
        and calls[1]["command"] == ["gensky", *SKY_ARGS]
        and calls[0]["input"] == calls[1]["input"] == model.sha(b""),
        TRACE_NOTE,
    )
    sensors = [p for g in d["zones"] for p in g["points"]]
    out = [p for g in d["outdoor"] for p in g["points"]]
    ref = [0, 0, zref]
    samples = model.sha(combine([ref, *sensors, ref], [(0, 0, 1)]))
    first = model.sha(combine(sensors, list(audit_vectors())))
    checks = [(["rtrace", *SIGHT], first), (["rtrace", *trace_args(params)], samples)]
    if out:
        for _, dec in SEASONS:
            vectors = [v for v in sun_vectors(params["latitude"], dec) if v[2] > 1e-8]
            if vectors:
                for j in range(0, len(out), 1500):
                    checks.append((["rtrace", *SIGHT], model.sha(combine(out[j : j + 1500], vectors))))
    count = len(checks) + 1
    ensure(len(calls) == 2 + count * len(d["variants"]), TRACE_NOTE)
    for i, item in enumerate(result["cases"]):
        start = 2 + i * count
        group = calls[start : start + count]
        if "calls" in item:
            ensure(item["calls"] == group, TRACE_NOTE)
        source = model.sha("".join(scene(d, i, sky)).encode("ascii"))
        ensure(
            group[0]["command"] == ["oconv", "-f", "-"]
            and group[0]["input"] == source == item["scene_sha256"]
            and group[0]["output"] == item["oct_sha256"]
            and group[2]["output"] == item["files"][f"v{i}.rgb"],
            TRACE_NOTE,
        )
        for c, (argv, identity) in zip(group[1:], checks, strict=True):
            ensure(c["command"] == argv and c["input"] == identity, TRACE_NOTE)


class Engine:
    def __init__(self, root, folder, expected):
        self.root = root
        self.folder = folder
        self.expected = expected
        self.calls = []
        self.env = dict(os.environ, RAYPATH=(root / "lib").as_posix())
        ensure(runtime(root) == expected, "求解器或函数库已变更")
        version = self.run("rtrace", ["-version"]).decode("ascii").strip()
        ensure(re.fullmatch(r"[A-Za-z0-9. +_-]{1,50}", version), "未知的 Radiance 版本回执")
        self.version = version
        self.sky = sky_description(self.run("gensky", SKY_ARGS))

    def run(self, name, args, stdin=b""):
        rel = "bin/" + name + ".exe"
        ensure(rel in FILES and model.digest(self.root / rel) == self.expected[rel], "求解程序发生变化")
        cp = subprocess.run(
            [str(self.root / rel), *args],
            input=stdin,
            capture_output=True,
            cwd=self.folder,
            env=self.env,
            timeout=2700,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.calls.append(
            {
                "command": [name, *args],
                "input": model.sha(stdin),
                "output": model.sha(cp.stdout),
                "stderr": model.sha(cp.stderr),
                "exit": cp.returncode,
            }
        )
        with (self.folder / "trace.log").open("ab") as f:
            f.write(name.encode("ascii") + b"\n" + cp.stderr)
        ensure(cp.returncode == 0, f"{name} 退出码 {cp.returncode}，详见 trace.log")
        ensure(
            not re.search(rb"\b(?:fatal|error|syntax|undefined|system|overflow)\b", cp.stderr, re.I),
            f"{name} 给出异常诊断，请检查 trace.log",
        )
        return cp.stdout

    def compile(self, d, i):
        # Feed the scene over stdin. Use a frozen octree, no runtime reference to a writable scene.
        src = "".join(scene(d, i, self.sky)).encode("ascii")
        ensure(not any(row.startswith(b"!") for row in src.splitlines()), "无效场景行")
        octree = self.run("oconv", ["-f", "-"], src)
        ensure(len(octree) > 64 and octree.startswith(b"#?RADIANCE"), "未得到冻结的八叉树")
        with (self.folder / "view.oct").open("xb") as f:
            f.write(octree)
        return model.sha(src), model.sha(octree)

    def visible(self, pts, vecs):
        return self.run("rtrace", SIGHT, combine(pts, vecs))

    def check_rooms(self, pts, face_count):
        return diagnostics(self.visible(pts, list(audit_vectors())), len(pts), face_count)

    def trace(self, sensors, zref, params):
        ref = [0, 0, zref]
        args = trace_args(params)
        return self.run("rtrace", args, combine([ref, *sensors, ref], [(0, 0, 1)]))

    def sunlight(self, pts, face_count, latitude, dec):
        vectors = list(sun_vectors(latitude, dec))
        lit = [i for i, v in enumerate(vectors) if v[2] > 1e-8]
        if not lit:
            return b"0" * len(pts) * STEPS
        values = bytearray(b"0" * len(pts) * STEPS)
        for i in range(0, len(pts), 1500):
            batch = pts[i : i + 1500]
            ray = self.visible(batch, [vectors[j] for j in lit])
            flags = hits(ray, len(batch) * len(lit), face_count)
            for k, v in enumerate(flags):
                if v:
                    values[(i + k // len(lit)) * STEPS + lit[k % len(lit)]] = 49
        return bytes(values)
