import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from utils.whatsapp import send_all


class DeviceSelectionTests(unittest.TestCase):
    def test_jelly_used_for_direct_forward_and_link_delivery(self):
        for forward in (False, True):
            with self.subTest(forward=forward):
                config = SimpleNamespace(link_recipients=['link@g.us'], use_forward=forward)
                with patch('utils.whatsapp.requests.get') as get, \
                     patch('utils.whatsapp._build_delivery_jobs', return_value=['job']), \
                     patch('utils.whatsapp._send_job', return_value=True) as direct, \
                     patch('utils.whatsapp._send_jobs_with_forward', return_value=True) as forwarded, \
                     patch('utils.whatsapp._send_link_job', return_value=True) as link:
                    video = Path('video.mp4')
                    send_all(config, video, [video], ['group@g.us'], [], 'title', 'caption', 'https://example.com')
                    get.assert_not_called()
                    delivery = forwarded if forward else direct
                    delivery.assert_called_once()
                    self.assertEqual(delivery.call_args.args[-1], 'jelly')
                    link.assert_called_once()
                    self.assertEqual(link.call_args.args[-1], 'jelly')
