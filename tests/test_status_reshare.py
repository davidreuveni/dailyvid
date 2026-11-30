import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from utils import whatsapp


class StatusReshareTests(unittest.TestCase):
    def test_reshare_flag_is_only_sent_for_status(self):
        config = SimpleNamespace(
            whatsapp_api_url="https://example.invalid",
            whatsapp_api_username="test", whatsapp_api_pwd="test",
        )
        response = Mock(ok=True, status_code=200, text="ok")
        response.json.return_value = {"results": {"message_id": "sent"}}
        with tempfile.TemporaryDirectory() as directory:
            media = Path(directory) / "image.jpg"
            media.write_bytes(b"test media")
            for target in ("status@broadcast", "group@g.us", "123@s.whatsapp.net"):
                with self.subTest(target=target), patch.object(whatsapp.requests, "post", return_value=response) as post:
                    result = whatsapp.send_picture(config, target, media, "caption", "jelly")
                    self.assertEqual(result, "sent")
                    data = post.call_args.kwargs["data"]
                    if target == "status@broadcast":
                        self.assertEqual(data["allow_reshare"], "true")
                    else:
                        self.assertNotIn("allow_reshare", data)
                    self.assertEqual(data["caption"], "caption")
                    self.assertEqual(post.call_args.kwargs["headers"]["X-Device-Id"], "jelly")
