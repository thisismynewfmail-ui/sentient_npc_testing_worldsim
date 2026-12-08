import socket, base64, os, json, struct, threading, queue, time
class WSClient:
    def __init__(self, host, port, path='/ws'):
        self.sock = socket.create_connection((host, port), timeout=10)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ('GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: %s\r\nSec-WebSocket-Version: 13\r\n\r\n' % (path, host, port, key))
        self.sock.sendall(req.encode())
        resp = b''
        while b'\r\n\r\n' not in resp:
            resp += self.sock.recv(1)
        assert b'101' in resp.split(b'\r\n')[0], resp
        self.q = queue.Queue(); self.alive = True
        self.sock.settimeout(None)
        threading.Thread(target=self._reader, daemon=True).start()
    def _recvn(self, n):
        buf = b''
        while len(buf) < n:
            c = self.sock.recv(n - len(buf))
            if not c: raise ConnectionError
            buf += c
        return buf
    def _reader(self):
        try:
            while True:
                b0, b1 = self._recvn(2)
                n = b1 & 0x7f
                if n == 126: n = struct.unpack('>H', self._recvn(2))[0]
                elif n == 127: n = struct.unpack('>Q', self._recvn(8))[0]
                data = self._recvn(n)
                if b0 & 0x0f == 1: self.q.put(json.loads(data.decode()))
                elif b0 & 0x0f == 8: break
        except Exception:
            pass
        self.alive = False
    def send(self, obj):
        data = json.dumps(obj).encode()
        mask = os.urandom(4)
        n = len(data)
        head = bytearray([0x81])
        if n < 126: head.append(0x80 | n)
        elif n < 65536: head.append(0x80 | 126); head += struct.pack('>H', n)
        else: head.append(0x80 | 127); head += struct.pack('>Q', n)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(head) + mask + masked)
    def wait(self, pred, timeout=10.0):
        end = time.time() + timeout; seen = []
        while time.time() < end:
            try: m = self.q.get(timeout=0.2)
            except queue.Empty: continue
            seen.append(m.get('t'))
            if pred(m): return m
        raise TimeoutError('not received; saw %s' % sorted(set(x for x in seen if x))[:30])
    def drain(self):
        out = []
        while True:
            try: out.append(self.q.get_nowait())
            except queue.Empty: return out
