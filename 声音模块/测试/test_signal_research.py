# -*- coding: utf-8 -*-
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from 核心.数据模型 import AudioData
from 核心.异常 import AudioIntegrityError
from 信息研究.切比雪夫 import (
    error_metrics, fit_piecewise_chebyshev, load_chebyshev_model,
    reconstruct_piecewise_chebyshev, save_chebyshev_model,
)
from 信息研究.修复 import propose_isolated_repairs
from 信息研究.瞬态 import detect_transients
from 信息研究.提取 import extract_transient_clips


class SignalResearchTests(unittest.TestCase):
    def test_chebyshev_model_round_trip(self):
        rate = 8000
        t = np.arange(2400, dtype=np.float64) / rate
        x = 0.6*np.cos(2*np.pi*440*t) + 0.1*np.sin(2*np.pi*120*t)
        audio = AudioData(x, rate)
        rebuilt, model, metrics = fit_piecewise_chebyshev(audio, 0.01, 7)
        self.assertEqual(rebuilt.frames, len(x))
        self.assertEqual(len(model["segment_lengths"]), 30)
        self.assertTrue(np.isfinite(metrics["relative_rmse"]))
        direct = reconstruct_piecewise_chebyshev(model)
        np.testing.assert_allclose(direct, rebuilt.samples[:,0], rtol=0, atol=1e-12)
        self.assertAlmostEqual(error_metrics(x, direct)["rmse"], metrics["rmse"], places=12)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "fit.npz"
            save_chebyshev_model(path, model, {"fixture": "synthetic"})
            loaded, source = load_chebyshev_model(path)
            self.assertEqual(source["fixture"], "synthetic")
            np.testing.assert_allclose(reconstruct_piecewise_chebyshev(loaded), direct, rtol=0, atol=1e-12)

    def test_chebyshev_model_rejects_corrupt_offsets(self):
        audio = AudioData(np.linspace(-1, 1, 128), 8000)
        _, model, _ = fit_piecewise_chebyshev(audio, 0.004, 5)
        broken = dict(model)
        broken["sample_offsets"] = model["sample_offsets"].copy()
        broken["sample_offsets"][-1] -= 1
        with self.assertRaises(AudioIntegrityError):
            reconstruct_piecewise_chebyshev(broken)

    def test_transient_clip_extraction_clamps_to_audio_boundaries(self):
        audio = AudioData(np.zeros(1000, dtype=np.float64), 1000)
        report = {
            "events": [
                {"time_seconds": 0.0, "strength": 10.0, "spectral_flux": 1.0},
                {"time_seconds": 0.5, "strength": 8.0, "spectral_flux": 0.8},
            ]
        }
        clips = extract_transient_clips(
            audio, report, before_seconds=0.2, after_seconds=0.2
        )
        self.assertEqual(len(clips), 2)
        self.assertEqual((clips[0]["start_frame"], clips[0]["end_frame"]), (0, 200))
        self.assertEqual((clips[1]["start_frame"], clips[1]["end_frame"]), (300, 700))
        self.assertEqual(clips[1]["interval_from_previous_seconds"], 0.5)
        self.assertEqual(clips[0]["audio"].frames, 200)

    def test_isolated_outlier_repair_is_only_a_proposal(self):
        t = np.arange(1000, dtype=np.float64)
        original = 0.2*np.sin(2*np.pi*t/80)
        original[500] += 1.5
        baseline = 0.2*np.sin(2*np.pi*t/80)
        before = original.copy()
        cleaned, report = propose_isolated_repairs(
            original, baseline, threshold=8.0, max_fraction=0.01
        )
        self.assertEqual(report["repair_count"], 1)
        self.assertEqual(int(report["indices"][0]), 500)
        self.assertLess(abs(cleaned[500]-baseline[500]), abs(original[500]-baseline[500]))
        np.testing.assert_array_equal(original, before)
        self.assertIn("adoption_policy", report)

    def test_research_cli_commands(self):
        rate = 8000
        duration = 2.0
        x = np.zeros(int(rate*duration), dtype=np.float64)
        for onset in np.arange(0.2, 1.8, 0.25):
            center = int(round(onset*rate))
            width = np.arange(-12, 13)
            x[center-12:center+13] += np.exp(-0.5*(width/3.0)**2)
        project_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "pulse.wav"
            model_path = Path(directory) / "fit.npz"
            report_path = Path(directory) / "transients.json"
            sf.write(source, x, rate, subtype="PCM_16")
            fit = subprocess.run(
                [sys.executable, str(project_root/"main.py"), "fit-chebyshev",
                 str(source), str(model_path), "--segment-seconds", "0.01", "--degree", "5"],
                cwd=project_root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(fit.returncode, 0, fit.stderr)
            self.assertTrue(model_path.is_file())
            detect = subprocess.run(
                [sys.executable, str(project_root/"main.py"), "detect-transients",
                 str(source), str(report_path), "--count", "8"],
                cwd=project_root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(detect.returncode, 0, detect.stderr)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertGreaterEqual(report["candidate_count"], 3)

            clips_dir = Path(directory) / "clips"
            extract = subprocess.run(
                [sys.executable, str(project_root/"main.py"), "extract-transients",
                 str(source), str(clips_dir), "--count", "8", "--before", "0",
                 "--after", "0.001", "--fit"],
                cwd=project_root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(extract.returncode, 0, extract.stderr)
            index = json.loads((clips_dir/"索引.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(index["candidate_count"], 3)
            first = index["clips"][0]
            self.assertTrue((clips_dir/first["wav_file"]).is_file())
            self.assertGreater(first["end_frame"], first["start_frame"])
            self.assertEqual(first["wav_frames"], first["end_frame"]-first["start_frame"])
            clip_info = sf.info(clips_dir/first["wav_file"])
            self.assertEqual(clip_info.samplerate, rate)
            self.assertEqual(clip_info.frames, first["wav_frames"])
            clip_samples, clip_rate = sf.read(clips_dir/first["wav_file"], dtype="float64")
            self.assertEqual(clip_rate, rate)
            self.assertEqual(len(clip_samples), first["wav_frames"])
            # 极短切片无法满足拟合窗口要求，但 WAV 仍应保留并记录拟合错误。
            self.assertIn("fit_error", first)
            blocked = subprocess.run(
                [sys.executable, str(project_root/"main.py"), "extract-transients",
                 str(source), str(clips_dir), "--count", "8", "--before", "0",
                 "--after", "0.001"],
                cwd=project_root, capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(blocked.returncode, 0)
            replaced = subprocess.run(
                [sys.executable, str(project_root/"main.py"), "extract-transients",
                 str(source), str(clips_dir), "--count", "8", "--before", "0",
                 "--after", "0.001", "--overwrite"],
                cwd=project_root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(replaced.returncode, 0, replaced.stderr)

    def test_transient_detector_finds_synthetic_pulse_train(self):
        rate = 8000
        duration = 2.0
        x = np.zeros(int(rate*duration), dtype=np.float64)
        expected_onsets = np.arange(0.2, 1.8, 0.25)
        for onset in expected_onsets:
            center = int(round(onset*rate))
            width = np.arange(-12, 13)
            pulse = np.exp(-0.5*(width/3.0)**2)
            x[center-12:center+13] += pulse
        report = detect_transients(AudioData(x, rate), count=16)
        self.assertGreaterEqual(report["candidate_count"], 3)
        self.assertGreater(report["frame_rate_hz"], 0)
        self.assertEqual(report["hop_samples"], 256)
        self.assertTrue(all(item["strength"] > 0 for item in report["events"]))
        detected_times = [item["time_seconds"] for item in report["events"]]
        matched = sum(
            any(abs(detected-onset) < 0.1 for detected in detected_times)
            for onset in expected_onsets
        )
        self.assertGreaterEqual(matched, 5)


if __name__ == "__main__":
    unittest.main()
