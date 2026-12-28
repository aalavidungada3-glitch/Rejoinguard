import json
import os
import sqlite3
import uuid
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from rejoinguard.contracts.canonical import MAX_OPERATION, canonical
from rejoinguard.contracts.envelope import Dep, Envelope
from rejoinguard.contracts.signing import genesis_hash, operation_digest, signing_bytes

SCRYPT_COST = 2**15     # about 32 MB and 0.1 seconds for each password guess
MAX_BATCH = 300_000     # characters in one sync request

def lock_key(key: Ed25519PrivateKey, password: str) -> bytes:
    """Encrypts the private key. Layout: version, cost, 16-byte salt, 12-byte nonce, encrypted key."""
    head = bytes([1, SCRYPT_COST.bit_length() - 1]) + os.urandom(16)
    nonce = os.urandom(12)
    return head + nonce + AESGCM(_secret(password, head)).encrypt(nonce, key.private_bytes_raw(), head)

def unlock_key(blob: bytes, password: str) -> Ed25519PrivateKey:
    head, nonce, locked = blob[:18], blob[18:30], blob[30:]
    try:
        return Ed25519PrivateKey.from_private_bytes(AESGCM(_secret(password, head)).decrypt(nonce, locked, head))
    except InvalidTag:
        raise PermissionError("wrong key password") from None

def _secret(password: str, head: bytes) -> bytes:
    return Scrypt(salt=head[2:], length=32, n=2 ** head[1], r=8, p=1).derive(password.encode())

