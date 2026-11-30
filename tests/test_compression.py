import io
import unittest
from pathlib import Path
from unittest.mock import patch

from send_link import parse_args
from utils.video_split import compression_bitrate, _reencode_cmd


class CompressionTests(unittest.TestCase):
    def test_aliases_and_all_levels(self):
        for flag in ('-c', '--compression'):
            for level in range(1, 11):
                self.assertEqual(parse_args(['URL', 'group@g.us', flag, str(level)]).compression, level)
        self.assertIsNone(parse_args(['URL', 'group@g.us']).compression)

    def test_invalid_cli_values(self):
        for value in ('0', '11', '2.5', 'high'):
            with self.subTest(value=value), patch('sys.stderr', new=io.StringIO()), self.assertRaises(SystemExit):
                parse_args(['URL', 'group@g.us', '-c', value])

    def test_levels_decrease_and_scale_with_source(self):
        rates = [compression_bitrate({'codec': 'h264', 'bitrate': 2_000_000}, n) for n in range(1, 11)]
        self.assertTrue(all(a > b for a, b in zip(rates, rates[1:])))
        for level, rate in enumerate(rates, 1):
            self.assertEqual(compression_bitrate({'codec': 'h264', 'bitrate': 4_000_000}, level), rate * 2)
        self.assertEqual(rates[0], 3_000_000)
        self.assertEqual(rates[-1], 240_000)

    def test_efficient_codecs_get_extra_budget_and_minimum_applies(self):
        for codec in ('hevc', 'h265', 'av1', 'vp9'):
            self.assertGreater(compression_bitrate({'codec': codec, 'bitrate': 2_000_000}, 5),
                               compression_bitrate({'codec': 'h264', 'bitrate': 2_000_000}, 5))
        self.assertEqual(compression_bitrate({'codec': 'h264', 'bitrate': 100_000}, 10), 64_000)

    def test_invalid_internal_values(self):
        for value in (0, 11, 1.5, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                compression_bitrate({'codec': 'h264', 'bitrate': 2_000_000}, value)

    def test_compression_keeps_dimensions_and_frame_rate(self):
        with patch('utils.video_split.get_video_info', return_value={'codec': 'hevc', 'bitrate': 2_000_000}):
            command = _reencode_cmd(Path('source.mp4'), Path('output.mp4'), 0, 40, compression=10)
        self.assertNotIn('-qp', command)
        self.assertNotIn('-r', command)
        self.assertNotIn('-s', command)
        self.assertEqual(command[command.index('-vf') + 1], 'format=nv12,hwupload')
        self.assertEqual(command[command.index('-b:v') + 1], '360000')
