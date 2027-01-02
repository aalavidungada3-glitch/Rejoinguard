"""The core must never import an application. This is what makes the middleware universal."""
import ast
from pathlib import Path
import pytest

CORE = [f for d in ("contracts", "engine", "intake", "risk") for f in Path("rejoinguard", d).glob("*.py")]

@pytest.mark.parametrize("file", CORE, ids=str)
def test_no_application_imports(file):
    names = []
    for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import): names += [a.name for a in node.names]
        if isinstance(node, ast.ImportFrom): names += [node.module or ""] + [
            f"{node.module}.{a.name}" for a in node.names]
    bad = ("rejoinguard.policies", "rejoinguard.adapters", "rejoinguard.bootstrap", "apps")
    assert not [n for n in names if n.startswith(bad)]

DECIDES = [f for d in ("engine", "policies", "adapters") for f in Path("rejoinguard", d).glob("*.py")]

@pytest.mark.parametrize("file", DECIDES, ids=str)
def test_engine_never_reads_scores(file):
    """A score may send a request to a reviewer, in intake/. What decides and commits does not know that scores exist."""
    source = file.read_text(encoding="utf-8")
    assert "risk_scores" not in source and "rejoinguard.risk" not in source and "RISK_" not in source
