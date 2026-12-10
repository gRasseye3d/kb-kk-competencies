"""Offline transport tests: only a loopback HTTP fixture, never the real LLM."""
import contextlib
import json
import os
import socket
import socketserver
import subprocess
import threading
import time
import unittest
from unittest.mock import patch

from app import llm_client as client


GOOD = b'{"questions":[{"question":"Q","options":["A","B"],"correct_answer":0}]}'


@contextlib.contextmanager
def server(body=GOOD, status=200, headers=None, slow=None, framing='length'):
    requests = []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            first = self.rfile.readline()
            received = {}
            while True:
                line = self.rfile.readline()
                if line == b'\r\n':
                    break
                key, _, value = line.decode('ascii').partition(':')
                received[key.lower()] = value.strip()
            data = self.rfile.read(int(received.get('content-length', 0)))
            requests.append((first, received, data))
            length_header = (f'Content-Length: {len(body) + (10 if framing == "truncated" else 0)}\r\n'
                             if framing in ('length', 'truncated') else '')
            if framing == 'chunked':
                length_header = 'Transfer-Encoding: chunked\r\n'
            head = (f'HTTP/1.1 {status} Fixture\r\n' + length_header
                    + ''.join(f'{k}: {v}\r\n' for k, v in (headers or {}).items())
                    + '\r\n').encode('ascii')
            try:
                if slow == 'headers':
                    for char in head:
                        self.wfile.write(bytes([char]))
                        time.sleep(.03)
                else:
                    self.wfile.write(head)
                if slow == 'body':
                    for char in body:
                        self.wfile.write(bytes([char]))
                        time.sleep(.03)
                else:
                    if framing == 'chunked':
                        self.wfile.write(f'{len(body):x}\r\n'.encode() + body + b'\r\n0\r\n\r\n')
                    else:
                        self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    with socketserver.TCPServer(('127.0.0.1', 0), Handler) as httpd:
        thread = threading.Thread(target=httpd.serve_forever, kwargs={'poll_interval': .01})
        thread.start()
        try:
            with patch.dict(os.environ, {'KB_LLM_BASE_URL': f'http://127.0.0.1:{httpd.server_address[1]}'}):
                yield requests
        finally:
            httpd.shutdown()
            thread.join(timeout=2)
            if thread.is_alive():
                raise AssertionError('Fixture thread leaked')


