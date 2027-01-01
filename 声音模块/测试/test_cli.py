# -*- coding: utf-8 -*-
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
MODULE_ROOT = REPOSITORY_ROOT / "声音模块"
MAIN = MODULE_ROOT / "main.py"
ROOT_MAIN = REPOSITORY_ROOT / "main.py"


def clean_environment():
    environment = os.environ.copy()
    environment.pop("PYTHONPATH", None)
    return environment


class CLITests(unittest.TestCase):
    def test_root_help_is_chinese_without_pythonpath_from_other_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(ROOT_MAIN), "-cn", "-帮助"],
                cwd=directory, env=clean_environment(),
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("统一命令行入口", result.stdout)
            self.assertIn("声音", result.stdout)

    def test_root_dispatches_to_sound_chinese_help_from_other_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(ROOT_MAIN), "-cn", "声音", "-帮助"],
                cwd=directory, env=clean_environment(),
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("声音模块", result.stdout)
            self.assertIn("用法:", result.stdout)
            self.assertIn("命令", result.stdout)
            self.assertIn("选项", result.stdout)
            self.assertIn("转换音频格式", result.stdout)

    def test_sound_entry_help_works_from_other_directory_without_pythonpath(self):
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(MAIN), "--help"],
                cwd=directory, env=clean_environment(),
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("声音模块", result.stdout)

    def test_analyze_command_outputs_json_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            sf.write(source, np.zeros((100, 2)), 44100)
            result = subprocess.run(
                [sys.executable, str(MAIN), "analyze", str(source)],
                cwd=directory, env=clean_environment(),
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            metadata = json.loads(result.stdout)
            self.assertEqual(metadata["sample_rate_hz"], 44100)
            self.assertEqual(metadata["channels"], 2)

    def test_convert_command_creates_requested_output(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            target = Path(directory) / "target.flac"
            sf.write(source, np.zeros((1000, 2)), 48000)
            result = subprocess.run(
                [sys.executable, str(MAIN), "convert", str(source), str(target),
                 "--sample-rate", "24000"],
                cwd=directory, env=clean_environment(),
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(target.is_file())
            payload = json.loads(result.stdout)
            self.assertEqual(payload["output_sample_rate_hz"], 24000)


if __name__ == "__main__":
    unittest.main()
