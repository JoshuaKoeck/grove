"""Just enough of WebSockets (RFC 6455) for grove's terminals: the handshake, and frames both ways."""

from __future__ import annotations

import base64
import hashlib
import struct
import threading
from typing import BinaryIO

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # RFC 6455
TEXT, BINARY, CLOSE, PING, PONG = 0x1, 0x2, 0x8, 0x9, 0xA
MAX = 16 * 1024 * 1024


def accept_key(key: str) -> str:
    return base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()


class Closed(Exception):
    pass


class WebSocket:
    """One connection, after the handshake. recv() from one thread; send_*() from any."""

    def __init__(self, rfile: BinaryIO, wfile: BinaryIO) -> None:
        self.rfile = rfile
        self.wfile = wfile
        self.lock = threading.Lock()
        self.closed = False

    # -------------------------------------------------- sending

    def _send(self, opcode: int, payload: bytes) -> None:
        n = len(payload)
        if n < 126:
            head = struct.pack("!BB", 0x80 | opcode, n)
        elif n < 1 << 16:
            head = struct.pack("!BBH", 0x80 | opcode, 126, n)
        else:
            head = struct.pack("!BBQ", 0x80 | opcode, 127, n)
        with self.lock:
            if self.closed:
                raise Closed()
            try:
                self.wfile.write(head + payload)
                self.wfile.flush()
            except OSError as e:
                self.closed = True
                raise Closed() from e

    def send_text(self, text: str) -> None:
        self._send(TEXT, text.encode("utf-8"))

    def send_binary(self, data: bytes) -> None:
        self._send(BINARY, data)

    def close(self, code: int = 1000) -> None:
        try:
            self._send(CLOSE, struct.pack("!H", code))
        except Closed:
            pass
        self.closed = True

    # -------------------------------------------------- receiving

    def _read(self, n: int) -> bytes:
        data = b""
        while len(data) < n:
            chunk = self.rfile.read(n - len(data))
            if not chunk:
                raise Closed()
            data += chunk
        return data

    def recv(self) -> tuple[int, bytes]:
        """The next message (TEXT or BINARY, and its data). Answers pings; raises Closed at the end."""
        message, kind = b"", 0
        while True:
            b1, b2 = self._read(2)
            fin, opcode = b1 & 0x80, b1 & 0x0F
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            if n > MAX:
                raise Closed()
            mask = self._read(4) if b2 & 0x80 else b""
            payload = self._read(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload)) if n < 64 else _unmask(payload, mask)
            if opcode == CLOSE:
                self.close()
                raise Closed()
            if opcode == PING:
                self._send(PONG, payload)
                continue
            if opcode == PONG:
                continue
            if opcode in (TEXT, BINARY):
                kind, message = opcode, payload
            else:  # a continuation
                message += payload
            if fin:
                return kind, message


def _unmask(payload: bytes, mask: bytes) -> bytes:
    """XOR with the 4-byte mask, a machine word at a time (fast enough for pastes)."""
    n = len(payload)
    key = int.from_bytes(mask * ((n + 3) // 4), "little")
    return (int.from_bytes(payload, "little") ^ (key & ((1 << (8 * n)) - 1))).to_bytes(n, "little")
