import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import send
from utils.getvideo import VideoSelection


class SendCompressionTests(unittest.TestCase):
    def test_options_can_surround_modes(self):
        for argv in (['test', 'motzei', '-c', '3'], ['-c', '3', 'test', 'motzei'],
                     ['test', '--compression', '3', 'motzei'], ['test', 'motzei', '--compression=3']):
            parsed = send.parse_args(argv)
            self.assertEqual(parsed.compression, 3)
            modes = set(parsed.modes)
            self.assertEqual(send.target_mode(modes), 'test')
            self.assertEqual(send.caption_prefix_mode(modes), 'motzei')

    def test_existing_modes_without_flags(self):
        self.assertIsNone(send.parse_args([]).compression)
        for mode in send.TEST_ARGS | send.MOTZEI_ARGS | {'shishi'}:
            parsed = send.parse_args([mode])
            self.assertEqual(parsed.modes, [mode])
            self.assertIsNone(parsed.compression)

    def test_invalid_values_fail_before_loading_settings(self):
        for argv in (['-c'], ['-c', '0'], ['-c', '11'], ['-c', '1.5']):
            with patch('sys.stderr', new=io.StringIO()), patch.object(send, 'load_settings') as settings:
                with self.assertRaises(SystemExit):
                    send.load_config(argv)
                settings.assert_not_called()

    def test_config_keeps_compression_separate_from_modes(self):
        settings = {
            'caption': {'prefix': {'regular': 'regular', 'motzei': 'weekly'}, 'caption': ' body', 'link_caption': ''},
            'targets': {'test': {'whatsapp_recipients': ['test@g.us']}, 'regular': {'whatsapp_recipients': ['regular@g.us']}},
        }
        with patch.object(send, 'load_dailyvid_env'), patch.object(send, 'load_settings', return_value=settings), \
             patch.object(send, 'make_temp_dir', return_value='/tmp/unused'):
            config = send.load_config(['test', '-c', '4', 'motzei'])
        self.assertEqual(config.compression, 4)
        self.assertEqual(config.whatsapp_recipients, ['test@g.us'])
        self.assertTrue(config.test)
        self.assertEqual(config.caption, 'weekly body')

    def test_main_passes_level_to_encoder(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / 'source.mp4'
            source.touch()
            config = SimpleNamespace(compression=6, test=True, ffmpeg_test=False, whatsapp_api_url='unused',
                                     video_dir=tmp, caption='caption', max_segment_seconds=90, temp_dir=tmp,
                                     link_recipients=[], link_caption='')
            parts = [Path(tmp) / 'encoded.mp4']
            with patch.object(send, 'load_config', return_value=config), patch.object(send, 'setup_logging'), \
                 patch.object(send, 'get_video_selection', return_value=VideoSelection(source)), \
                 patch.object(send, 'extract_video_title', return_value='title'), \
                 patch.object(send, 'split_video_if_needed', return_value=parts) as split, \
                 patch.object(send, 'build_delivery_groups', return_value=(['target@g.us'], [])), \
                 patch.object(send, 'send_all') as deliver:
                send.main()
                split.assert_called_once_with(source, 90, tmp, compression=6)
                self.assertEqual(deliver.call_args.args[2], parts)
