import hashlib
import subprocess
import sys
import time
import traceback

from bridge import BASE, JOBS, read, save, valid

jid = valid(sys.argv[1])
folder = JOBS / jid
info = read(folder / "state.json")
try:
    info["state"] = "running"
    save(folder / "state.json", info)
    task = {"DALI": "light_job.py", "VENT": "wind_job.py", "SUNGRID": "sungrid.py"}[
        read(folder / "params.json")["kind"]
    ]
    with (folder / "solver.log").open("wb") as log:
        subprocess.run(
            [sys.executable, "-X", "utf8", str(BASE / task)],
            check=True,
            timeout=600,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=subprocess.STDOUT,
            cwd=folder,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    read(folder / "result.json")
    raw = [folder / "result.json", folder / "params.json", *folder.glob("*.csv")]
    if task == "wind_job.py":
        raw += [
            folder / "building.stl",
            *[folder / "stl/constant/polyMesh" / x for x in ("points", "faces", "owner", "neighbour")],
        ]
    if task == "sungrid.py":
        raw.append(folder / "scene.json")
    info["hashes"] = {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in raw
    }
    info["state"] = "done"
except Exception as ex:
    info.update(state="error", error=str(ex), log=str(folder / "solver.log"))
    traceback.print_exc()
info["seconds"] = round(time.time() - info["epoch"], 2)
save(folder / "state.json", info)
