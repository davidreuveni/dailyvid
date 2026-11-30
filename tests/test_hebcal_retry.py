import unittest
from unittest.mock import Mock, patch, call

import requests
from utils.zman import _dailyvid_zman as zman


def response(payload):
    result = Mock()
    result.json.return_value = payload
    return result


class HebcalRetryTests(unittest.TestCase):
    def setUp(self):
        enabled = patch.object(zman, 'CHECK_ZMAN_MELACHA', True)
        enabled.start()
        self.addCleanup(enabled.stop)

    def test_recovers_after_ssl_http_and_invalid_json_errors(self):
        invalid_json = response(None)
        invalid_json.json.side_effect = ValueError('invalid JSON')
        with patch.object(zman.requests, 'get', side_effect=[
            requests.exceptions.SSLError('EOF'), requests.exceptions.HTTPError('503'),
            invalid_json, response({'status': {'isAssurBemlacha': False}}),
        ]) as get, patch.object(zman.time, 'sleep') as sleep:
            zman.check_zman_melacha()
            self.assertEqual(get.call_count, 4)
            self.assertEqual(sleep.call_args_list, [call(600), call(1800), call(3600)])

    def test_fails_after_four_errors(self):
        with patch.object(zman.requests, 'get', side_effect=requests.exceptions.Timeout('timeout')) as get, \
             patch.object(zman.time, 'sleep') as sleep:
            with self.assertRaises(SystemExit) as error:
                zman.check_zman_melacha()
            self.assertEqual(error.exception.code, 1)
            self.assertEqual(get.call_count, 4)
            self.assertEqual(sleep.call_args_list, [call(600), call(1800), call(3600)])

    def test_invalid_response_is_retried(self):
        for payload in (None, [], {}, {'status': None}, {'status': {'isAssurBemlacha': 'false'}}):
            with self.subTest(payload=payload), patch.object(zman.requests, 'get', side_effect=[
                response(payload), response({'status': {'isAssurBemlacha': False}}),
            ]), patch.object(zman.time, 'sleep') as sleep:
                zman.check_zman_melacha()
                sleep.assert_called_once_with(600)

    def test_prohibited_response_stops_immediately(self):
        with patch.object(zman.requests, 'get', return_value=response({'status': {'isAssurBemlacha': True}})) as get, \
             patch.object(zman.time, 'sleep') as sleep:
            with self.assertRaisesRegex(SystemExit, 'Blocked'):
                zman.check_zman_melacha()
            get.assert_called_once()
            sleep.assert_not_called()

    def test_success_does_not_wait(self):
        with patch.object(zman.requests, 'get', return_value=response({'status': {'isAssurBemlacha': False}})) as get, \
             patch.object(zman.time, 'sleep') as sleep:
            zman.check_zman_melacha()
            get.assert_called_once()
            sleep.assert_not_called()

    def test_disabled_check_makes_no_request(self):
        with patch.object(zman, 'CHECK_ZMAN_MELACHA', False), \
             patch.object(zman.requests, 'get') as get, patch.object(zman.time, 'sleep') as sleep:
            zman.check_zman_melacha()
            get.assert_not_called()
            sleep.assert_not_called()
