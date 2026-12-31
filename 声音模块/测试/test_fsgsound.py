# -*- coding: utf-8 -*-
import unittest
from decimal import Decimal

import numpy as np

from 核心.数据模型 import AudioData
from 核心.异常 import AudioValidationError
from FSGSound.描述 import compile_timeline, parse_fsg, parse_time
from FSGSound.渲染 import mix_timeline, render_timeline
from 核心.读写 import read_audio


class FSGSoundTests(unittest.TestCase):
    def test_time_units_and_zero_shorthand(self):
        self.assertEqual(parse_time("2s"), Decimal("2"))
        self.assertEqual(parse_time("500ms"), Decimal("0.5"))
        self.assertEqual(parse_time("0"), Decimal("0"))
        self.assertEqual(parse_time("0.0"), Decimal("0"))
        for value in ("2", "-1s", "nan", "3min", ""):
            with self.subTest(value=value), self.assertRaises(AudioValidationError):
                parse_time(value)

    def test_single_asset_uses_declared_duration_and_trim_range(self):
        xml = '''
        <fsg 索引表="本地:素材索引.xml" 时长="18s">
          <素材 素材号="4" 声明="3s" 取样开始="0" 取样结束="2s"
                开始="3s" 响度="1"/>
        </fsg>
        '''
        audio = AudioData(np.zeros((30, 1), dtype=np.float32), 10)
        plan = compile_timeline(parse_fsg(xml), {4: audio})
        self.assertEqual(len(plan.events), 1)
        event = plan.events[0]
        self.assertEqual(event.source_start_frame, 0)
        self.assertEqual(event.source_end_frame, 20)
        self.assertEqual(event.start, Decimal("3"))
        self.assertEqual(event.end, Decimal("5"))
        self.assertFalse(event.truncated)
        self.assertEqual(plan.silence_intervals, ((Decimal("0"), Decimal("3")), (Decimal("5"), Decimal("18"))))

    def test_unspecified_trim_and_start_default_to_full_asset_at_zero(self):
        xml = '<fsg 索引表="本地:素材索引.xml" 时长="5s"><素材 素材号="1" 声明="2s"/></fsg>'
        audio = AudioData(np.zeros((20, 1), dtype=np.float32), 10)
        plan = compile_timeline(parse_fsg(xml), {1: audio})
        event = plan.events[0]
        self.assertEqual(event.source_start_frame, 0)
        self.assertEqual(event.source_end_frame, 20)
        self.assertEqual(event.start, Decimal("0"))
        self.assertEqual(plan.silence_intervals, ((Decimal("2"), Decimal("5")),))

    def test_period_after_playback_end_then_interval(self):
        xml = '''
        <fsg 索引表="本地:素材索引.xml" 时长="20s">
          <周期 素材号="2" 声明="2s" 取样开始="0" 取样结束="2s"
                开始="1s" 结束="10s" 间隔="3s" 模式="播放结束后"/>
        </fsg>
        '''
        audio = AudioData(np.zeros((20, 1), dtype=np.float32), 10)
        plan = compile_timeline(parse_fsg(xml), {2: audio})
        self.assertEqual([event.start for event in plan.events],
                         [Decimal("1"), Decimal("6")])
        self.assertEqual([event.end for event in plan.events],
                         [Decimal("3"), Decimal("8")])

    def test_period_fixed_start_interval_can_overlap_and_cut_at_total_duration(self):
        xml = '''
        <fsg 索引表="本地:素材索引.xml" 时长="7s">
          <周期 素材号="3" 声明="3s" 取样开始="0" 取样结束="3s"
                开始="1s" 结束="9s" 间隔="1s" 模式="固定播放间隔"/>
        </fsg>
        '''
        audio = AudioData(np.zeros((30, 1), dtype=np.float32), 10)
        plan = compile_timeline(parse_fsg(xml), {3: audio})
        self.assertEqual([event.start for event in plan.events],
                         [Decimal("1"), Decimal("2"), Decimal("3"), Decimal("4"), Decimal("5"), Decimal("6")])
        self.assertTrue(plan.events[-1].truncated)
        self.assertEqual(plan.events[-1].end, Decimal("7"))
        self.assertEqual(plan.events[-1].audible_duration, Decimal("1"))

    def test_declared_duration_must_match_actual_within_one_sample(self):
        xml = '<fsg 索引表="本地:素材索引.xml" 时长="5s"><素材 素材号="1" 声明="3s"/></fsg>'
        audio = AudioData(np.zeros((27, 1), dtype=np.float32), 10)
        with self.assertRaises(AudioValidationError):
            compile_timeline(parse_fsg(xml), {1: audio})

    def test_declared_duration_within_one_sample_is_accepted(self):
        xml = '<fsg 索引表="本地:素材索引.xml" 时长="5s"><素材 素材号="1" 声明="3s"/></fsg>'
        audio = AudioData(np.zeros((29, 1), dtype=np.float32), 10)
        plan = compile_timeline(parse_fsg(xml), {1: audio})
        self.assertEqual(plan.events[0].source_end_frame, 29)
        self.assertEqual(plan.events[0].source_duration, Decimal("2.9"))

    def test_invalid_trim_range_and_cycle_mode_are_rejected(self):
        invalid = [
            '<fsg 索引表="本地:素材索引.xml" 时长="5s"><素材 素材号="1" 声明="3s" 取样开始="2s" 取样结束="1s"/></fsg>',
            '<fsg 索引表="本地:素材索引.xml" 时长="5s"><周期 素材号="1" 声明="3s" 开始="0" 结束="4s" 间隔="1s" 模式="循环"/></fsg>',
            '<fsg 索引表="本地:素材索引.xml" 时长="5s"><周期 素材号="1" 声明="3s" 结束="4s" 间隔="1s" 模式="播放结束后"/></fsg>',
            '<fsg 索引表="本地:素材索引.xml" 时长="5s"><素材 素材号="1" 声明="3s"><嵌套/></素材></fsg>',
        ]
        for xml in invalid:
            with self.subTest(xml=xml), self.assertRaises(AudioValidationError):
                parse_fsg(xml)

    def test_root_requires_local_resource_index_reference(self):
        valid = parse_fsg('<fsg 索引表="本地:素材索引.xml" 时长="5s"/>')
        self.assertEqual(valid.index_address, "本地:素材索引.xml")
        with self.assertRaises(AudioValidationError):
            parse_fsg('<fsg 素材="素材库/" 时长="5s"/>')
        with self.assertRaises(AudioValidationError):
            parse_fsg('<fsg 索引表="网页:https://example.com/index.xml" 时长="5s"/>')

    def test_unsafe_xml_entities_are_rejected(self):
        xml = '<!DOCTYPE fsg [<!ENTITY x "secret">]><fsg 索引表="本地:索引.xml" 时长="5s"/>'
        with self.assertRaises(AudioValidationError):
            parse_fsg(xml)

    def test_period_event_count_is_bounded(self):
        xml = '''
        <fsg 索引表="本地:素材索引.xml" 时长="1000000s">
          <周期 素材号="1" 声明="1s" 开始="0" 结束="1000000s"
                间隔="0.001s" 模式="固定播放间隔"/>
        </fsg>
        '''
        audio = AudioData(np.zeros((10, 1), dtype=np.float32), 10)
        with self.assertRaises(AudioValidationError):
            compile_timeline(parse_fsg(xml), {1: audio})


    def test_mix_timeline_places_audio_and_preserves_silence(self):
        xml = '''<fsg 索引表="本地:素材索引.xml" 时长="2s">
          <素材 素材号="1" 声明="1s" 开始="0.5s" 响度="2"/>
        </fsg>'''
        audio = AudioData(np.full((10, 1), 0.1, dtype=np.float32), 10)
        plan = compile_timeline(parse_fsg(xml), {1: audio})
        mixed = mix_timeline(plan, {1: audio})
        self.assertEqual(mixed.samples.shape, (20, 1))
        np.testing.assert_allclose(mixed.samples[:5], 0.0)
        np.testing.assert_allclose(mixed.samples[5:15], 0.2)
        np.testing.assert_allclose(mixed.samples[15:], 0.0)

    def test_overlapping_events_are_linearly_summed(self):
        xml = '''<fsg 索引表="本地:素材索引.xml" 时长="2s">
          <素材 素材号="1" 声明="1s" 开始="0" 响度="0.5"/>
          <素材 素材号="1" 声明="1s" 开始="0.5s" 响度="0.5"/>
        </fsg>'''
        audio = AudioData(np.full((10, 1), 0.25, dtype=np.float32), 10)
        plan = compile_timeline(parse_fsg(xml), {1: audio})
        mixed = mix_timeline(plan, {1: audio})
        np.testing.assert_allclose(mixed.samples[:5], 0.125)
        np.testing.assert_allclose(mixed.samples[5:10], 0.25)
        np.testing.assert_allclose(mixed.samples[10:15], 0.125)
        np.testing.assert_allclose(mixed.samples[15:], 0.0)

    def test_mixer_truncates_at_output_sample_grid(self):
        xml = '''<fsg 索引表="本地:素材索引.xml" 时长="0.95s">
          <素材 素材号="1" 声明="1s" 开始="0.01s"/>
        </fsg>'''
        audio = AudioData(np.full((10, 1), 0.25, dtype=np.float32), 10)
        plan = compile_timeline(parse_fsg(xml), {1: audio})
        mixed = mix_timeline(plan, {1: audio})
        self.assertEqual(mixed.frames, 10)
        self.assertEqual(float(mixed.samples[0, 0]), 0.0)
        np.testing.assert_allclose(mixed.samples[1:], 0.25)

    def test_mixer_rejects_mixed_sample_rates_and_channels(self):
        xml = '''<fsg 索引表="本地:素材索引.xml" 时长="2s">
          <素材 素材号="1" 声明="1s"/>
          <素材 素材号="2" 声明="1s" 开始="1s"/>
        </fsg>'''
        plan = parse_fsg(xml)
        rate_assets = {
            1: AudioData(np.zeros((10, 1), dtype=np.float32), 10),
            2: AudioData(np.zeros((20, 1), dtype=np.float32), 20),
        }
        rate_plan = compile_timeline(plan, rate_assets)
        with self.assertRaises(AudioValidationError):
            mix_timeline(rate_plan, rate_assets)

        channel_assets = {
            1: AudioData(np.zeros((10, 1), dtype=np.float32), 10),
            2: AudioData(np.zeros((10, 2), dtype=np.float32), 10),
        }
        channel_plan = compile_timeline(plan, channel_assets)
        with self.assertRaises(AudioValidationError):
            mix_timeline(channel_plan, channel_assets)

    def test_render_timeline_writes_float_wav_and_refuses_overwrite(self):
        import tempfile
        from pathlib import Path

        xml = '<fsg 索引表="本地:素材索引.xml" 时长="1s"><素材 素材号="1" 声明="1s"/></fsg>'
        audio = AudioData(np.full((10, 1), 0.25, dtype=np.float32), 10)
        plan = compile_timeline(parse_fsg(xml), {1: audio})
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "render.wav"
            result = render_timeline(plan, {1: audio}, output, encoding="FLOAT")
            self.assertEqual(result["frames"], 10)
            reread = read_audio(output)
            self.assertEqual(reread.sample_rate_hz, 10)
            self.assertEqual(reread.channels, 1)
            self.assertEqual(reread.frames, 10)
            np.testing.assert_allclose(reread.samples, 0.25)
            with self.assertRaises(FileExistsError):
                render_timeline(plan, {1: audio}, output, encoding="FLOAT")

    def test_pcm_output_rejects_over_range_mix_without_limiting(self):
        import tempfile
        from pathlib import Path

        xml = '''<fsg 索引表="本地:素材索引.xml" 时长="1s">
          <素材 素材号="1" 声明="1s"/>
          <素材 素材号="1" 声明="1s"/>
        </fsg>'''
        audio = AudioData(np.full((10, 1), 0.75, dtype=np.float32), 10)
        plan = compile_timeline(parse_fsg(xml), {1: audio})
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "clipped.wav"
            with self.assertRaises(AudioValidationError):
                render_timeline(plan, {1: audio}, output, encoding="PCM_16")
            self.assertFalse(output.exists())



    def test_mixer_supports_explicit_polyphase_resampling(self):
        xml = '''<fsg 索引表="本地:素材索引.xml" 时长="2s">
          <素材 素材号="1" 声明="1s"/>
          <素材 素材号="2" 声明="1s" 开始="1s"/>
        </fsg>'''
        first = AudioData(
            np.linspace(-0.2, 0.2, 10, dtype=np.float64).reshape(-1, 1), 10
        )
        second = AudioData(
            np.linspace(0.3, 0.5, 20, dtype=np.float64).reshape(-1, 1), 20
        )
        plan = compile_timeline(parse_fsg(xml), {1: first, 2: second})
        with self.assertRaises(AudioValidationError):
            mix_timeline(plan, {1: first, 2: second})
        mixed = mix_timeline(
            plan, {1: first, 2: second}, sample_rate_hz=20
        )
        self.assertEqual(mixed.sample_rate_hz, 20)
        self.assertEqual(mixed.frames, 40)
        self.assertTrue(mixed.metadata["resampling"])
        from 核心.格式转换 import resample_audio_samples
        expected = resample_audio_samples(first.samples, 10, 20)
        np.testing.assert_allclose(mixed.samples[:20], expected)
        np.testing.assert_allclose(mixed.samples[20:], second.samples)

    def test_mixer_supports_explicit_channel_mapping(self):
        xml = '''<fsg 索引表="本地:素材索引.xml" 时长="2s">
          <素材 素材号="1" 声明="1s"/>
          <素材 素材号="2" 声明="1s" 开始="1s"/>
        </fsg>'''
        mono = AudioData(np.full((10, 1), 0.2, dtype=np.float32), 10)
        stereo = AudioData(
            np.column_stack([
                np.full(10, 0.1, dtype=np.float32),
                np.full(10, 0.3, dtype=np.float32),
            ]),
            10,
        )
        plan = compile_timeline(parse_fsg(xml), {1: mono, 2: stereo})
        with self.assertRaises(AudioValidationError):
            mix_timeline(plan, {1: mono, 2: stereo})
        mixed = mix_timeline(
            plan, {1: mono, 2: stereo}, channels=2
        )
        self.assertEqual(mixed.channels, 2)
        np.testing.assert_allclose(mixed.samples[:10], 0.2)
        np.testing.assert_allclose(mixed.samples[10:], stereo.samples)
        self.assertEqual(mixed.metadata["channel_mapping"][1], "mono_duplicate")



if __name__ == "__main__":
    unittest.main()
