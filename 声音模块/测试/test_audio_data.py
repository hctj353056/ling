# -*- coding: utf-8 -*-
import unittest
import numpy as np
from 核心.异常 import AudioValidationError
from 核心.数据模型 import AudioData

class AudioDataTests(unittest.TestCase):
    def test_mono_input_is_normalized_to_frames_channels(self):
        audio = AudioData(np.array([0, 1, -1], dtype=np.int16), 48000)
        self.assertEqual(audio.samples.shape, (3, 1))
        self.assertEqual(audio.frames, 3)
        self.assertEqual(audio.channels, 1)
        self.assertAlmostEqual(audio.duration_seconds, 3 / 48000)
        self.assertEqual(audio.sample_format, "int16")

    def test_stereo_shape_and_metadata_are_preserved(self):
        audio = AudioData(np.zeros((10, 2), dtype=np.float32), 44100, encoding="PCM_24", source_format="WAV", metadata={"decoder": "soundfile"})
        self.assertEqual(audio.samples.shape, (10, 2))
        self.assertEqual(audio.encoding, "PCM_24")
        self.assertEqual(audio.metadata["decoder"], "soundfile")

    def test_input_is_copied_and_read_only(self):
        source = np.ones((4, 1), dtype=np.float64)
        audio = AudioData(source, 48000)
        source[0, 0] = 99
        self.assertEqual(audio.samples[0, 0], 1)
        with self.assertRaises(ValueError):
            audio.samples[0, 0] = 2

    def test_float64_conversion_does_not_normalize_integer_pcm(self):
        audio = AudioData(np.array([32767, -32768], dtype=np.int16), 44100)
        np.testing.assert_array_equal(audio.as_float64()[:, 0], [32767.0, -32768.0])

    def test_invalid_inputs_are_rejected(self):
        for samples, rate in [(np.ones(4), 0), (np.ones((2, 3, 4)), 44100), (np.array([0.0, np.nan]), 44100), (np.array([], dtype=np.float32), 44100)]:
            with self.subTest(rate=rate, shape=np.shape(samples)):
                with self.assertRaises(AudioValidationError):
                    AudioData(samples, rate)

if __name__ == "__main__":
    unittest.main()
