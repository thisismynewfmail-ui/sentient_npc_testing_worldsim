"""Minimal RFC 6455 WebSocket server-side implementation (stdlib only)."""
import base64
import hashlib
import json
import socket
import struct
import threading

GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
OP_CONT, OP_TEXT, OP_BIN, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA
MAX_MESSAGE = 8 * 1024 * 1024


def accept_key(key):
    return base64.b64encode(hashlib.sha1((key + GUID).encode("ascii")).digest()).decode("ascii")


def _unmask(payload, mask):
    n = len(payload)
    if n == 0:
        return b""
    m = (mask * (n // 4 + 1))[:n]
    return (int.from_bytes(payload, "big") ^ int.from_bytes(m, "big")).to_bytes(n, "big")


class WebSocket:
    def __init__(self, sock, rfile):
        self.sock = sock
        self.rfile = rfile
        self.lock = threading.Lock()
        self.closed = False
        self.sent_bytes = 0
        self.recv_bytes = 0
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except OSError:
            pass

    # -- sending -----------------------------------------------------------
    def _send(self, op, payload):
        n = len(payload)
        head = bytearray([0x80 | op])
        if n < 126:
            head.append(n)
        elif n < 65536:
            head.append(126)
            head += struct.pack(">H", n)
        else:
            head.append(127)
            head += struct.pack(">Q", n)
        with self.lock:
            if self.closed:
                return False
            try:
                self.sock.sendall(bytes(head) + payload)
                self.sent_bytes += n + len(head)
                return True
            except OSError:
                self.closed = True
                return False

    def send_text(self, text):
        return self._send(OP_TEXT, text.encode("utf-8"))

    def send_json(self, obj):
        return self.send_text(json.dumps(obj, separators=(",", ":")))

    def send_binary(self, data):
        return self._send(OP_BIN, bytes(data))

    def close(self, code=1000, reason=""):
        if self.closed:
            return
        try:
            self._send(OP_CLOSE, struct.pack(">H", code) + reason.encode("utf-8")[:120])
        finally:
            self.closed = True
            try:
                self.sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    # -- receiving -----------------------------------------------------------
    def _read_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.rfile.read(n - len(buf))
            if not chunk:
                raise ConnectionError("socket closed")
            buf += chunk
        return buf

    def recv(self):
        """Return (opcode, payload) of the next complete data message, or (None, None) when closed."""
        frags = []
        first_op = None
        while True:
            try:
                b0, b1 = self._read_exact(2)
            except (ConnectionError, OSError, ValueError):
                self.closed = True
                return None, None
            fin = b0 & 0x80
            op = b0 & 0x0F
            masked = b1 & 0x80
            n = b1 & 0x7F
            if n == 126:
                n = struct.unpack(">H", self._read_exact(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._read_exact(8))[0]
            if n > MAX_MESSAGE:
                self.close(1009, "too big")
                return None, None
            mask = self._read_exact(4) if masked else None
            payload = self._read_exact(n) if n else b""
            if mask:
                payload = _unmask(payload, mask)
            self.recv_bytes += n
            if op == OP_PING:
                self._send(OP_PONG, payload)
                continue
            if op == OP_PONG:
                continue
            if op == OP_CLOSE:
                self.close()
                return None, None
            if op in (OP_TEXT, OP_BIN):
                first_op = op
                frags = [payload]
            elif op == OP_CONT:
                frags.append(payload)
            if fin:
                data = b"".join(frags)
                return first_op, data
