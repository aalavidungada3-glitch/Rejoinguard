import json
import shutil
import subprocess
import pytest
from rejoinguard.intake.epochs import open_epoch, replaceable
from rejoinguard.intake.auth import find_principal
from rejoinguard.intake.admission import submit
from rejoinguard.intake.enroll import enroll_client
from scripts.make_vectors import FILE, build
from tests.world import GRANTS

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js 22 is not installed")

def node(*args):
    return subprocess.run(["node", *args], capture_output=True, text=True, encoding="utf-8", timeout=60)

def test_python_still_matches_the_shared_examples():
    assert build() == json.loads(FILE.read_text(encoding="utf-8"))

@needs_node
def test_typescript_unit_tests():
    r = node("--test", "sdk/typescript/test/sdk.test.mjs")
    assert r.returncode == 0, r.stdout + r.stderr

@needs_node
def test_server_accepts_work_signed_by_typescript(world):
    r = node("sdk/typescript/test/produce.mjs")
    assert r.returncode == 0, r.stderr
    first, second = (json.loads(r.stdout)[k] for k in ("first", "second"))
    token = enroll_client(world.rg, "t1", "textile-wms", "web", bytes.fromhex(first["publicKey"]), GRANTS)
    me = find_principal(world.rg, token)
    results = [submit(world.rg, me, b) for b in first["bodies"][1:]]        # the first one never arrives
    assert [x["status"] for x in results] == ["BUFFERED_GAP", "BUFFERED_GAP"]
    open_epoch(world.rg, "t1", "web", "broken chain", "admin", ("k2", bytes.fromhex(second["publicKey"])))
    assert replaceable(world.rg, "t1", "web") == [x["operation_id"] for x in results]
    results = [submit(world.rg, me, b) for b in second["bodies"]]
    assert all(x["stored"] for x in results), results
    world.work()
    assert world.stock() == 100 - 10 + 50 - 120