class LLMClientTests(unittest.TestCase):
    def error(self, code, **kwargs):
        with server(**kwargs):
            with self.assertRaises(client.LLMError) as caught:
                client.generate({'page_ids': ['00000000-0000-0000-0000-000000000001']})
        self.assertEqual(caught.exception.code, code)
        self.assertNotIn('Fixture', str(caught.exception.payload()))
        return caught.exception

    def test_exact_uuid_request_fixed_path_and_no_credentials(self):
        body = {'questions_count': 2, 'answers_count': 4,
                'page_ids': ['00000000-0000-0000-0000-000000000001'],
                'topics': ['К' * 255] + ['Extra ' + str(i) for i in range(9)]}
        with server() as requests:
            result = client.generate(body)
        self.assertEqual(result.payload, json.loads(GOOD))
        self.assertEqual(result.text, GOOD.decode())
        self.assertTrue(result.endpoint.endswith(client.PATH))
        first, headers, raw = requests[0]
        self.assertEqual(first, b'POST /questions/generate HTTP/1.1\r\n')
        self.assertEqual(json.loads(raw), body)
        self.assertEqual(set(headers), {'host', 'content-type', 'accept', 'accept-encoding',
                                       'connection', 'content-length'})

    def test_configuration_only_origin_http_or_https(self):
        for value in ('', 'file:///tmp/a', 'ftp://host', 'http://user:secret@host',
                      'http://host/path', 'http://host?target=x', 'http://host/#fragment',
                      'http://host:65536', 'http://host:0', 'http://host\r\nEvil: x'):
            with self.subTest(value=value), patch.dict(os.environ, {'KB_LLM_BASE_URL': value}), \
                 patch.object(client, 'connect') as connect:
                with self.assertRaises(client.LLMError) as caught:
                    client.generate({})
                self.assertEqual(caught.exception.status, '503 Service Unavailable')
                connect.assert_not_called()
        with patch.dict(os.environ, {'KB_LLM_BASE_URL': 'https://example.invalid/'}):
            self.assertEqual(client.endpoint_config()[-1], 'https://example.invalid' + client.PATH)

    def test_redirects_and_rejections_are_not_followed_or_retried(self):
        for status in (301, 302, 307, 308, 401, 404, 422, 500):
            with self.subTest(status=status), server(body=b'<secret upstream HTML>', status=status,
                    headers={'Location': 'http://127.0.0.1:1/forbidden'}) as requests:
                with self.assertRaises(client.LLMError) as caught:
                    client.generate({})
                self.assertEqual(len(requests), 1)
                self.assertEqual(caught.exception.payload(), {
                    'error': 'Question generation service rejected the request',
                    'code': 'llm_request_rejected', 'upstream_status': status,
                    'details': {'upstream_status': status}})

    def test_strict_json_and_response_shape(self):
        for body in (b'<html>secret</html>', b'{"questions":[{}],"x":1,"x":2}',
                     b'{"questions":[{}],"x":NaN}', b'{"questions":[{}],"x":1e309}',
                     b'{"questions":[{}],"x":"\\ud800"}', b'{"questions":[{}],"x":"\\u0000"}',
                     b'{"questions":[{}],"x":"\xff"}', b'{"questions":[]}', b'[]',
                     json.dumps({'questions': [{}] * 31}).encode(),
                     b'{"questions":[{}],"x":' + b'[' * 21 + b'1' + b']' * 21 + b'}'):
            with self.subTest(body=body[:60]):
                self.error('llm_invalid_response', body=body)

    def test_compression_not_accepted(self):
        self.error('llm_invalid_response', headers={'Content-Encoding': 'gzip'})

    def test_size_limit_at_boundary_and_beyond(self):
        prefix, suffix = b'{"questions":[{}],"metadata":"', b'"}'
        body = prefix + b'x' * (client.MAX_RESPONSE - len(prefix) - len(suffix)) + suffix
        with server(body=body):
            self.assertEqual(len(client.generate({}).text), client.MAX_RESPONSE)
        self.error('llm_response_too_large', body=body + b' ')

    def test_chunked_and_close_delimited_responses_are_also_bounded(self):
        for framing in ('chunked', 'close'):
            with self.subTest(framing=framing):
                with server(framing=framing):
                    self.assertEqual(client.generate({}).payload, json.loads(GOOD))
                self.error('llm_response_too_large', framing=framing,
                           body=GOOD + b' ' * client.MAX_RESPONSE)

    def test_truncated_response_is_rejected_and_connection_closed(self):
        self.error('llm_invalid_response', framing='truncated')

    def test_total_deadline_bounds_slow_headers_and_slow_stream(self):
        for slow in ('headers', 'body'):
            with self.subTest(slow=slow), patch.object(client, 'TOTAL_TIMEOUT', .16):
                started = time.monotonic()
                error = self.error('llm_timeout', slow=slow)
                self.assertEqual(error.status, '504 Gateway Timeout')
                self.assertLess(time.monotonic() - started, .7)

    def test_network_and_connect_timeout_safe_errors_no_retry(self):
        for exc, code, status in ((socket.timeout('secret'), 'llm_timeout', '504 Gateway Timeout'),
                                  (OSError('secret'), 'llm_network_error', '502 Bad Gateway')):
            with patch.dict(os.environ, {'KB_LLM_BASE_URL': 'http://127.0.0.1:1'}), \
                 patch.object(client, 'connect', side_effect=exc) as connect:
                with self.assertRaises(client.LLMError) as caught:
                    client.generate({})
                self.assertEqual((caught.exception.code, caught.exception.status), (code, status))
                self.assertNotIn('secret', str(caught.exception.payload()))
                connect.assert_called_once()

    def test_dns_timeout_is_bounded_child_not_background_thread(self):
        with patch.object(client.subprocess, 'run', side_effect=subprocess.TimeoutExpired('dns', 1)) as run:
            with self.assertRaises(TimeoutError):
                client.resolve('example.invalid', 80, time.monotonic() + .1)
        self.assertLessEqual(run.call_args.kwargs['timeout'], .1)
        with patch.object(client, 'resolve', return_value=[(socket.AF_INET, ('127.0.0.1', 1))]), \
             patch.object(client.socket, 'socket') as sock:
            sock.return_value.connect.side_effect = OSError('no connection')
            with self.assertRaises(OSError):
                client.connect('127.0.0.1', 1, 'http', time.monotonic() + 45)
            self.assertLessEqual(sock.return_value.settimeout.call_args.args[0], 5)
            sock.return_value.close.assert_called_once()

    def test_resource_limits_wire_and_remaining_time(self):
        sock = unittest.mock.Mock()
        reader = client.DeadlineReader(sock, time.monotonic() + 1)
        sock.recv_into.return_value = client.MAX_RESPONSE + 128 * 1024 + 1
        with self.assertRaises(client.LLMError):
            reader.readinto(bytearray(1))
        with self.assertRaises(TimeoutError):
            client.remaining(time.monotonic() - 1)


if __name__ == '__main__':
    unittest.main()
