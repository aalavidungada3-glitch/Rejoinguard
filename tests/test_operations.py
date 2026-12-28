"""The tools around the middleware: restarts and the verification script."""
import sys
import time
from pathlib import Path
import pytest
import yaml
from scripts import verify

def test_every_service_comes_back_after_a_crash():
    services = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))["services"]
    once = {"migrate", "certify"}       # these must run only once
    assert {name for name, s in services.items() if s.get("restart") == "unless-stopped"} == set(services) - once
    assert {"db", "api", "worker", "booking"} <= set(services)

def python(code, **k): return verify.run(sys.executable, "-c", code, **k)

def test_a_check_reports_its_output_and_result():
    ok, output = python("import sys; print('one'); print('two', file=sys.stderr)")
    assert ok and sorted(output.split()) == ["one", "two"]
    assert python("print('bad'); raise SystemExit(3)") == (False, "bad")
    assert python("input()")[0] is False        # nobody can answer, so it must not wait

def alive(file):
    """The child writes the time into this file again and again."""
    before = file.read_text(encoding="utf-8"); time.sleep(0.6)
    return file.read_text(encoding="utf-8") != before

def child(file) -> str:
    return f"import pathlib, time\nwhile True: pathlib.Path({str(file)!r}).write_text(str(time.time()), encoding='utf-8'); time.sleep(0.1)"

def test_a_stuck_check_is_stopped_with_everything_it_started(tmp_path):
    file = tmp_path / "beat"
    code = (f"import subprocess, sys, time; print('started', flush=True)\n"
            f"subprocess.Popen([sys.executable, '-c', {child(file)!r}]); time.sleep(3600)")
    start = time.monotonic()
    ok, output = python(code, minutes=2 / 60)
    assert not ok and time.monotonic() - start < 20
    assert output.startswith("started") and "STOPPED: no result" in output
    assert file.exists() and not alive(file)

def test_stopping_by_hand_also_stops_the_check(tmp_path, monkeypatch):
    file = tmp_path / "beat"
    real = verify.subprocess.Popen.wait
    def interrupted(self, timeout=None):
        if timeout == 60:
            while not file.exists(): time.sleep(0.05)
            raise KeyboardInterrupt
        return real(self, timeout)
    monkeypatch.setattr(verify.subprocess.Popen, "wait", interrupted)
    with pytest.raises(KeyboardInterrupt):
        python(child(file), minutes=1)
    assert not alive(file)

def test_every_check_has_a_limit(monkeypatch, tmp_path):
    limits = []
    monkeypatch.setattr(verify, "run", lambda *c, minutes=verify.SHORT: limits.append(minutes) or (True, "ok"))
    monkeypatch.setattr(verify.sys, "argv", ["verify", "--demo"])
    monkeypatch.chdir(tmp_path); Path("requirements.txt").write_text("pytest==1\n", encoding="utf-8")
    assert verify.main() == 0 and len(limits) >= 3 and all(0 < m <= 60 for m in limits)
