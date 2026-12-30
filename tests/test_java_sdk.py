import json
import shutil
import subprocess
from pathlib import Path
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from rejoinguard.intake.admission import submit
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.enroll import enroll_client
from rejoinguard.intake.epochs import open_epoch, replaceable
from scripts.make_vectors import FILE
from tests.world import GRANTS

pytestmark = pytest.mark.skipif(shutil.which("javac") is None, reason="a JDK (17 or newer) is not installed")

def run(*command):
    r = subprocess.run([str(c) for c in command], capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    return r.stdout

@pytest.fixture(scope="module")
def java(tmp_path_factory):
    classes = tmp_path_factory.mktemp("classes")
    run("javac", "-Xlint:all", "-Werror", "--release", "17", "-encoding", "UTF-8", "-d", classes, *Path("sdk/java/src").rglob("*.java"))
    return lambda *args: run("java", "-Dstdout.encoding=UTF-8", "-cp", classes, "rejoinguard.Check", *args)

def test_java_unit_tests(java, tmp_path): assert java("unit", FILE, tmp_path) == "ok"

def test_java_makes_the_same_signatures_as_python(java):
    seed = bytes(range(32))
    examples = json.loads(FILE.read_text(encoding="utf-8"))["operations"]
    wanted = [Ed25519PrivateKey.from_private_bytes(seed).sign(bytes.fromhex(x["signing_bytes_hex"])).hex() for x in examples]
    assert java("sign", FILE, seed.hex()).split() == wanted

def test_server_accepts_work_signed_by_java(world, java):
    """The same story as for TypeScript: the first request is lost, and the rest is signed again in a new epoch."""
    work = json.loads(java("produce"))
    first, second = work["first"], work["second"]
    me = find_principal(world.rg, enroll_client(world.rg, "t1", "textile-wms", "java", bytes.fromhex(first["publicKey"]), GRANTS))
    results = [submit(world.rg, me, b) for b in first["bodies"][1:]]
    assert [x["status"] for x in results] == ["BUFFERED_GAP", "BUFFERED_GAP"]
    open_epoch(world.rg, "t1", "java", "broken chain", "admin", ("k2", bytes.fromhex(second["publicKey"])))
    assert replaceable(world.rg, "t1", "java") == [x["operation_id"] for x in results]
    results = [submit(world.rg, me, b) for b in second["bodies"]]
    assert all(x["stored"] for x in results), results
    world.work()
    assert world.stock() == 100 - 10 + 50 - 120

def test_java_sends_over_http(world, java, tmp_path, monkeypatch):
    """The saved file is opened again by a second program, which sends the work to a real server."""
    import socket, threading, time
    import uvicorn
    from rejoinguard.api import main
    monkeypatch.setattr(main, "get_db", lambda: world.rg)
    key = java("http", "", "", tmp_path / "device.rg")
    token = enroll_client(world.rg, "t1", "textile-wms", "java", bytes.fromhex(key), GRANTS)
    listener = socket.create_server(("127.0.0.1", 0))
    server = uvicorn.Server(uvicorn.Config(main.app, log_level="warning"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}); thread.start()
    try:
        for _ in range(200):
            if server.started: break
            time.sleep(0.05)
        assert java("http", f"http://127.0.0.1:{listener.getsockname()[1]}", token, tmp_path / "device.rg") == "VALIDATED 0"
    finally:
        server.should_exit = True; thread.join(20)
    world.work()
    assert world.stock() == 90
