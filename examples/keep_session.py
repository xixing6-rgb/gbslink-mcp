"""Keep one stdio session open for a wind or daylight study, including a resume.

Use the project venv. Default is a read-only preview. A selected job is never
retried silently, and an error/diagnostic result is not treated as success.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parents[1]
JOB = re.compile(r"[0-9a-f]{32}")
DIGEST = re.compile(r"[0-9a-f]{64}")


def options(argv=None):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("kind", choices=["wind", "daylight"])
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("--model", help="JSON filename under models/")
    source.add_argument("--resume", help="interrupted job id (starts a new job on execution)")
    source.add_argument("--status", help="one read-only status query")
    p.add_argument("--execute", metavar="SHA256", help="input_sha256 from preview")
    p.add_argument("--preset")
    p.add_argument("--wind-from", choices=tuple("WENS"))
    p.add_argument("--speed-m-s", type=float)
    p.add_argument("--iteration-cap", type=int)
    p.add_argument("--section-y-m", type=float)
    p.add_argument("--latitude", type=float)
    p.add_argument("--target-pct", type=float)
    args = p.parse_args(argv)
    if args.execute is not None and (args.status is not None or not DIGEST.fullmatch(args.execute)):
        p.error("--execute requires a preview digest and --model or --resume")
    for val in (args.status, args.resume):
        if val is not None and not JOB.fullmatch(val):
            p.error("job id must be 32 lowercase hex digits")
    if args.model is not None and not args.model:
        p.error("model cannot be empty")
    wind = ("wind_from", "speed_m_s", "iteration_cap", "section_y_m")
    daylight = ("latitude", "target_pct")
    names = ("preset", *wind, *daylight)
    allowed = ("preset", *(wind if args.kind == "wind" else daylight)) if args.model else ()
    if any(getattr(args, key) is not None for key in names if key not in allowed):
        p.error("settings only apply to a new model of the chosen kind")
    return args, {key: getattr(args, key) for key in allowed if getattr(args, key) is not None}


def show(data):
    keys = (
        "job",
        "state",
        "phase",
        "parent_job",
        "input_sha256",
        "parameters",
        "preview",
        "reused",
        "remaining",
        "completed",
        "case_index",
        "iteration",
        "seconds",
        "readback_verified",
        "accepted",
        "error",
        "reason",
        "note",
    )
    print(json.dumps({k: data[k] for k in keys if k in data}, ensure_ascii=False), flush=True)


async def run(args, settings, call, pause=asyncio.sleep):
    name = "project_" + args.kind
    status = name + "_status"
    if args.status:
        data = await call(status, job_id=args.status)
        show(data)
        return 0 if data["state"] in {"queued", "running", "done"} else 2
    tool = name + "_resume" if args.resume else name
    params = {"job_id": args.resume} if args.resume else {"model": args.model, **settings}
    preview = await call(tool, **params)
    show(preview)
    if not args.execute:
        return 0
    if preview.get("preview") is not True or preview.get("input_sha256") != args.execute:
        raise ValueError("模型内容已变化，请重新预览。")
    if args.resume and preview.get("parent_job") != args.resume:
        raise ValueError("续算来源不一致。")
    params["expected_sha256"] = args.execute
    data = await call(tool, execute=True, **params)
    show(data)
    job = data.get("job", "")
    if not JOB.fullmatch(job) or job == args.resume or data.get("input_sha256") != args.execute:
        raise ValueError("任务号或输入摘要异常。请核对 native_history，勿重复提交。")
    while True:
        data = await call(status, job_id=job)
        show(data)
        if data.get("job") != job or data.get("input_sha256") != args.execute:
            raise ValueError("状态回执不属于本次任务。")
        if data["state"] not in ("queued", "running"):
            ok = data["state"] == "done" and data.get("readback_verified") is True
            return 0 if ok and (args.kind == "daylight" or data.get("accepted") is True) else 2
        await pause(30)


async def main():
    args, settings = options()
    env = {k: os.environ[k] for k in ("COMSPEC", "SYSTEMROOT", "GBSLINK_SUITE") if k in os.environ}
    server = StdioServerParameters(
        command=sys.executable,
        args=["-X", "utf8", str(ROOT / "server.py")],
        cwd=ROOT,
        env={**env, "PYTHONUTF8": "1"},
    )
    async with stdio_client(server) as (reader, writer):
        async with ClientSession(reader, writer) as session:
            await session.initialize()

            async def call(name, **kw):
                result = await session.call_tool(name, kw)
                if result.is_error:
                    raise RuntimeError(result.content[0].text)
                return result.structured_content or json.loads(result.content[0].text)

            return await run(args, settings, call)


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(main()))
    except KeyboardInterrupt:
        print("会话已停止。请核对任务号与进程状态，勿盲目重跑。", file=sys.stderr)
        raise SystemExit(130)
