"""The example must not detach, re-submit, or turn a diagnostic into a success."""

from __future__ import annotations

import contextlib
import io
import unittest
from unittest.mock import AsyncMock

from examples import keep_session as cli

JOB = "1" * 32
CHILD = "2" * 32
SHA = "a" * 64


class KeepSession(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))
        self.enterContext(contextlib.redirect_stderr(io.StringIO()))
        self.preview = dict(preview=True, input_sha256=SHA, parent_job=JOB)
        self.active = dict(state="running", job=CHILD, input_sha256=SHA)

    def test_incompatible_settings(self):
        for args in (
            ["wind", "--model", "m.json", "--latitude", "35"],
            ["daylight", "--resume", JOB, "--preset", "study"],
            ["wind", "--status", JOB, "--execute", SHA],
            ["wind", "--resume", "bad"],
            ["wind", "--model", "m.json", "--execute", "bad"],
        ):
            with self.subTest(args=args), self.assertRaises(SystemExit):
                cli.options(args)

    async def test_no_start_without_digest(self):
        for kind in ("wind", "daylight"):
            call = AsyncMock(return_value=self.preview)
            self.assertEqual(await cli.run(*cli.options([kind, "--resume", JOB]), call), 0)
            call.assert_awaited_once_with(f"project_{kind}_resume", job_id=JOB)

    async def test_preflight_drift(self):
        for pin in ({"input_sha256": "f" * 64}, {"parent_job": CHILD}, {"preview": False}):
            call = AsyncMock(return_value={**self.preview, **pin})
            with self.assertRaises(ValueError):
                await cli.run(*cli.options(["wind", "--resume", JOB, "--execute", SHA]), call)
            self.assertEqual(call.await_count, 1)

    async def test_resume_wait_and_readback(self):
        for kind in ("wind", "daylight"):
            done = {**self.active, "state": "done", "readback_verified": True, "accepted": True}
            call = AsyncMock(side_effect=[self.preview, self.active, self.active, done])
            delay = AsyncMock()
            code = await cli.run(*cli.options([kind, "--resume", JOB, "--execute", SHA]), call, delay)
            self.assertEqual(code, 0)
            self.assertEqual(call.await_count, 4)
            self.assertEqual(
                call.await_args_list[1].kwargs, dict(job_id=JOB, expected_sha256=SHA, execute=True)
            )
            self.assertEqual(call.await_args_list[-1].kwargs, dict(job_id=CHILD))
            delay.assert_awaited_once_with(30)

    async def test_diagnostic_or_unverified(self):
        for final in (
            {"state": "diagnostic"},
            {"state": "worker_interrupted"},
            {"state": "done", "readback_verified": False},
            {"state": "done", "readback_verified": True, "accepted": False},
        ):
            call = AsyncMock(side_effect=[self.preview, self.active, {**self.active, **final}])
            code = await cli.run(*cli.options(["wind", "--model", "m.json", "--execute", SHA]), call)
            self.assertEqual(code, 2)
            self.assertEqual(call.await_count, 3)

    async def test_rejects_cross_run_result(self):
        call = AsyncMock(side_effect=[self.preview, self.active, {**self.active, "job": JOB}])
        with self.assertRaises(ValueError):
            await cli.run(*cli.options(["daylight", "--resume", JOB, "--execute", SHA]), call)
