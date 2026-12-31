# -*- coding: utf-8 -*-
"""统一媒体时间轴 IR 测试。"""
from decimal import Decimal
from fractions import Fraction
import unittest

from 媒体引擎 import (
    AudioEvent, ImageEvent, MediaTimeline, SvgEvent, TimeInterval,
    TimelineTrack, VideoEvent,
)


class TimelineIRTests(unittest.TestCase):
    def test_time_interval_is_left_closed_right_open_representation(self):
        interval = TimeInterval(0, Fraction(3, 2))
        self.assertEqual(interval.start, Fraction(0))
        self.assertEqual(interval.end, Fraction(3, 2))
        self.assertEqual(interval.duration, Fraction(3, 2))

    def test_media_timeline_accepts_audio_video_and_static_visual_events(self):
        audio = AudioEvent(
            11, TimeInterval(0, 1), "audio-main", 0,
            TimeInterval(2, 3), Decimal("0.75"),
        )
        video = VideoEvent(
            22, TimeInterval(0, 1), "visual-main", 0,
            TimeInterval(5, 6),
        )
        image = ImageEvent(33, TimeInterval(1, 2), "visual-main", 1)
        svg = SvgEvent(44, TimeInterval(0, 2), "visual-main", 2)
        timeline = MediaTimeline(
            duration=2,
            tracks=(
                TimelineTrack("visual-main", "visual", 1, (video, image, svg)),
                TimelineTrack("audio-main", "audio", 0, (audio,)),
            ),
            frame_rate=Fraction(30000, 1001),
            audio_sample_rate_hz=48000,
        )
        self.assertEqual(timeline.duration, Fraction(2))
        self.assertEqual(timeline.frame_rate, Fraction(30000, 1001))
        self.assertEqual([event.resource_id for event in timeline.ordered_events],
                         [11, 22, 44, 33])

    def test_resource_ids_track_ids_and_orders_are_independent(self):
        first = ImageEvent(900, TimeInterval(0, 1), "visual", 7)
        second = ImageEvent(3, TimeInterval(0, 1), "visual", 2)
        track = TimelineTrack("visual", "visual", 5, (first, second))
        timeline = MediaTimeline(1, (track,))
        self.assertEqual([event.resource_id for event in timeline.ordered_events], [3, 900])

    def test_overlapping_events_are_allowed(self):
        first = ImageEvent(1, TimeInterval(0, 2), "visual", 0)
        second = ImageEvent(2, TimeInterval(1, 3), "visual", 1)
        timeline = MediaTimeline(3, (TimelineTrack("visual", "visual", 0, (first, second)),))
        self.assertEqual(len(timeline.ordered_events), 2)

    def test_audio_and_video_source_duration_must_match_timeline_duration(self):
        with self.assertRaises(ValueError):
            AudioEvent(1, TimeInterval(0, 2), "audio", 0, TimeInterval(0, 1))
        with self.assertRaises(ValueError):
            VideoEvent(1, TimeInterval(0, 2), "visual", 0, TimeInterval(0, 1))

    def test_static_image_and_svg_do_not_require_source_time(self):
        image = ImageEvent(1, TimeInterval(0, 3), "visual", 0)
        svg = SvgEvent(2, TimeInterval(0, 3), "visual", 1)
        track = TimelineTrack("visual", "visual", 0, (image, svg))
        self.assertEqual(len(track.events), 2)

    def test_track_kind_restricts_event_types(self):
        audio = AudioEvent(1, TimeInterval(0, 1), "a", 0, TimeInterval(0, 1))
        image = ImageEvent(2, TimeInterval(0, 1), "v", 0)
        with self.assertRaises(ValueError):
            TimelineTrack("v", "visual", 0, (audio,))
        with self.assertRaises(ValueError):
            TimelineTrack("a", "audio", 0, (image,))

    def test_event_must_belong_to_its_track(self):
        image = ImageEvent(1, TimeInterval(0, 1), "other", 0)
        with self.assertRaises(ValueError):
            TimelineTrack("visual", "visual", 0, (image,))

    def test_track_ids_must_be_unique(self):
        first = TimelineTrack("same", "visual", 0, ())
        second = TimelineTrack("same", "audio", 1, ())
        with self.assertRaises(ValueError):
            MediaTimeline(1, (first, second))

    def test_event_cannot_exceed_timeline_duration(self):
        image = ImageEvent(1, TimeInterval(0, 2), "visual", 0)
        with self.assertRaises(ValueError):
            MediaTimeline(1, (TimelineTrack("visual", "visual", 0, (image,)),))

    def test_invalid_ids_and_float_times_are_rejected(self):
        with self.assertRaises(ValueError):
            ImageEvent(True, TimeInterval(0, 1), "visual", 0)
        with self.assertRaises(TypeError):
            TimeInterval(0.1, 1)

    def test_invalid_intervals_and_gain_are_rejected(self):
        with self.assertRaises(ValueError):
            TimeInterval(1, 1)
        with self.assertRaises(ValueError):
            AudioEvent(1, TimeInterval(0, 1), "audio", 0,
                       TimeInterval(0, 1), Decimal("-0.1"))


if __name__ == "__main__":
    unittest.main()
