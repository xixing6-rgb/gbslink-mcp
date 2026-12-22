"""Domain failures should reach the client; local exception data should not."""

import inspect
import unittest

from mcp.server.mcpserver.exceptions import ToolError

from tool_validation import explain, public_message


class ToolValidation(unittest.TestCase):
    def test_decorator_preserves_schema(self):
        def f(module: str, run: str = "") -> dict:
            """Test."""
            return {"module": module, "run": run}

        call = explain(f)
        self.assertEqual(f.__name__, call.__name__)
        self.assertEqual(inspect.signature(call), inspect.signature(f))
        self.assertEqual(call("TEST"), {"module": "TEST", "run": ""})

    def test_known_validation_reaches_mcp(self):
        @explain
        def choose():
            raise ValueError("第 2 项无法归档。转换回执缺少页数，请用原文稿重新转换")

        with self.assertRaisesRegex(ToolError, "第 2 项.*页数"):
            choose()

    def test_unreviewed_text_never_mixed_into_recovery_hint(self):
        secret = "local test only"
        error = ValueError(f"第 1 项无法归档。{secret}\nreport")
        public = public_message(error)
        self.assertIn("第 1 项", public)
        self.assertIn("native_history", public)
        self.assertNotIn(secret, public)
        self.assertFalse(public_message(ValueError(secret)))
        self.assertFalse(
            public_message(ValueError("第 7 项无法归档。\n" + secret + " / hidden")).endswith(
                secret + " / hidden"
            )
        )

    def test_unexpected_error_keeps_default_mcp_handling(self):
        @explain
        def fail():
            raise ValueError("private message")

        with self.assertRaises(ValueError):
            fail()
