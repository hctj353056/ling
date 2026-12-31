# -*- coding: utf-8 -*-
"""媒体时间基与样本/帧网格换算测试。"""
from fractions import Fraction
import unittest

from 媒体引擎 import (
    build_media_time_grid, ceil_fraction, duration_to_frame_count,
    duration_to_sample_count, fraction_gcd, frame_index_at_or_after,
    frame_pts, parse_frame_rate, parse_media_time,
    sample_index_at_or_after, sample_pts,
)


class MediaTimebaseTests(unittest.TestCase):
    def test_time_parser_is_exact(self):
        self.assertEqual(parse_media_time("1.25s"), Fraction(5, 4))
        self.assertEqual(parse_media_time("500ms"), Fraction(1, 2))
        self.assertEqual(parse_media_time("0"), Fraction(0))
        self.assertEqual(parse_media_time("0.0"), Fraction(0))

    def test_time_parser_rejects_ambiguous_or_invalid_values(self):
        for value in ("1", "-1s", "NaNs", "1m", "1e3s", ""):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    parse_media_time(value)

    def test_frame_rate_parser_supports_exact_rational_rates(self):
        self.assertEqual(parse_frame_rate("30fps"), Fraction(30, 1))
        self.assertEqual(parse_frame_rate("29.97fps"), Fraction(2997, 100))
        self.assertEqual(parse_frame_rate("30000/1001fps"), Fraction(30000, 1001))
        with self.assertRaises(ValueError):
            parse_frame_rate("30000/0fps")
        with self.assertRaises(ValueError):
            parse_frame_rate("30")

    def test_fraction_gcd(self):
        self.assertEqual(
            fraction_gcd(Fraction(1, 30), Fraction(1, 44100)),
            Fraction(1, 44100),
        )
        self.assertEqual(
            fraction_gcd(Fraction(1001, 30000), Fraction(1, 48000)),
            Fraction(1, 240000),
        )

    def test_common_grid_30fps_44100hz(self):
        grid = build_media_time_grid(Fraction(30), 44100)
        self.assertEqual(grid.time_base, Fraction(1, 44100))
        self.assertEqual(grid.frame_ticks, 1470)
        self.assertEqual(grid.sample_ticks, 1)
        self.assertEqual(grid.ffmpeg_time_base, "1/44100")
        self.assertEqual(frame_pts(30, grid), 44100)
        self.assertEqual(sample_pts(44100, grid), 44100)

    def test_common_grid_2997fps_48000hz(self):
        grid = build_media_time_grid(Fraction(30000, 1001), 48000)
        self.assertEqual(grid.time_base, Fraction(1, 240000))
        self.assertEqual(grid.frame_ticks, 8008)
        self.assertEqual(grid.sample_ticks, 5)
        self.assertEqual(frame_pts(30, grid), 240240)
        self.assertEqual(sample_pts(48000, grid), 240000)

    def test_left_closed_right_open_boundary_uses_ceiling(self):
        self.assertEqual(frame_index_at_or_after(Fraction(1, 10), 30), 3)
        self.assertEqual(sample_index_at_or_after(Fraction(1, 10), 44100), 4410)
        self.assertEqual(frame_index_at_or_after(Fraction(1001, 30000), Fraction(30000, 1001)), 1)
        self.assertEqual(sample_index_at_or_after(Fraction(1, 44100), 44100), 1)

    def test_duration_counts_use_same_boundary_rule(self):
        self.assertEqual(duration_to_frame_count(Fraction(1), 30), 30)
        self.assertEqual(duration_to_frame_count(Fraction(1), Fraction(30000, 1001)), 30)
        self.assertEqual(duration_to_sample_count(Fraction(1), 44100), 44100)
        self.assertEqual(duration_to_frame_count(Fraction(0), 30), 0)

    def test_float_inputs_are_rejected(self):
        with self.assertRaises(TypeError):
            frame_index_at_or_after(0.1, 30)
        with self.assertRaises(TypeError):
            build_media_time_grid(29.97, 48000)

    def test_invalid_grid_rates_and_indices_are_rejected(self):
        with self.assertRaises(ValueError):
            build_media_time_grid(30, 0)
        with self.assertRaises(ValueError):
            frame_pts(-1, build_media_time_grid(30, 48000))
        with self.assertRaises(ValueError):
            sample_pts(True, build_media_time_grid(30, 48000))


if __name__ == "__main__":
    unittest.main()
