# -*- coding: utf-8 -*-
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from UDSR.单位模型 import SoundElement, load_element, save_element
from UDSR.合成 import render_element
from UDSR.拟合 import fit_element, fit_noise, fit_sweep


def envelope():
    return {"u": [0.0, 0.5, 1.0], "values": [1.0, 1.0, 1.0]}


class UnitSoundTests(unittest.TestCase):
    def test_legacy_schema_002_loads_and_normalizes_to_003(self):
        element = SoundElement(
            schema_version="unit-sound/0.0.2",
            element_id="legacy",
            model_type="sinusoidal",
            sample_rate=48000,
            duration_s=0.1,
            parameters={
                "partials": [{"frequency_hz": 440, "amplitude": 0.5, "phase_rad": 0}],
                "dc_offset": 0,
                "envelope": envelope(),
            },
        )
        self.assertEqual(element.schema_version, "unit-sound/0.0.3")
        self.assertEqual(element.model_type, "sinusoidal")

    def test_sinusoidal_render_has_expected_shape_and_dtype(self):
        element = SoundElement(
            element_id="tone", model_type="sinusoidal", sample_rate=48000,
            duration_s=0.1,
            parameters={
                "partials": [{"frequency_hz": 440, "amplitude": 0.5, "phase_rad": 0}],
                "dc_offset": 0, "envelope": envelope(),
            },
        )
        audio = render_element(element)
        self.assertEqual(audio.samples.shape, (4800, 1))
        self.assertEqual(audio.dtype, np.dtype("float64"))
        self.assertAlmostEqual(float(np.max(audio.samples)), 0.5, places=3)

    def test_noise_render_is_deterministic(self):
        element = SoundElement(
            element_id="noise", model_type="noise", sample_rate=16000,
            duration_s=0.2,
            parameters={
                "noise_seed": 123, "low_cutoff_hz": 100,
                "high_cutoff_hz": 5000, "envelope": envelope(),
            },
        )
        first = render_element(element).samples
        second = render_element(element).samples
        np.testing.assert_array_equal(first, second)

    def test_sweep_render(self):
        element = SoundElement(
            element_id="sweep", model_type="sweep", sample_rate=16000,
            duration_s=0.2,
            parameters={
                "start_frequency_hz": 200, "end_frequency_hz": 2000,
                "amplitude": 0.3, "phase_rad": 0, "dc_offset": 0,
                "envelope": envelope(),
            },
        )
        audio = render_element(element)
        self.assertEqual(audio.frames, 3200)
        self.assertLessEqual(float(np.max(np.abs(audio.samples))), 0.301)

    def test_fit_and_json_round_trip(self):
        rate = 8000
        t = np.arange(rate, dtype=np.float64) / rate
        samples = 0.4 * np.cos(2 * np.pi * 440 * t)
        element, candidates = fit_element(samples, rate, "synthetic-tone", models=("sinusoidal",))
        self.assertEqual(element.model_type, "sinusoidal")
        self.assertIn("sinusoidal", candidates)
        self.assertLess(element.metrics["nrmse"], 0.15)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "synthetic.单位.json"
            save_element(path, element)
            loaded = load_element(path)
            self.assertEqual(loaded.element_id, element.element_id)
            self.assertEqual(loaded.schema_version, "unit-sound/0.0.3")
            with self.assertRaises(FileExistsError):
                save_element(path, element)

    def test_sweep_fitter_returns_valid_model(self):
        rate = 8000
        duration = 0.5
        t = np.arange(int(rate * duration), dtype=np.float64) / rate
        phase = 2 * np.pi * (300 * t + 0.5 * (1400 - 300) / duration * t * t)
        samples = 0.5 * np.cos(phase)
        element = fit_sweep(samples, rate, "synthetic-sweep")
        self.assertEqual(element.model_type, "sweep")
        rebuilt = render_element(element)
        self.assertEqual(rebuilt.frames, len(samples))
        self.assertTrue(np.isfinite(element.metrics["nrmse"]))

    def test_noise_fitter_returns_valid_model(self):
        rate = 16000
        rng = np.random.default_rng(2026)
        samples = rng.normal(0, 0.2, 4096)
        element = fit_noise(samples, rate, "synthetic-noise", seed=2026)
        self.assertEqual(element.model_type, "noise")
        first = render_element(element).samples
        second = render_element(element).samples
        np.testing.assert_array_equal(first, second)

    def test_unit_fit_and_render_cli(self):
        rate = 8000
        t = np.arange(rate, dtype=np.float64) / rate
        samples = 0.35 * np.cos(2 * np.pi * 440 * t)
        project_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            model = Path(directory) / "tone.单位.json"
            output = Path(directory) / "rendered.wav"
            sf.write(source, samples, rate, subtype="PCM_16")
            fit = subprocess.run(
                [sys.executable, str(project_root / "main.py"), "unit-fit",
                 str(source), str(model), "--model", "sinusoidal"],
                cwd=project_root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(fit.returncode, 0, fit.stderr)
            self.assertTrue(model.is_file())
            render = subprocess.run(
                [sys.executable, str(project_root / "main.py"), "unit-render",
                 str(model), str(output), "--encoding", "FLOAT"],
                cwd=project_root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(render.returncode, 0, render.stderr)
            self.assertTrue(output.is_file())
            self.assertEqual(sf.info(output).samplerate, rate)

    def test_invalid_frequency_and_envelope_are_rejected(self):
        base = {
            "element_id": "bad", "model_type": "sinusoidal",
            "sample_rate": 8000, "duration_s": 0.1,
            "parameters": {
                "partials": [{"frequency_hz": 5000, "amplitude": 0.2, "phase_rad": 0}],
                "envelope": envelope(),
            },
        }
        with self.assertRaises(ValueError):
            SoundElement.from_dict(base)
        base["parameters"]["partials"][0]["frequency_hz"] = 440
        base["parameters"]["envelope"] = {"u": [0, 0.5, 0.4, 1], "values": [1, 1, 1, 1]}
        with self.assertRaises(ValueError):
            SoundElement.from_dict(base)


if __name__ == "__main__":
    unittest.main()
