# -*- coding: utf-8 -*-
"""共享外部工具执行层测试。"""
from pathlib import Path
import sys
import tempfile
import unittest

from 媒体引擎 import (
    ExternalToolError, ExternalToolNotFoundError,
    ExternalToolProcessError, ExternalToolTimeoutError,
    find_executable, require_executable, run_command,
)


class ExternalToolTests(unittest.TestCase):
    def test_success_returns_stdout_and_stderr_bytes(self):
        result = run_command([
            sys.executable, "-c",
            "import sys; print('hello'); print('note', file=sys.stderr)",
        ])
        self.assertEqual(result.stdout.strip(), b"hello")
        self.assertEqual(result.stderr.strip(), b"note")
        self.assertEqual(result.returncode, 0)

    def test_input_bytes_are_passed_to_process(self):
        result = run_command(
            [sys.executable, "-c", "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"],
            input_bytes=b"media-data",
        )
        self.assertEqual(result.stdout, b"media-data")

    def test_pathlike_arguments_and_cwd_are_supported(self):
        with tempfile.TemporaryDirectory() as directory:
            result = run_command(
                [Path(sys.executable), "-c", "import os; print(os.getcwd())"],
                cwd=Path(directory),
            )
            self.assertEqual(Path(result.stdout.decode().strip()), Path(directory))

    def test_missing_executable_is_reported(self):
        with self.assertRaises(ExternalToolNotFoundError):
            run_command(["/definitely/not/a/real/executable"])

    def test_nonzero_exit_contains_returncode_and_truncated_stderr(self):
        with self.assertRaises(ExternalToolProcessError) as context:
            run_command([
                sys.executable, "-c",
                "import sys; sys.stderr.write('0123456789'); sys.exit(7)",
            ], max_error_chars=5)
        self.assertEqual(context.exception.returncode, 7)
        self.assertEqual(str(context.exception), "56789")
        self.assertEqual(context.exception.stderr, b"0123456789")

    def test_timeout_is_reported(self):
        with self.assertRaises(ExternalToolTimeoutError):
            run_command([sys.executable, "-c", "import time; time.sleep(2)"], timeout=0.05)

    def test_command_string_is_rejected_to_prevent_shell_ambiguity(self):
        with self.assertRaises(TypeError):
            run_command("python -c 'print(1)'")

    def test_shell_metacharacters_are_plain_arguments(self):
        result = run_command([
            sys.executable, "-c", "import sys; print(sys.argv[1])",
            "$(touch SHOULD_NOT_EXIST); echo unsafe",
        ])
        self.assertEqual(result.stdout.decode().strip(), "$(touch SHOULD_NOT_EXIST); echo unsafe")

    def test_executable_lookup(self):
        self.assertIsNotNone(find_executable(Path(sys.executable).name))
        with self.assertRaises(ExternalToolNotFoundError):
            require_executable("definitely-not-a-real-program-123456")

    def test_invalid_timeouts_and_error_limits_are_rejected(self):
        for value in (0, -1, True, float("inf"), float("nan")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    run_command([sys.executable, "-c", "pass"], timeout=value)
        with self.assertRaises(ValueError):
            run_command([sys.executable, "-c", "pass"], max_error_chars=0)


if __name__ == "__main__":
    unittest.main()
