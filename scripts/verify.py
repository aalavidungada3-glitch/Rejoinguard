"""Runs every check on this computer and writes VERIFICATION.md:  python -m scripts.verify
Add --demo while Docker is running, to test the complete system and the web page too. The web page
needs the packages in requirements-browser.txt."""
import importlib.metadata as meta
import importlib.util
import os
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

# Minutes until a check counts as stuck. On this project's test computer, the longest needs about 3.
# On a very slow computer, raise them.
TESTS, DEMO, BROWSERS, SHORT = 20, 15, 40, 2
# Names the test that hangs: after 5 minutes in one test, pytest prints where it is.
PYTEST = (sys.executable, "-m", "pytest", "-q", "-o", "faulthandler_timeout=300")

def run(*command, minutes=SHORT):
    """Returns (passed, output). Stops the command, and everything it started, after `minutes`."""
    # A file, not a pipe: a leftover child that keeps a pipe open would block us even after the limit.
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
                             env=os.environ | {"PYTHONIOENCODING": "utf-8"},
                             start_new_session=os.name == "posix")
        note = ""
        try:
            p.wait(timeout=60 * minutes)
        except subprocess.TimeoutExpired:
            stop(p)
            note = f"\nSTOPPED: no result after {minutes} minutes. It is stuck, or this computer is very slow."
        except BaseException:       # for example Ctrl+C
            stop(p)
            raise
        out.seek(0)
        output = out.read().decode("utf-8", "replace").replace("\r\n", "\n").strip()
    return p.returncode == 0 and not note, (output + note).strip()

def stop(p) -> None:
    """Ends a process and its children, on every system."""
    if os.name == "posix":
        try: os.killpg(p.pid, signal.SIGKILL)       # p leads its own group, see start_new_session
        except ProcessLookupError: pass
    else:
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, timeout=30)
        p.kill()
    p.wait(timeout=30)

def version(package):
    try: return meta.version(package)
    except meta.PackageNotFoundError: return "MISSING"

def main() -> int:
    sys.stdout.reconfigure(errors="replace")       # a Windows console cannot show every character
    names = [re.split(r"[\[<>=~ ]", line)[0] for line in Path("requirements.txt").read_text(encoding="utf-8").split("\n")
             if line and not line.startswith("#")]
    packages = {n: version(n) for n in names}
    missing = [n for n, v in packages.items() if v == "MISSING"]
    checks = {"Required packages": (not missing, f"missing: {', '.join(missing)}" if missing else "all installed")}
    browsers = importlib.util.find_spec("playwright") is not None
    checks["Python files compile"] = run(sys.executable, "-m", "compileall", "-q", "rejoinguard", "sdk", "scripts",
                                         "eval", "apps", "migrations", "tests")
    checks["Test suite (PostgreSQL)"] = run(*PYTEST, "--ignore=tests/browser", minutes=TESTS)
    if "--demo" in sys.argv:
        checks["Complete system (Docker)"] = run(sys.executable, "-m", "scripts.demo", "--check", minutes=DEMO)
        if browsers:
            checks["Web page in browsers (Playwright)"] = run(*PYTEST, "--tb=short", "tests/browser", minutes=BROWSERS)
    git = run("git", "rev-parse", "--short", "HEAD") if shutil.which("git") else (False, "")
    node = run("node", "--version") if shutil.which("node") else (False, "")
    lines = ["# Verification report", "", f"- Date: {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC",
             f"- Computer: {platform.platform()}, Python {platform.python_version()}, "
             f"Node.js {node[1] if node[0] else 'not installed'}",
             f"- Commit: {git[1] if git[0] else 'not in Git'}", "", "| Check | Result |", "|---|---|"]
    lines += [f"| {name} | {'PASS' if ok else 'FAIL'} |" for name, (ok, _) in checks.items()]
    if "--demo" not in sys.argv: lines.append("| Complete system (Docker) | NOT RUN |")
    if "--demo" not in sys.argv or not browsers: lines.append("| Web page in browsers (Playwright) | NOT RUN |")
    lines += ["", "| Package | Version |", "|---|---|"] + [f"| {n} | {v} |" for n, v in packages.items()]
    for name, (_, output) in checks.items():
        lines += ["", f"## {name}", "", "```text", "\n".join(output.split("\n")[-80:]), "```"]
    Path("VERIFICATION.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    for name, (ok, output) in checks.items():
        print("PASS" if ok else "FAIL", name, "" if ok else "\n" + "\n".join(output.split("\n")[-15:]))
    print("Saved VERIFICATION.md")
    return 0 if all(ok for ok, _ in checks.values()) else 1

if __name__ == "__main__":
    sys.exit(main())
