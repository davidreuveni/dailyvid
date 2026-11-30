import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import send_link
from utils import video_split


class SendLinkEncodingTests(unittest.TestCase):
    def test_original_is_encoded_once_per_part_with_audio_fix(self):
        for duration, lengths in [(45, [45]), (180, [90, 90]), (200, [200 / 3] * 3), (182, [90, 90])]:
            with self.subTest(duration=duration), tempfile.TemporaryDirectory() as tmp:
                source = Path(tmp) / 'download.webm'
                source.write_bytes(b'source')
                durations = {source: duration}
                commands = []

                def run(name, command, output):
                    self.assertEqual(name, 'ffmpeg')
                    self.assertEqual(command[command.index('-i') + 1], str(source))
                    commands.append(command)
                    durations[output] = float(command[command.index('-t') + 1])
                    output.write_bytes(b'encoded')
                    return 1.0

                with patch.dict(os.environ, {'ALLOW_FAST_CUT': 'true'}), \
                     patch.object(video_split, 'get_video_duration_seconds', side_effect=lambda p: durations[p]), \
                     patch.object(video_split, '_run_command', side_effect=run), \
                     patch.object(video_split, 'get_video_info', return_value={'codec': 'av1', 'bitrate': 2_000_000}):
                    parts = video_split.split_video_if_needed(source, 90, tmp, prepare_for_whatsapp=True, compression=3)
                self.assertEqual(len(commands), len(lengths))
                self.assertEqual(len(parts), len(lengths))
                for index, (command, length) in enumerate(zip(commands, lengths)):
                    self.assertAlmostEqual(float(command[command.index('-t') + 1]), length)
                    self.assertAlmostEqual(float(command[command.index('-ss') + 1]), sum(lengths[:index]))
                    for flag, value in [('-c:v', 'h264_vaapi'), ('-c:a', 'aac'), ('-ac', '2'), ('-rc_mode', 'VBR'), ('-b:v', '3000000')]:
                        self.assertEqual(command[command.index(flag) + 1], value)

    def test_custom_preparation_settings(self):
        with patch.dict(os.environ, {'VIDEO_QP': '25', 'AUDIO_BITRATE': '128k', 'VAAPI_DEVICE': '/dev/dri/renderD129'}):
            command = video_split._reencode_cmd(Path('in.webm'), Path('out.mp4'), 0, 30, prepare_for_whatsapp=True)
        for flag, value in [('-qp', '25'), ('-b:a', '128k'), ('-vaapi_device', '/dev/dri/renderD129')]:
            self.assertEqual(command[command.index(flag) + 1], value)

    def test_regular_short_video_still_passes_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'ready.mp4'
            source.write_bytes(b'ready')
            with patch.object(video_split, 'get_video_duration_seconds', return_value=30), \
                 patch.object(video_split, '_run_command') as run:
                self.assertEqual(video_split.split_video_if_needed(source, 90, tmp), [source])
                run.assert_not_called()

    def test_main_sends_prepared_parts(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'original.webm'
            parts = [Path(tmp) / 'part_001.mp4', Path(tmp) / 'part_002.mp4']
            config = SimpleNamespace(temp_dir=tmp, whatsapp_api_url='http://example.invalid',
                                     caption='caption', max_segment_seconds=90, link_recipients=['unused'])
            with patch.object(send_link, 'load_config', return_value=config), \
                 patch.object(send_link, 'setup_logging'), \
                 patch.object(send_link, 'download_video', return_value=(source, 'title')), \
                 patch.object(send_link, 'split_video_if_needed', return_value=parts) as split, \
                 patch.object(send_link, 'send_all') as send:
                send_link.main(['https://example.com/video', 'target@g.us', '-c', '4'])
                split.assert_called_once_with(source, 90, tmp, prepare_for_whatsapp=True, compression=4)
                send.assert_called_once_with(config, source, parts, ['target@g.us'], [],
                                             'title', 'title\ncaption', 'https://example.com/video')
                self.assertEqual(config.link_recipients, [])
