"""Bounded, server-only LLM transport. No redirects, retries, or caller headers."""
import http.client
import io
import ipaddress
import json
import os
import socket
import ssl
import subprocess
import sys
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import question_import_validation as validation

PATH = '/questions/generate'
CONNECT_TIMEOUT = 5
TOTAL_TIMEOUT = 45
MAX_RESPONSE = 512 * 1024


class LLMError(Exception):
    def __init__(self, code, status='502 Bad Gateway', upstream_status=None):
        super().__init__(code)
        self.code = code
        self.status = status
        self.upstream_status = upstream_status

    def payload(self):
        messages = {
            'llm_not_configured': 'Question generation is not configured',
            'llm_invalid_config': 'Question generation configuration is invalid',
            'llm_timeout': 'Question generation timed out',
            'llm_request_rejected': 'Question generation service rejected the request',
            'llm_network_error': 'Question generation service is unavailable',
            'llm_invalid_response': 'Question generation service returned an invalid response',
            'llm_response_too_large': 'Question generation response exceeds 512 KiB',
        }
        result = {'error': messages[self.code], 'code': self.code}
        if self.upstream_status is not None:
            result['upstream_status'] = self.upstream_status
            # app.api preserves structured error.details, not arbitrary top-level
            # fields. Keep the API field and expose the safe integer to the UI.
            result['details'] = {'upstream_status': self.upstream_status}
        return result


@dataclass(frozen=True)
class GeneratedResponse:
    payload: dict
    text: str
    endpoint: str


def endpoint_config():
    """Only the operator's origin is configurable; the path is always fixed."""
    value = os.environ.get('KB_LLM_BASE_URL', '').strip()
    if not value:
        raise LLMError('llm_not_configured', '503 Service Unavailable')
    try:
        parsed = urlsplit(value)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.path not in ('', '/') or parsed.query or parsed.fragment
                or any(ord(c) <= 32 or ord(c) == 127 for c in value)):
            raise ValueError('Invalid origin')
        host = parsed.hostname.encode('idna').decode('ascii')
        port = parsed.port if parsed.port is not None else (443 if parsed.scheme == 'https' else 80)
        if not 1 <= port <= 65535:
            raise ValueError('Invalid port')
        authority = ('[' + host + ']' if ':' in host else host)
        if parsed.port is not None:
            authority += ':' + str(port)
        return parsed.scheme, host, port, authority, parsed.scheme + '://' + authority + PATH
    except (ValueError, UnicodeError):
        raise LLMError('llm_invalid_config', '503 Service Unavailable') from None


def remaining(deadline):
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError()
    return seconds


def resolve(host, port, deadline):
    # getaddrinfo's resolver can ignore socket timeouts. Isolate hostname DNS in
    # a short-lived child, killed AND reaped by run() on timeout; no orphan threads.
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        command = ('import json,socket,sys; print(json.dumps(socket.getaddrinfo('
                   'sys.argv[1],int(sys.argv[2]),type=socket.SOCK_STREAM)))')
        try:
            result = subprocess.run([sys.executable, '-c', command, host, str(port)],
                                    capture_output=True, check=True,
                                    timeout=remaining(deadline))
        except subprocess.TimeoutExpired:
            raise TimeoutError() from None
        except subprocess.CalledProcessError:
            raise OSError('DNS resolution failed') from None
        return [(family, tuple(address)) for family, _, _, _, address in json.loads(result.stdout)]
    family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
    return [(family, (host, port, 0, 0) if address.version == 6 else (host, port))]


def connect(host, port, scheme, deadline):
    connect_deadline = min(deadline, time.monotonic() + CONNECT_TIMEOUT)
    addresses = resolve(host, port, connect_deadline)
    for index, (family, address) in enumerate(addresses):
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.settimeout(remaining(connect_deadline))
            sock.connect(address)
            if scheme == 'https':
                context = ssl.create_default_context()
                sock.settimeout(remaining(connect_deadline))
                sock = context.wrap_socket(sock, server_hostname=host)
            return sock
        except BaseException as exc:
            sock.close()
            if not isinstance(exc, OSError) or index == len(addresses) - 1:
                raise
    raise OSError('No addresses')


class DeadlineReader(io.RawIOBase):
    def __init__(self, sock, deadline):
        self.sock, self.deadline = sock, deadline
        self.wire_bytes = 0

    def readable(self):
        return True

    def readinto(self, buffer):
        self.sock.settimeout(remaining(self.deadline))
        count = self.sock.recv_into(buffer)
        self.wire_bytes += count
        # Also bound chunk framing, headers and trailers, not just decoded JSON.
        if self.wire_bytes > MAX_RESPONSE + 128 * 1024:
            raise LLMError('llm_response_too_large')
        return count


class ResponseSocket:
    def __init__(self, sock, deadline):
        self.reader = DeadlineReader(sock, deadline)

    def makefile(self, *args, **kwargs):
        return io.BufferedReader(self.reader)


def generate(body):
    scheme, host, port, authority, endpoint = endpoint_config()
    deadline = time.monotonic() + TOTAL_TIMEOUT
    sock = response = None
    try:
        sock = connect(host, port, scheme, deadline)
        raw = json.dumps(body, ensure_ascii=True, separators=(',', ':')).encode('ascii')
        headers = (f'POST {PATH} HTTP/1.1\r\nHost: {authority}\r\n'
                   'Content-Type: application/json\r\nAccept: application/json\r\n'
                   'Accept-Encoding: identity\r\nConnection: close\r\n'
                   f'Content-Length: {len(raw)}\r\n\r\n').encode('ascii')
        sock.settimeout(remaining(deadline))
        sock.sendall(headers + raw)
        response = http.client.HTTPResponse(ResponseSocket(sock, deadline))
        response.begin()
        if not 200 <= response.status < 300:
            raise LLMError('llm_request_rejected', upstream_status=response.status)
        if response.getheader('Content-Encoding', 'identity').lower() != 'identity':
            raise LLMError('llm_invalid_response')
        if response.length is not None and response.length > MAX_RESPONSE:
            raise LLMError('llm_response_too_large')
        chunks, size = [], 0
        while True:
            remaining(deadline)
            chunk = response.read1(min(8192, MAX_RESPONSE + 1 - size))
            if not chunk:
                break
            size += len(chunk)
            if size > MAX_RESPONSE:
                raise LLMError('llm_response_too_large')
            chunks.append(chunk)
        if response.length not in (None, 0):
            raise LLMError('llm_invalid_response')
        try:
            text = b''.join(chunks).decode('utf-8')
            payload, items = validation.parse(text)
            if not isinstance(payload, dict) or not 1 <= len(items) <= 30:
                raise ValueError('Invalid response envelope')
        except (ValueError, UnicodeError, RecursionError):
            raise LLMError('llm_invalid_response') from None
        remaining(deadline)
        return GeneratedResponse(payload, text, endpoint)
    except (TimeoutError, socket.timeout):
        raise LLMError('llm_timeout', '504 Gateway Timeout') from None
    except http.client.HTTPException:
        raise LLMError('llm_invalid_response') from None
    except OSError:
        raise LLMError('llm_network_error') from None
    finally:
        if response is not None:
            response.close()
        if sock is not None:
            sock.close()