class OfflineClient:
    """Signs operations and keeps them in a local SQLite file until they are synced.
    The private key is stored encrypted. Take the password from the user or from the system's
    keychain, never from a file beside the database."""

    def __init__(self, path, tenant_id, application_id, client_id, password: str | None = None):
        self.password = password or os.environ.get("REJOINGUARD_KEY_PASSWORD") or ""
        if len(self.password) < 8:
            raise ValueError("a key password of at least 8 characters is required")
        self.ids = dict(tenant_id=tenant_id, application_id=application_id, client_id=client_id)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA secure_delete = ON")     # overwrites deleted data, such as old keys
        with self.db:
            self.db.execute("CREATE TABLE IF NOT EXISTS state (one INTEGER PRIMARY KEY CHECK (one = 1),"
                            " key_id TEXT, private_key BLOB, epoch INT, sequence INT, last_hash TEXT)")
            self.db.execute("CREATE TABLE IF NOT EXISTS queue (epoch INT, sequence INT,"
                            " operation_id TEXT UNIQUE, body TEXT, status TEXT DEFAULT 'UNSENT',"
                            " PRIMARY KEY (epoch, sequence))")
            if not self.db.execute("SELECT 1 FROM state").fetchone():
                self.db.execute("INSERT OR IGNORE INTO state VALUES (1, 'k1', ?, 1, 0, ?)",
                                (lock_key(Ed25519PrivateKey.generate(), self.password), self._genesis(1)))
        self._load_key()

    def _genesis(self, epoch):
        return genesis_hash(self.ids["tenant_id"], self.ids["application_id"], self.ids["client_id"], epoch)

    def _load_key(self):
        self.key_id, blob = self.db.execute("SELECT key_id, private_key FROM state").fetchone()
        if len(blob) == 32:     # written unencrypted by an earlier version
            blob = lock_key(Ed25519PrivateKey.from_private_bytes(blob), self.password)
            with self.db:
                self.db.execute("UPDATE state SET private_key = ?", (blob,))
        self.key = unlock_key(blob, self.password)

    def public_key(self) -> bytes:
        return self.key.public_key().public_bytes_raw()

    def record(self, action, resource_type, resource_id, payload, depends_on=(), **extra) -> Envelope:
        """depends_on: (client_id, operation_id) pairs that must commit first."""
        with self.db:   # the new operation and the new chain position save together
            self.db.execute("BEGIN IMMEDIATE")
            return self._append(action=action, resource_type=resource_type, resource_id=resource_id,
                                payload=payload, declared_dependencies=[
                                    Dep(client_id=c, operation_id=o) for c, o in depends_on], **extra)

    def _append(self, **fields) -> Envelope:
        epoch, seq, last = self.db.execute("SELECT epoch, sequence, last_hash FROM state").fetchone()
        env = Envelope(protocol_version="1", payload_schema_version=1, **self.ids, key_id=self.key_id,
                       operation_id=str(uuid.uuid4()), epoch=epoch, sequence=seq + 1,
                       previous_operation_hash=last, signature="", **fields)
        env = env.model_copy(update={"signature": self.key.sign(signing_bytes(env)).hex()})
        body = canonical(env.model_dump())
        if len(body) > MAX_OPERATION:       # the server would refuse it, and the chain would be stuck
            raise ValueError("operation too large")
        self.db.execute("INSERT INTO queue (epoch, sequence, operation_id, body) VALUES (?,?,?,?)",
                        (epoch, seq + 1, env.operation_id, body))
        self.db.execute("UPDATE state SET sequence = ?, last_hash = ?", (seq + 1, operation_digest(env)))
        return env

    def unsent(self) -> list[str]:
        """Exact saved JSON, in order. Always resend this text, never rebuild it."""
        return [r[0] for r in self.db.execute(
            "SELECT body FROM queue WHERE status = 'UNSENT' ORDER BY epoch, sequence")]

    def mark(self, operation_id: str, status: str) -> None:
        with self.db:
            self.db.execute("UPDATE queue SET status = ? WHERE operation_id = ?", (status, operation_id))

    def sync(self, send) -> list[dict]:
        """send(list of saved JSON) returns one result per item, in the same order."""
        bodies, size = [], 0
        for body in self.unsent()[:100]:
            size += len(body)
            if size > MAX_BATCH: break
            bodies.append(body)
        results = send(bodies) if bodies else []
        for body, r in zip(bodies, results):
            if r["stored"]:
                self.mark(json.loads(body)["operation_id"], "SENT")
        return results

    def prepare_key(self) -> bytes:
        """Makes a replacement key. Give the result to the administrator who opens the new epoch."""
        self.next_key = Ed25519PrivateKey.generate()
        return self.next_key.public_key().public_bytes_raw()

    def start_epoch(self, epoch: int, replaceable=(), new_key_id: str | None = None) -> dict[str, str]:
        """Signs unfinished work again in the new chain. Returns {old operation ID: new ID}.
        replaceable: the stored operations that the server says never joined the old chain."""
        renamed = {}
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if new_key_id:
                self.db.execute("UPDATE state SET key_id = ?, private_key = ?",
                                (new_key_id, lock_key(self.next_key, self.password)))
                self.key_id, self.key = new_key_id, self.next_key
            old = self.db.execute("SELECT operation_id, body, status FROM queue WHERE epoch < ?"
                                  " AND status <> 'REPLACED' ORDER BY epoch, sequence", (epoch,)).fetchall()
            self.db.execute("UPDATE state SET epoch = ?, sequence = 0, last_hash = ?",
                            (epoch, self._genesis(epoch)))
            for op_id, body, status in old:
                if status != "UNSENT" and op_id not in replaceable:
                    continue
                e = Envelope.model_validate_json(body)
                new = self._append(
                    action=e.action, resource_type=e.resource_type, resource_id=e.resource_id,
                    payload=e.payload, client_precondition_version=e.client_precondition_version,
                    supersedes_operation_id=op_id if op_id in replaceable else None,
                    declared_dependencies=[
                        d if d.client_id != e.client_id else
                        Dep(client_id=d.client_id, operation_id=renamed.get(d.operation_id, d.operation_id))
                        for d in e.declared_dependencies])
                renamed[op_id] = new.operation_id
                self.db.execute("UPDATE queue SET status = 'REPLACED' WHERE operation_id = ?", (op_id,))
        return renamed
