import tempfile
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import send
from utils import getvideo
from utils.whatsapp import _build_delivery_jobs


class CaptionOverrideTests(unittest.TestCase):
    def test_comment_lines_are_ignored_without_warnings(self):
        with patch.object(getvideo.logging, 'warning') as warning:
            for line in ('# Holiday overrides', '   # 2026-09-20: /video.mp4', '\t# comment'):
                self.assertIsNone(getvideo.parse_override_line(line, date(2026, 9, 20)))
            warning.assert_not_called()

    def test_formats_and_caption_escaping(self):
        today = date(2026, 9, 20)
        path = '/JELpool/Backup/האדמור/videos/סלחתי כדברך [qltFQYxHodY].mp4'
        for prefix in ('', '2026-09-20: ', '20/09/2026: '):
            for suffix, caption in (('', None), (' : "🔥גמר חתימה טובה!🔥"', '🔥גמר חתימה טובה!🔥'),
                                    (' : ""', ''), (' : "line one\\nline \\"two\\" : three"', 'line one\nline "two" : three')):
                with self.subTest(prefix=prefix, suffix=suffix):
                    selection = getvideo.parse_override_line(prefix + path + suffix, today)
                    self.assertEqual(selection.path, Path(path))
                    self.assertEqual(selection.caption_prefix, caption)
        self.assertIsNone(getvideo.parse_override_line('2026-09-21: ' + path, today))
        self.assertIsNone(getvideo.parse_override_line(path + ' : "unclosed', today))
        self.assertEqual(getvideo.parse_override_line('/videos/12:30.mp4', today).path, Path('/videos/12:30.mp4'))

    def test_selection_preserves_caption_and_test_mode_preserves_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            video = root / 'video.mp4'
            video.touch()
            overrides = root / 'overrides.txt'
            history = root / 'history.txt'
            original = f'{video} : "special"\n'
            overrides.write_text(original)
            with patch.object(getvideo, 'get_video_duration_seconds', return_value=10):
                for test_mode in (True, False):
                    selection = getvideo.choose_override_video(str(overrides), str(history), 5, test_mode)
                    self.assertEqual(selection, getvideo.VideoSelection(video, 'special'))
                    self.assertEqual(overrides.read_text(), original if test_mode else '')
                    self.assertEqual(history.exists(), not test_mode)

    def test_invalid_override_does_not_leak_caption_to_random_video(self):
        with tempfile.TemporaryDirectory() as directory:
            overrides = Path(directory) / 'overrides.txt'
            overrides.write_text(f'{directory}/missing.mp4 : "special"\n')
            with patch.object(getvideo, 'OVERRIDE_VIDEO_FILE', str(overrides)), \
                 patch.object(getvideo, 'STATE_FILE', str(Path(directory) / 'state')), \
                 patch.object(getvideo, 'list_videos', return_value=[Path('/random.mp4')]), \
                 patch.object(getvideo, 'choose_random_video', return_value=Path('/random.mp4')):
                self.assertEqual(getvideo.get_video_selection(True, False), getvideo.VideoSelection(Path('/random.mp4')))

    def test_sender_uses_override_for_whole_and_split_videos(self):
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / 'video.mp4'
            video.touch()
            for caption in (None, '', '🔥גמר חתימה טובה!🔥'):
                for count in (1, 2):
                    with self.subTest(caption=caption, count=count):
                        config = SimpleNamespace(test=True, ffmpeg_test=False, compression=None, whatsapp_api_url='unused',
                                                 video_dir=directory, caption='default prefix\nregular body',
                                                 caption_body='\nregular body', link_caption='link default',
                                                 link_recipients=[], max_segment_seconds=90, temp_dir=directory)
                        parts = [Path(directory) / f'part{i}.mp4' for i in range(count)]
                        with patch.object(send, 'load_config', return_value=config), \
                             patch.object(send, 'setup_logging'), \
                             patch.object(send, 'get_video_selection', return_value=getvideo.VideoSelection(video, caption)), \
                             patch.object(send, 'extract_video_title', return_value='title'), \
                             patch.object(send, 'split_video_if_needed', return_value=parts), \
                             patch.object(send, 'build_delivery_groups', return_value=(['group'], ['uncut'])), \
                             patch.object(send, 'send_all') as deliver, \
                             patch.object(send.shutil, 'rmtree'):
                            send.main()
                        args = deliver.call_args.args
                        jobs = _build_delivery_jobs(*args[:7])
                        expected = 'default prefix\nregular body' if caption is None else f'{caption}\nregular body'.strip()
                        self.assertEqual(jobs[-1].caption, f'title\n{expected}'.strip())
                        for index, job in enumerate(jobs[:-1], 1):
                            title = 'title' if count == 1 else f'title ({index}/{count})'
                            self.assertEqual(job.caption, f'{title}\n{expected}'.strip())
                        self.assertEqual(config.link_caption, 'link default')


if __name__ == '__main__':
    unittest.main()
