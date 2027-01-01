# -*- coding: utf-8 -*-
"""CC0 单位声音批量渲染入口的集成测试。"""
import json
import tempfile
import unittest
from pathlib import Path

from 生成CC0单位声音 import generate
from 核心.读写 import probe_audio


class TestCC0UnitSoundRenderer(unittest.TestCase):
    def _write_model(self, folder: Path, license_name: str = "CC0-1.0") -> Path:
        model = {
            "schema_version": "unit-sound/0.0.3",
            "element_id": "测试叮声",
            "model_type": "sinusoidal",
            "sample_rate": 48000,
            "duration_s": 0.02,
            "parameters": {
                "partials": [
                    {"frequency_hz": 440.0, "amplitude": 0.1, "phase_rad": 0.0}
                ],
                "dc_offset": 0.0,
                "envelope": {"u": [0.0, 1.0], "values": [1.0, 0.0]}
            },
            "source": {
                "license": license_name,
                "original_author": "Kenney",
                "source": "https://kenney.nl/assets/interface-sounds",
                "sourceFile": "Audio/confirmation_001.ogg"
            },
            "metrics": {"representation": "parametric_approximation"}
        }
        path = folder / "测试叮声.单位.json"
        path.write_text(json.dumps(model, ensure_ascii=False), encoding="utf-8")
        return path

    def test_production_uds_renderer_writes_valid_pcm24_wav(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            models = root / "模型"
            output = root / "生成音频"
            models.mkdir()
            self._write_model(models)

            reports = generate(models, output, encoding="PCM_24")
            self.assertEqual(len(reports), 1)
            wav = output / "测试叮声.wav"
            self.assertTrue(wav.is_file())
            info = probe_audio(wav)
            self.assertEqual(info["sample_rate_hz"], 48000)
            self.assertEqual(info["channels"], 1)
            self.assertEqual(info["frames"], 960)
            self.assertEqual(info["encoding"], "PCM_24")

            manifest = json.loads((output / "生成清单.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["assets"][0]["license"], "CC0-1.0")
            self.assertFalse(manifest["assets"][0]["exact_equivalence"])
            self.assertEqual(len(manifest["assets"][0]["sha256"]), 64)

    def test_existing_output_is_not_overwritten_without_flag(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            models = root / "模型"
            output = root / "生成音频"
            models.mkdir()
            self._write_model(models)
            generate(models, output, encoding="PCM_24")
            with self.assertRaises(FileExistsError):
                generate(models, output, encoding="PCM_24")

    def test_non_cc0_model_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            models = root / "模型"
            models.mkdir()
            self._write_model(models, license_name="CC-BY-4.0")
            with self.assertRaisesRegex(ValueError, "非 CC0"):
                generate(models, root / "生成音频", encoding="PCM_24")


if __name__ == "__main__":
    unittest.main()
