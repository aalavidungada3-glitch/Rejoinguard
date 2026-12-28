"""Connects an application from a YAML file, without writing an adapter."""
import time
import uuid
from typing import Annotated, Literal
import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from rejoinguard.adapters.base import FIND_RECEIPT, INSERT_RECEIPT, SqlAdapter
from rejoinguard.contracts.ports import PolicyResult
from rejoinguard.policies.counter import StockPolicy
from rejoinguard.policies.unique import UniquePolicy

# These names go into SQL text, so only plain lower-case names are allowed.
Name = Annotated[str, Field(pattern=r"^[a-z_][a-z0-9_]{0,62}$")]

CHECK_EVERY = 30        # seconds between checks that the tables still match the manifest

class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")

class Counter(Strict):
    policy: Literal["counter"]
    table: Name
    key: Name
    value: Name
    version: Name
    increase: Name
    decrease: Name
    review_above: int = Field(ge=0)

    @model_validator(mode="after")
    def no_double_use(self):
        if len({self.key, self.value, self.version}) < 3 or self.increase == self.decrease:
            raise ValueError("key, value and version need three columns, increase and decrease two words")
        return self

class Unique(Strict):
    policy: Literal["unique"]
    table: Name
    key: Name
    holder: Name

    @model_validator(mode="after")
    def no_double_use(self):
        if self.key == self.holder: raise ValueError("key and holder need two columns")
        return self

class Manifest(Strict):
    application_id: str = Field(pattern=r"^[a-z0-9-]{1,40}$")
    database_env: str = Field(pattern=r"^[A-Z][A-Z0-9_]*$")
    resources: dict[Name, Annotated[Counter | Unique, Field(discriminator="policy")]] = Field(min_length=1)

def load_manifest(path) -> Manifest:
    with open(path, encoding="utf-8") as f:
        return Manifest.model_validate(yaml.safe_load(f))

class ManifestPolicy:
    """Sends each operation to the rule chosen for its resource type."""

    def __init__(self, manifest: Manifest):
        self.rules = {name: StockPolicy(r.review_above, r.increase, r.decrease)
                      if r.policy == "counter" else UniquePolicy()
                      for name, r in manifest.resources.items()}

    def authorize(self, op, limits):
        rule = self.rules.get(op.resource_type)
        return rule.authorize(op, limits) if rule else "UNAUTHORIZED_ACTION"

    def evaluate(self, op, *rest) -> PolicyResult: return self.rules[op.resource_type].evaluate(op, *rest)
    def can_reorder(self, earlier, op, snap):
        return self.rules[op.resource_type].can_reorder(earlier, op, snap)
    def derive_dependencies(self, op, snap): return []
    def reviewable_reasons(self):
        return sorted({r for rule in self.rules.values() for r in rule.reviewable_reasons()})

class ManifestAdapter(SqlAdapter):
    def __init__(self, db, manifest: Manifest):
        super().__init__(db)
        self.manifest, self.checked_at = manifest, None

    def check(self) -> None:
        """Raises ValueError if the application cannot work with this manifest."""
        with self.db.connect() as c:
            check_database(c, self.manifest)

    def describe(self):
        return {"invariants": sorted({r.policy for r in self.manifest.resources.values()}),
                "atomic_receipt": True, "versioned": True}

    def read(self, c, resource_type, resource_id, lock):
        if self.checked_at is None or time.monotonic() - self.checked_at > CHECK_EVERY:
            self.checked_at = None
            check_database(c, self.manifest)
            self.checked_at = time.monotonic()
        r = self.manifest.resources[resource_type]
        if r.policy == "unique":
            if lock:    # there may be no row yet, so lock the name itself
                c.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                          {"k": f"{r.table}:{resource_id}"})
            row = c.execute(text(f'SELECT 1 AS found FROM "{r.table}" WHERE "{r.key}" = :k'),
                            {"k": resource_id}).mappings().first()
            return (1, {"taken": True}) if row else (0, {"taken": False})
        row = c.execute(text(f'SELECT "{r.value}" AS value, "{r.version}" AS version FROM "{r.table}"'
                             f' WHERE "{r.key}" = :k' + (" FOR UPDATE" if lock else "")),
                        {"k": resource_id}).mappings().first()
        return (row["version"], {"quantity": row["value"]}) if row else (0, {})

    def change(self, c, op, version, state):
        r = self.manifest.resources[op.resource_type]
        if r.policy == "unique":
            if state["taken"]:
                return None
            c.execute(text(f'INSERT INTO "{r.table}" ("{r.key}", "{r.holder}") VALUES (:k, :h)'),
                      {"k": op.resource_id, "h": op.payload["holder"]})
            return 1
        q = op.payload["quantity"]
        left = state.get("quantity", 0) + (q if op.action == r.increase else -q)
        if not state or left < 0:
            return None
        c.execute(text(f'UPDATE "{r.table}" SET "{r.value}" = :q, "{r.version}" = :v WHERE "{r.key}" = :k'),
                  {"q": left, "v": version + 1, "k": op.resource_id})
        return version + 1

