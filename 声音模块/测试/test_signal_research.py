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
    continuity_errors, error_metrics, fit_piecewise_chebyshev, load_chebyshev_model,
    reconstruct_piecewise_chebyshev, save_chebyshev_model,
)
from 信息研究.修复 import propose_isolated_repairs
from 信息研究.瞬态 import detect_transients
from 信息研究.提取 import extract_transient_clips
from 信息研究.实验三 import generate_synthetic_signal, run_synthetic_continuity_experiment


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

    def test_c0_c1_constraints_with_unequal_tail_segment(self):
        rate = 1000
        t = np.arange(1030, dtype=np.float64) / rate
        x = np.sin(2*np.pi*7*t) + 0.15*np.cos(2*np.pi*19*t)
        audio = AudioData(x, rate)
        independent, independent_model, independent_metrics = fit_piecewise_chebyshev(
            audio, 0.1, 4, continuity="independent"
        )
        c0_audio, c0_model, c0_metrics = fit_piecewise_chebyshev(
            audio, 0.1, 4, continuity="C0"
        )
        c1_audio, c1_model, c1_metrics = fit_piecewise_chebyshev(
            audio, 0.1, 4, continuity="C1"
        )
        self.assertEqual(int(c1_model["segment_lengths"][-1]), 30)
        self.assertEqual(c0_model["continuity"], "C0")
        self.assertEqual(c1_model["continuity"], "C1")
        self.assertEqual(c0_model["constraint_count"], len(c0_model["segment_lengths"])-1)
        self.assertEqual(c1_model["constraint_count"], 2*(len(c1_model["segment_lengths"])-1))
        self.assertEqual(c1_model["constraint_rank"], c1_model["constraint_count"])
        self.assertLess(c1_model["max_constraint_residual"], 1e-8)
        c0_jumps = continuity_errors(c0_model)
        c1_jumps = continuity_errors(c1_model)
        self.assertLess(c0_jumps["max_abs_value_jump"], 1e-8)
        self.assertLess(c1_jumps["max_abs_value_jump"], 1e-8)
        self.assertLess(c1_jumps["max_abs_derivative_jump_per_second"], 1e-7)
        self.assertTrue(np.isfinite(independent_metrics["relative_rmse"]))
        self.assertTrue(np.isfinite(c0_metrics["relative_rmse"]))
        self.assertTrue(np.isfinite(c1_metrics["relative_rmse"]))
        self.assertGreater(c1_metrics["fit_seconds"], 0)
        self.assertGreater(c1_metrics["reconstruction_seconds"], 0)
        self.assertEqual(independent.frames, c0_audio.frames)
        self.assertEqual(c0_audio.frames, c1_audio.frames)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "c1.npz"
            saved = save_chebyshev_model(path, c1_model)
            self.assertGreater(saved["bytes"], 0)
            loaded, _ = load_chebyshev_model(path)
            self.assertEqual(loaded["continuity"], "C1")
            np.testing.assert_allclose(
                reconstruct_piecewise_chebyshev(loaded), c1_audio.samples[:,0],
                rtol=0, atol=1e-10,
            )

    def test_legacy_chebyshev_002_uses_endpoint_inclusive_mapping(self):
        legacy = {
            "schema_version": "chebyshev-audio/0.0.2",
            "coefficients": np.array([0.0, 1.0]),
            "sample_offsets": np.array([0, 3]),
            "coefficient_offsets": np.array([0, 2]),
            "segment_lengths": np.array([3]),
            "degrees": np.array([1]),
            "sample_count": 3,
        }
        np.testing.assert_allclose(
            reconstruct_piecewise_chebyshev(legacy), [-1.0, 0.0, 1.0]
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "legacy-002.npz"
            np.savez_compressed(
                path,
                schema_version=np.asarray("chebyshev-audio/0.0.2"),
                coefficients=legacy["coefficients"],
                sample_offsets=legacy["sample_offsets"],
                coefficient_offsets=legacy["coefficient_offsets"],
                segment_lengths=legacy["segment_lengths"],
                degrees=legacy["degrees"],
                sample_rate_hz=np.asarray(8000),
                sample_count=np.asarray(3),
                segment_seconds=np.asarray(3/8000),
                requested_degree=np.asarray(1),
                source_json=np.asarray("{}"),
            )
            loaded, _ = load_chebyshev_model(path)
            self.assertEqual(loaded["coordinate_mapping"], "endpoint-inclusive")
            np.testing.assert_allclose(
                reconstruct_piecewise_chebyshev(loaded), [-1.0, 0.0, 1.0]
            )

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
            c1_model_path = Path(directory) / "fit-c1.npz"
            c1_fit = subprocess.run(
                [sys.executable, str(project_root/"main.py"), "fit-chebyshev",
                 str(source), str(c1_model_path), "--segment-seconds", "0.01",
                 "--degree", "5", "--continuity", "C1"],
                cwd=project_root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(c1_fit.returncode, 0, c1_fit.stderr)
            c1_model, _ = load_chebyshev_model(c1_model_path)
            self.assertEqual(c1_model["continuity"], "C1")
            self.assertLess(
                continuity_errors(c1_model)["max_abs_derivative_jump_per_second"], 1e-6
            )
            comparison_dir = Path(directory) / "comparison"
            comparison = subprocess.run(
                [sys.executable, str(project_root/"main.py"), "compare-chebyshev",
                 str(source), str(comparison_dir), "--segment-seconds", "0.01", "--degree", "5"],
                cwd=project_root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(comparison.returncode, 0, comparison.stderr)
            comparison_report = json.loads(
                (comparison_dir/"比较报告.json").read_text(encoding="utf-8")
            )
            self.assertEqual(
                set(comparison_report["modes"]), {"independent", "C0", "C1"}
            )
            for mode in ("independent", "C0", "C1"):
                self.assertEqual(comparison_report["modes"][mode]["status"], "success")
                self.assertGreater(comparison_report["modes"][mode]["model_bytes"], 0)
                self.assertEqual(
                    comparison_report["modes"][mode]["constraint_rank"],
                    comparison_report["modes"][mode]["constraint_count"],
                )
            self.assertLess(
                comparison_report["modes"]["C1"]["metrics"]["max_abs_derivative_jump_per_second"],
                1e-6,
            )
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

    def test_synthetic_signal_families_are_reproducible(self):
        first, meta = generate_synthetic_signal("random_noise", 4000, 0.2, 123)
        second, meta2 = generate_synthetic_signal("random_noise", 4000, 0.2, 123)
        np.testing.assert_array_equal(first, second)
        self.assertEqual(meta, meta2)
        for family in ("harmonic", "sweep", "amplitude_modulated", "piecewise_change", "pulse_train"):
            samples, info = generate_synthetic_signal(family, 4000, 0.2, 123)
            self.assertEqual(len(samples), 800)
            self.assertTrue(np.isfinite(samples).all())
            self.assertTrue(info)

    def test_full_default_multi_signal_experiment(self):
        report = run_synthetic_continuity_experiment()
        self.assertEqual(report["case_count"], 54)
        self.assertEqual(report["failure_count"], 0)
        self.assertIn("python", report["software"])
        self.assertIn("numpy", report["software"])
        self.assertIn("scipy", report["software"])
        for mode in ("independent", "C0", "C1"):
            self.assertEqual(report["summary_by_mode"][mode]["successful_cases"], 54)
        pulse_c1 = report["summary_by_signal_family"]["pulse_train"]["relative_to_independent"]["C1"]
        self.assertEqual(pulse_c1["paired_cases"], 9)
        self.assertIn("relative_rmse", pulse_c1["median_deltas"])
        self.assertIn("fit_seconds", pulse_c1["median_ratios"])
        print("EXPERIMENT3_SOFTWARE=" + json.dumps(
            report["software"], ensure_ascii=False, sort_keys=True
        ))
        print("EXPERIMENT3_FULL_SUMMARY=" + json.dumps(
            report["summary_by_mode"], ensure_ascii=False, sort_keys=True
        ))
        print("EXPERIMENT3_BY_FAMILY=" + json.dumps(
            report["summary_by_signal_family"], ensure_ascii=False, sort_keys=True
        ))

    def test_second_16khz_continuity_scan(self):
        report = run_synthetic_continuity_experiment(
            sample_rate=16000,
            duration=0.5,
            segment_seconds=(0.002, 0.005, 0.01),
            degrees=(5, 9, 13),
            seed=3030,
        )
        self.assertEqual(report["case_count"], 54)
        self.assertEqual(report["failure_count"], 0)
        self.assertEqual(report["sample_rate_hz"], 16000)
        for mode in ("independent", "C0", "C1"):
            self.assertEqual(report["summary_by_mode"][mode]["successful_cases"], 54)
        print("EXPERIMENT3_16K_SOFTWARE=" + json.dumps(
            report["software"], ensure_ascii=False, sort_keys=True
        ))
        print("EXPERIMENT3_16K_SUMMARY=" + json.dumps(
            report["summary_by_mode"], ensure_ascii=False, sort_keys=True
        ))
        print("EXPERIMENT3_16K_BY_FAMILY=" + json.dumps(
            report["summary_by_signal_family"], ensure_ascii=False, sort_keys=True
        ))

    def test_third_44100hz_continuity_scan(self):
        report = run_synthetic_continuity_experiment(
            sample_rate=44100,
            duration=0.5,
            segment_seconds=(0.001, 0.002, 0.005),
            degrees=(5, 9, 13),
            seed=44100,
        )
        self.assertEqual(report["case_count"], 54)
        self.assertEqual(report["failure_count"], 0)
        self.assertEqual(report["sample_rate_hz"], 44100)
        for mode in ("independent", "C0", "C1"):
            self.assertEqual(report["summary_by_mode"][mode]["successful_cases"], 54)
        print("EXPERIMENT3_44100_SOFTWARE=" + json.dumps(
            report["software"], ensure_ascii=False, sort_keys=True
        ))
        print("EXPERIMENT3_44100_SUMMARY=" + json.dumps(
            report["summary_by_mode"], ensure_ascii=False, sort_keys=True
        ))
        print("EXPERIMENT3_44100_BY_FAMILY=" + json.dumps(
            report["summary_by_signal_family"], ensure_ascii=False, sort_keys=True
        ))

    def test_multi_signal_experiment_cli(self):
        project_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            report_path = Path(directory) / "experiment.json"
            result = subprocess.run(
                [sys.executable, str(project_root/"main.py"), "experiment-chebyshev",
                 str(report_path), "--sample-rate", "4000", "--duration", "0.2",
                 "--segment-seconds", "0.02", "--degrees", "3", "--seed", "123"],
                cwd=project_root, capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            report = json.loads(report_path.read_text(encoding="utf-8"))
            self.assertEqual(report["case_count"], 6)
            self.assertEqual(report["failure_count"], 0)
            self.assertEqual(report["base_seed"], 123)
            self.assertEqual(len(report["signal_families"]), 6)
            for mode in ("independent", "C0", "C1"):
                self.assertEqual(report["summary_by_mode"][mode]["successful_cases"], 6)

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
