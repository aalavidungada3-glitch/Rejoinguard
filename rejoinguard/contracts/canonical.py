"""One exact text for each JSON value (RFC 8785, limited to whole numbers).
The TypeScript SDK follows the same rules. Both are checked against tests/vectors/signing.json."""
import json

MAX_INT = 2**53 - 1         # larger numbers lose digits in JavaScript
MAX_DEPTH = 32
MAX_OPERATION = 20_000      # characters in one signed operation

def canonical(value, depth: int = 0) -> str:
    """Raises ValueError for anything that another language could read differently."""
    if depth > MAX_DEPTH:
        raise ValueError("nested too deeply")
    if value is None or isinstance(value, bool):
        return json.dumps(value)
    if isinstance(value, int):
        if abs(value) > MAX_INT:
            raise ValueError("integer too large")
        return str(value)
    if isinstance(value, str):
        value.encode("utf-8")           # refuses broken Unicode
        if "\0" in value:
            raise ValueError("the NUL character is not allowed")    # PostgreSQL cannot store it
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ",".join(canonical(v, depth + 1) for v in value) + "]"
    if isinstance(value, dict):
        if not all(isinstance(k, str) for k in value):
            raise ValueError("names must be text")
        keys = sorted(value, key=lambda k: k.encode("utf-16-be", "surrogatepass"))
        return "{" + ",".join(canonical(k) + ":" + canonical(value[k], depth + 1) for k in keys) + "}"
    raise ValueError("only whole numbers are allowed" if isinstance(value, float) else "unsupported value")

def canonical_bytes(value) -> bytes:
    return canonical(value).encode("utf-8")
