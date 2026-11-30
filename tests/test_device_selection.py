import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from utils.whatsapp import send_all


class DeviceSelectionTests(unittest.TestCase):
    def test_direct_images_use_jelly_without_discovery(self):
        config = SimpleNamespace(use_forward=False, ad_test_mode=False)
        with patch('utils.whatsapp.send_picture', return_value='message') as send, patch('requests.get') as get:
            send_all(config, Path('image.jpg'), ['group@g.us'], 'caption')
            send.assert_called_once_with(config, 'group@g.us', Path('image.jpg'), 'caption', 'jelly')
            get.assert_not_called()

    def test_forwarded_images_use_jelly_without_discovery(self):
        config = SimpleNamespace(use_forward=True, ad_test_mode=False)
        with patch('utils.whatsapp.send_picture', return_value='message') as send, \
             patch('utils.whatsapp.forward_message') as forward, patch('requests.get') as get:
            send_all(config, Path('image.jpg'), ['first@g.us', 'second@g.us'], 'caption')
            self.assertEqual(send.call_args.args[-1], 'jelly')
            forward.assert_called_once_with(config, 'second@g.us', 'message', 'jelly')
            get.assert_not_called()

    def test_adtest_does_not_access_network(self):
        config = SimpleNamespace(use_forward=True, ad_test_mode=True)
        with patch('requests.get') as get, patch('requests.post') as post, patch('builtins.print'):
            send_all(config, Path('image.jpg'), ['group@g.us'], 'caption')
            get.assert_not_called()
            post.assert_not_called()
