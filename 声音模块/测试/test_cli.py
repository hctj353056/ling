# -*- coding: utf-8 -*-
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

MODULE_ROOT = Path(__file__).resolve().parents[1]
MAIN = MODULE_ROOT / "main.py"


class CLITests(unittest.TestCase):
    def test_analyze_command_outputs_json_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            sf.write(source, np.zeros((100, 2)), 44100)
            result = subprocess.run(
                [sys.executable, str(MAIN), "analyze", str(source)],
                cwd=MODULE_ROOT, capture_output=True, text=True, timeout=30,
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
                cwd=MODULE_ROOT, capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(target.is_file())
            payload = json.loads(result.stdout)
            self.assertEqual(payload["output_sample_rate_hz"], 24000)


if __name__ == "__main__":
    unittest.main()
