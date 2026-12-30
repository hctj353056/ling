# -*- coding: utf-8 -*-
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

from 核心.异常 import AudioUnsupportedError, AudioValidationError
from 核心.格式转换 import convert_audio


class ConvertAudioTests(unittest.TestCase):
    def test_wav_to_flac_preserves_stereo_when_channels_unchanged(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            target = Path(directory) / "target.flac"
            samples = np.column_stack([
                np.sin(np.linspace(0, 20, 2000)),
                np.cos(np.linspace(0, 20, 2000)),
            ]) * 0.5
            sf.write(source, samples, 48000, subtype="PCM_24")
            result = convert_audio(source, target)
            self.assertEqual(result["output_channels"], 2)
            self.assertEqual(result["output_sample_rate_hz"], 48000)
            self.assertEqual(result["writer"], "soundfile/libsndfile")
            self.assertEqual(result["output_info"]["encoding"], "PCM_24")

    def test_explicit_downmix_and_resampling(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            target = Path(directory) / "mono.wav"
            sf.write(source, np.ones((4800, 2)) * 0.2, 48000)
            result = convert_audio(source, target, sample_rate_hz=24000, channels=1)
            self.assertTrue(result["resampled"])
            self.assertEqual(result["channel_mapping"], "average_downmix")
            self.assertEqual(result["output_channels"], 1)
            self.assertEqual(result["output_sample_rate_hz"], 24000)

    def test_refuses_ambiguous_multichannel_remap(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            target = Path(directory) / "target.wav"
            sf.write(source, np.zeros((100, 2)), 44100)
            with self.assertRaises(AudioUnsupportedError):
                convert_audio(source, target, channels=3)

    def test_rejects_same_input_and_output(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            sf.write(source, np.zeros(100), 44100)
            with self.assertRaises(AudioValidationError):
                convert_audio(source, source)

    @unittest.skipUnless(shutil.which("ffmpeg"), "需要 FFmpeg")
    def test_wav_to_mp3_uses_external_encoder(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            target = Path(directory) / "target.mp3"
            sf.write(source, np.sin(np.linspace(0, 30, 8000)) * 0.2, 44100)
            result = convert_audio(source, target, bitrate="128k")
            self.assertEqual(result["writer"], "FFmpeg")
            self.assertEqual(result["output_lossy_status"], "lossy")
            self.assertTrue(target.is_file())


if __name__ == "__main__":
    unittest.main()
