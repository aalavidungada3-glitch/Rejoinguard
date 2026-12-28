"""Talks to an adapter that runs beside its application, as a separate service."""
import ipaddress
import json
import os
import socket
import time
from collections.abc import Callable
from urllib.parse import urlsplit
import httpx
from rejoinguard.contracts.ports import CommitResult, Snapshot

MAX_RESPONSE = int(os.environ.get("ADAPTER_MAX_RESPONSE", "100000"))    # bytes
DEADLINE = 10                                                           # seconds for one whole answer

class HttpAdapter:
    def __init__(self, url: str, secret: str, certified: Callable[[str], bool],
                 http_hosts=(), http=None, resolve=socket.getaddrinfo):
        """certified(build) says whether exactly this build has passed `scripts.certify`.
        http_hosts: names that may be reached without TLS, if they are on a private network."""
        parts = urlsplit(url)
        if parts.username or not parts.hostname:
            raise ValueError("the adapter address must be a plain URL")
        if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in http_hosts):
            raise ValueError("a remote adapter must use https")
        if len(secret) < 16:
            raise ValueError("the adapter secret must have at least 16 characters")
        self.plain_host = parts.hostname if parts.scheme == "http" else None
        self.resolve = resolve
        # trust_env=False: a proxy setting on this computer must not receive the secret
        self.http = http or httpx.Client(base_url=url, timeout=5, follow_redirects=False, trust_env=False)
        self.headers = {"Authorization": f"Bearer {secret}", "Accept-Encoding": "identity"}
        self.certified, self.build = certified, None

    def _check_network(self) -> None:
        """Without TLS, the secret may only go to a private address. Checked before every request."""
        if self.plain_host:
            for info in self.resolve(self.plain_host, None):
                ip = ipaddress.ip_address(info[4][0].split("%")[0])
                if ip.is_link_local or not (ip.is_private or ip.is_loopback):
                    raise ConnectionError(f"{self.plain_host} is not on a private network")

    def _post(self, path, body) -> dict:
        self._check_network()
        stop, data = time.monotonic() + DEADLINE, bytearray()
        with self.http.stream("POST", path, json=body, headers=self.headers) as r:
            if r.status_code == 409:        # another build is running now
                self.build = None
            if r.status_code != 200:
                raise ConnectionError(f"adapter answered {r.status_code}")
            if r.headers.get("content-type", "").split(";")[0].strip() != "application/json":
                raise ConnectionError("adapter did not answer with JSON")
            if r.headers.get("content-encoding", "identity") != "identity":
                raise ConnectionError("adapter sent a compressed answer")
            for chunk in r.iter_raw():
                data += chunk
                if len(data) > MAX_RESPONSE:
                    raise ConnectionError("adapter answer is too large")
                if time.monotonic() > stop:
                    raise TimeoutError("adapter answer took too long")
        answer = json.loads(data)
        if not isinstance(answer, dict):
            raise ConnectionError("adapter answer has the wrong form")
        return answer

    def describe(self) -> dict:
        return self._post("/describe", {})

    def _ask(self, path, body) -> dict:
        """The only way to reach data. What an adapter says about itself is not trusted, only a
        passed certification is. It is checked every time, so it can also be withdrawn."""
        if self.build is None:
            build = self.describe().get("build")
            if not isinstance(build, str) or not self.certified(build):
                raise ConnectionError("this adapter build is not certified, run scripts.certify")
            self.build = build
        elif not self.certified(self.build):
            self.build = None
            raise ConnectionError("the certificate of this adapter build was withdrawn")
        answer = self._post(path, body | {"build": self.build})
        if answer.pop("build", None) != self.build:
            self.build = None
            raise ConnectionError("the adapter was replaced, its certificate is checked again")
        return answer

    def read_snapshot(self, resource_type, resource_id) -> Snapshot:
        return Snapshot.model_validate(self._ask(
            "/snapshot", {"resource_type": resource_type, "resource_id": resource_id}))

    def check_and_apply(self, op, digest, snapshot_version) -> CommitResult:
        return self._commit("/apply", {"operation": op.model_dump(mode="json"), "digest": digest,
                                       "snapshot_version": snapshot_version})

    def cancel(self, op, digest) -> CommitResult:
        return self._commit("/cancel", {"operation": op.model_dump(mode="json"), "digest": digest})

    def _commit(self, path, body) -> CommitResult:
        try:
            return CommitResult.model_validate(self._ask(path, body))
        except Exception:       # no clear answer, so the effect is unknown and the engine asks again
            return CommitResult(outcome="RETRYABLE_ERROR")

def adapter_from_env(name: str, certified) -> HttpAdapter:
    """Reads <NAME>_URL, ADAPTER_SECRET and ADAPTER_HTTP_HOSTS (comma-separated names)."""
    hosts = {h.strip() for h in os.environ.get("ADAPTER_HTTP_HOSTS", "").split(",") if h.strip()}
    return HttpAdapter(os.environ[f"{name.upper()}_URL"], os.environ["ADAPTER_SECRET"].split(",")[0].strip(),
                       certified, hosts)
