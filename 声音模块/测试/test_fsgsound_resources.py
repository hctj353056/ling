# -*- coding: utf-8 -*-
"""FSGSound 与统一资源索引的集成测试。"""
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

from FSGSound import compile_fsg, load_fsg_assets, render_fsg
from 资源体系 import ResourceNotFoundError, ResourceSecurityError, ResourceTypeError


class FSGSoundResourceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.description_path = self.root / "scene.fsg"

    def tearDown(self):
        self.temp.cleanup()

    def write_index(self, record):
        (self.root / "assets.xml").write_text(
            '<资源索引 版本="0.1">' + record + '</资源索引>',
            encoding="utf-8",
        )

    def xml(self, asset_id=1):
        return (
            '<fsg 索引表="本地:assets.xml" 时长="2s">'
            f'<素材 素材号="{asset_id}" 声明="1s" 开始="0"/>'
            '</fsg>'
        )

    def write_wav(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(path), np.zeros((10, 1), dtype=np.float64), 10, format="WAV")

    def test_local_index_and_audio_are_loaded_and_compiled(self):
        self.write_index('<资源 编号="1" 类型="audio" 地址="本地:audio/tone.wav"/>')
        self.write_wav(self.root / "audio/tone.wav")
        plan = compile_fsg(self.xml(), self.description_path)
        self.assertEqual(len(plan.events), 1)
        self.assertEqual(plan.events[0].asset_id, 1)
        self.assertEqual(plan.events[0].source_sample_rate_hz, 10)
        self.assertEqual(plan.events[0].source_end_frame, 10)

    def test_missing_resource_id_is_reported(self):
        self.write_index('<资源 编号="2" 类型="audio" 地址="本地:audio/tone.wav"/>')
        with self.assertRaises(ResourceNotFoundError):
            compile_fsg(self.xml(1), self.description_path)

    def test_non_audio_resource_type_is_rejected(self):
        self.write_index('<资源 编号="1" 类型="image" 地址="本地:audio/tone.wav"/>')
        with self.assertRaises(ResourceTypeError):
            compile_fsg(self.xml(), self.description_path)

    def test_index_path_escape_is_rejected(self):
        outside = self.root.parent / (self.root.name + "-outside.xml")
        outside.write_text('<资源索引 版本="0.1"/>', encoding="utf-8")
        try:
            xml = '<fsg 索引表="本地:../' + outside.name + '" 时长="2s"/>'
            with self.assertRaises(ResourceSecurityError):
                description = __import__("FSGSound", fromlist=["parse_fsg"]).parse_fsg(xml)
                load_fsg_assets(description, self.description_path)
        finally:
            outside.unlink(missing_ok=True)

    def test_local_resource_symlink_escape_is_rejected(self):
        outside = self.root.parent / (self.root.name + "-outside.wav")
        self.write_wav(outside)
        try:
            (self.root / "link.wav").symlink_to(outside)
            self.write_index('<资源 编号="1" 类型="audio" 地址="本地:link.wav"/>')
            with self.assertRaises(ResourceSecurityError):
                compile_fsg(self.xml(), self.description_path)
        finally:
            outside.unlink(missing_ok=True)

    def test_network_audio_uses_secure_locator_and_cleans_temp_file(self):
        self.write_index(
            '<资源 编号="1" 类型="audio" 地址="网页:https://example.com/tone.wav"/>'
        )
        buffer = BytesIO()
        sf.write(buffer, np.zeros((10, 1), dtype=np.float64), 10, format="WAV")
        wav_bytes = buffer.getvalue()

        class Resolved:
            is_local = False

            def stream_to(self, destination):
                destination.write(wav_bytes)
                return len(wav_bytes)

        class Resolver:
            def __init__(self, index):
                self.index = index
            def resolve(self, record, expected_type=None):
                self.asserted = (record.id, expected_type)
                return Resolved()

        from FSGSound import 资源 as resource_adapter
        real_read_audio = resource_adapter.read_audio
        observed = []
        def read_and_observe(path):
            observed.append(Path(path))
            return real_read_audio(path)

        with patch("FSGSound.资源.ResourceResolver", Resolver):
            with patch("FSGSound.资源.read_audio", side_effect=read_and_observe):
                plan = compile_fsg(self.xml(), self.description_path)
        self.assertEqual(len(plan.events), 1)
        self.assertEqual(len(observed), 1)
        self.assertFalse(observed[0].exists())


    def test_render_fsg_runs_full_index_to_wav_pipeline(self):
        self.write_index('<资源 编号="1" 类型="audio" 地址="本地:audio/tone.wav"/>')
        source = np.full((10, 1), 0.25, dtype=np.float64)
        source_path = self.root / "audio/tone.wav"
        source_path.parent.mkdir(parents=True, exist_ok=True)
        sf.write(str(source_path), source, 10, format="WAV", subtype="FLOAT")

        output_path = self.root / "rendered.wav"
        result = render_fsg(
            self.xml(), self.description_path, output_path, encoding="FLOAT"
        )
        self.assertEqual(result["operation"], "render-fsg")
        self.assertEqual(result["event_count"], 1)
        info = sf.info(str(output_path))
        self.assertEqual(info.samplerate, 10)
        self.assertEqual(info.channels, 1)
        self.assertEqual(info.frames, 20)
        rendered, rate = sf.read(str(output_path), dtype="float64", always_2d=True)
        self.assertEqual(rate, 10)
        np.testing.assert_allclose(rendered[:10], 0.25)
        np.testing.assert_allclose(rendered[10:], 0.0)



if __name__ == "__main__":
    unittest.main()