def check_database(c, manifest: Manifest) -> None:
    """Compares the manifest with the real tables. Raises ValueError with everything that is wrong."""
    problems = []
    for name, r in manifest.resources.items():
        have = columns(c, r.table)
        counter = r.policy == "counter"
        names, numbers = ([r.key], [r.value, r.version]) if counter else ([r.key, r.holder], [])
        for x in names + numbers:
            where = f"{name}: column {r.table}.{x}"
            if x not in have:
                problems.append(f"{where} does not exist")
                continue
            if x in numbers and have[x]["type"] not in ("integer", "bigint"):
                problems.append(f"{where} must be integer or bigint")
            if x in names and have[x]["type"] not in ("text", "character varying"):
                problems.append(f"{where} must be text, so that each item has exactly one name")
            if x in numbers and not have[x]["required"]:
                problems.append(f"{where} must be NOT NULL")
            for right in ("SELECT", "UPDATE" if counter else "INSERT"):
                if not (counter and x == r.key and right == "UPDATE") and not have[x][right.lower()]:
                    problems.append(f"{where}: this database user has no {right} permission")
        if not counter:     # a new row gets only the key and the holder
            problems += [f"{name}: column {r.table}.{x} must be filled, but the manifest does not know it"
                         for x, h in have.items() if x not in names and h["required"] and not h["filled"]]
        if not unique_on(c, r.table, [r.key]):
            problems.append(f"{name}: {r.table}.{r.key} must be a primary key or unique")
    if not unique_on(c, "applied_operations", ["tenant_id", "client_id", "operation_id"]):
        problems.append("table applied_operations is missing or has no primary key"
                        " (tenant_id, client_id, operation_id)")
    else:
        problem = try_receipts(c)
        if problem:
            problems.append(f"table applied_operations cannot store receipts: {problem}."
                            " Copy the table from apps/pharmacy/schema.sql")
    if problems:
        raise ValueError("; ".join(problems))

def columns(c, table) -> dict:
    """{column: type, must it be filled, does the database fill it, and what this user may do}"""
    return {r["name"]: r for r in c.execute(text("""
        SELECT CAST(a.attname AS text) AS name, a.attnotnull AS required,
          format_type(CASE WHEN t.typtype = 'd' THEN t.typbasetype ELSE a.atttypid END, NULL) AS type,
          a.atthasdef OR a.attidentity <> '' AS filled,
          has_column_privilege(k.oid, a.attnum, 'SELECT') AS select,
          has_column_privilege(k.oid, a.attnum, 'INSERT') AS insert,
          has_column_privilege(k.oid, a.attnum, 'UPDATE') AS update
        FROM pg_attribute a JOIN pg_type t ON t.oid = a.atttypid
        JOIN pg_class k ON k.oid = a.attrelid AND k.relnamespace = CAST(current_schema() AS regnamespace)
        WHERE k.relname = :t AND a.attnum > 0 AND NOT a.attisdropped"""), {"t": table}).mappings().all()}

def unique_on(c, table, names) -> bool:
    """Is there a normal unique index on exactly these columns, checked at once for every row?"""
    rows = c.execute(text("""
        SELECT i.indexrelid AS id, CAST(a.attname AS text) AS name FROM pg_index i
        JOIN pg_class k ON k.oid = i.indrelid AND k.relnamespace = CAST(current_schema() AS regnamespace)
        CROSS JOIN LATERAL unnest(CAST(i.indkey AS smallint[])) WITH ORDINALITY AS u(attnum, place)
        JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = u.attnum
        WHERE k.relname = :t AND u.place <= i.indnkeyatts AND i.indisunique AND i.indisvalid
          AND i.indimmediate AND i.indpred IS NULL AND i.indexprs IS NULL"""), {"t": table}).mappings().all()
    found = {}
    for r in rows: found.setdefault(r["id"], set()).add(r["name"])
    return set(names) in found.values()

def try_receipts(c) -> str | None:
    """Stores trial receipts exactly as a commit and a cancellation do, reads them back, and undoes it all.
    This finds missing columns, wrong types, short columns, extra rules and missing permissions."""
    def store(outcome, version, tenant="t", client="c"):
        ids = {"t": tenant * 200, "c": client * 200, "o": f"{trial}-{outcome}".ljust(200, "x")}
        added = c.execute(text(INSERT_RECEIPT + " ON CONFLICT DO NOTHING"), ids | {
            "d": "d" * 64, "p": "p" * 64, "outcome": outcome, "v": version}).rowcount
        row = c.execute(text(FIND_RECEIPT), ids).mappings().first()
        return added, row and (row["operation_digest"], row["outcome"], row["committed_version"])
    trial = uuid.uuid4().hex
    c.execute(text("SAVEPOINT trial_receipts"))
    try:
        for outcome, version in (("COMMITTED", 2**31), ("CANCELLED", None)):
            if store(outcome, version) != (1, ("d" * 64, outcome, version)):
                return f"a {outcome} receipt does not come back as it was stored"
        if store("COMMITTED", 1)[0] != 0:
            return "the same operation can be stored twice"
        if store("COMMITTED", 1, client="z")[0] != 1 or store("COMMITTED", 1, tenant="z")[0] != 1:
            return "two devices cannot use the same operation_id"
        return None
    except DBAPIError as e:
        return str(e.orig or e).strip().split("\n")[0]
    finally:
        c.execute(text("ROLLBACK TO SAVEPOINT trial_receipts"))
        c.execute(text("RELEASE SAVEPOINT trial_receipts"))
