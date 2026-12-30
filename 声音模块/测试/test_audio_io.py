# -*- coding: utf-8 -*-
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import numpy as np

from 核心.数据模型 import AudioData
from 核心.异常 import AudioValidationError
from 核心.读写 import probe_audio, read_audio, write_audio


class AudioIOTests(unittest.TestCase):
    def test_wav_round_trip_preserves_rate_and_channels(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stereo.wav"
            samples = np.column_stack([
                np.linspace(-0.5, 0.5, 1000),
                np.linspace(0.5, -0.5, 1000),
            ])
            write_audio(path, AudioData(samples, 48000), encoding="PCM_24")
            result = read_audio(path)
            self.assertEqual(result.sample_rate_hz, 48000)
            self.assertEqual(result.channels, 2)
            self.assertEqual(result.frames, 1000)
            self.assertEqual(result.encoding, "PCM_24")

    def test_probe_reports_real_container_metadata(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mono.wav"
            write_audio(path, AudioData(np.zeros(100), 44100))
            info = probe_audio(path)
            self.assertEqual(info["sample_rate_hz"], 44100)
            self.assertEqual(info["channels"], 1)
            self.assertEqual(info["container"], "WAV")

    def test_pcm_write_rejects_silent_clipping(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "too_loud.wav"
            audio = AudioData(np.array([0.0, 1.2, -1.2]), 44100)
            with self.assertRaises(AudioValidationError):
                write_audio(path, audio, encoding="PCM_16")

    def test_no_overwrite_by_default(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "same.wav"
            audio = AudioData(np.zeros(10), 44100)
            write_audio(path, audio)
            with self.assertRaises(FileExistsError):
                write_audio(path, audio)

    def test_slice_is_explicit_and_keeps_channels(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "slice.wav"
            write_audio(path, AudioData(np.zeros((1000, 2)), 1000))
            result = read_audio(path, start_seconds=0.2, duration_seconds=0.3)
            self.assertEqual(result.frames, 300)
            self.assertEqual(result.channels, 2)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "需要 FFmpeg/ffprobe")
    def test_m4a_uses_ffmpeg_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.wav"
            target = Path(directory) / "source.m4a"
            samples = np.zeros((4410, 2), dtype=np.float64)
            write_audio(source, AudioData(samples, 44100))
            subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i",
                 str(source), "-c:a", "aac", "-b:a", "128k", str(target)],
                check=True, capture_output=True, timeout=30,
            )
            result = read_audio(target)
            self.assertEqual(result.channels, 2)
            self.assertEqual(result.sample_rate_hz, 44100)
            self.assertEqual(result.metadata["decoder"], "FFmpeg")


if __name__ == "__main__":
    unittest.main()
