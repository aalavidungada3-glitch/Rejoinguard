import json
from contextlib import contextmanager
import pytest
from rejoinguard.adapters import http_remote
from rejoinguard.adapters.http_remote import HttpAdapter

SECRET = "test-secret-123456"

class Reply:
    """An adapter that answers with whatever a test wants."""
    def __init__(self, chunks, status=200, **headers):
        self.chunks, self.status_code, self.calls = chunks, status, 0
        self.headers = {"content-type": "application/json"} | {k.replace("_", "-"): v for k, v in headers.items()}
    def iter_raw(self): return iter(self.chunks)
    @contextmanager
    def stream(self, *a, **k):
        self.calls += 1
        yield self

def ask(reply, **k): return HttpAdapter("https://app", SECRET, lambda b: True, http=reply, **k).describe()

def test_normal_answer():
    assert ask(Reply([b'{"build"', b': "1"}'])) == {"build": "1"}

def endless():
    while True: yield b"x" * 10_000

@pytest.mark.parametrize("reply,message", [
    (Reply(endless()), "too large"),
    (Reply([b"{}"], content_type="text/html"), "with JSON"),
    (Reply([b"{}"], content_encoding="gzip"), "compressed"),
    (Reply([b"[1]"]), "wrong form"),
    (Reply([b"{}"], status=302), "302")])
def test_bad_answers_are_refused(reply, message):
    with pytest.raises(ConnectionError, match=message): ask(reply)

def test_broken_json():
    with pytest.raises(json.JSONDecodeError): ask(Reply([b"{"]))

def test_a_slow_answer_is_stopped(monkeypatch):
    clock = iter(range(0, 1000, 4))
    monkeypatch.setattr(http_remote.time, "monotonic", lambda: next(clock))
    with pytest.raises(TimeoutError): ask(Reply(b" " for _ in range(100)))

@pytest.mark.parametrize("url,secret,hosts", [
    ("http://app", SECRET, ()), ("http://evil.example", SECRET, ("booking",)), ("ftp://booking", SECRET, ("booking",)),
    ("https://user:pw@app", SECRET, ()), ("https://app", "short", ())])
def test_unsafe_addresses_are_refused(url, secret, hosts):
    with pytest.raises(ValueError): HttpAdapter(url, secret, lambda b: True, hosts)

def reach(*addresses):
    """Plain HTTP to 'booking', whose name leads to these addresses."""
    reply = Reply([b"{}"])
    adapter = HttpAdapter("http://booking:9000", SECRET, lambda b: True, ("booking",), http=reply,
                          resolve=lambda host, port: [(0, 0, 0, "", (a, 0)) for a in addresses])
    try: adapter.describe()
    except ConnectionError: pass
    return reply.calls

@pytest.mark.parametrize("address,allowed", [
    ("172.18.0.5", 1), ("127.0.0.1", 1), ("fd00::1", 1), ("8.8.8.8", 0), ("169.254.169.254", 0), ("2001:4860:4860::8888", 0)])
def test_plain_http_stays_on_a_private_network(address, allowed):
    assert reach(address) == allowed

def test_one_public_address_is_enough_to_refuse():
    assert reach("172.18.0.5", "8.8.8.8") == 0
