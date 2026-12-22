"""Read-only SQL guard for the Root-Cause Agent: SELECT only, allowlisted views and columns, row cap, timeout."""

from __future__ import annotations

import hashlib
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import sqlglot
from sqlglot import exp

FORBIDDEN = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Command,
    exp.Copy,
    exp.Pragma,
    exp.Attach,
    exp.Detach,
    exp.Merge,
    exp.TruncateTable,
    exp.Use,
    exp.Set,
)

# System and file functions an analysis query never needs: environment variables, settings, catalog and
# file-system introspection, extension loading. Matched by name prefix on functions sqlglot does not model.
DENIED_FUNCTION_PREFIXES = (
    "read_",
    "glob",
    "query",
    "getenv",
    "current_setting",
    "pragma_",
    "duckdb_",
    "file_",
    "sniff_",
    "which_secret",
    "load_",
    "install_",
    "parquet_",
    "iceberg_",
    "delta_",
    "sqlite_",
    "postgres_",
    "mysql_",
    "http",
    "getvariable",
    "setvariable",
)
# The same kind of function where sqlglot parses it into a typed node.
DENIED_FUNCTION_NODES = (
    exp.CurrentUser,
    exp.CurrentVersion,
    exp.CurrentDatabase,
    exp.CurrentSchema,
    exp.CurrentCatalog,
    exp.SessionUser,
)


class SqlRejected(ValueError):
    """Raised when a query violates the SQL policy. The query never runs."""


@dataclass(frozen=True)
class QueryResult:
    """A logged, executed query."""

    query_id: str
    sql: str
    columns: list[str]
    rows: list[tuple[Any, ...]]


def validate_sql(sql: str, allowed: dict[str, set[str]]) -> str:
    """Parse and validate. Returns normalized SQL or raises SqlRejected.

    allowed: view name -> allowed column names. Rejects multiple statements, any non-SELECT statement or
    clause type, unknown tables/views, unknown columns, table functions (e.g. read_csv), system or file functions
    (e.g. getenv, current_setting, duckdb_settings), and SELECT *.
    """
    try:
        stmts = sqlglot.parse(sql, read="duckdb")
    except sqlglot.errors.ParseError as e:
        raise SqlRejected(f"unparseable SQL: {e}") from e
    stmts = [s for s in stmts if s is not None]
    if len(stmts) != 1:
        raise SqlRejected("exactly one statement allowed")
    tree = stmts[0]
    if not isinstance(tree, (exp.Select, exp.Union, exp.With, exp.Subquery)):
        raise SqlRejected(f"only SELECT allowed, got {type(tree).__name__}")
    for node in tree.walk():
        if isinstance(node, FORBIDDEN):
            raise SqlRejected(f"forbidden operation: {type(node).__name__}")
        if isinstance(node, exp.Anonymous) and node.name.lower().startswith(DENIED_FUNCTION_PREFIXES):
            raise SqlRejected(f"system or table function not allowed: {node.name}")
        if isinstance(node, DENIED_FUNCTION_NODES):
            raise SqlRejected(f"system function not allowed: {type(node).__name__}")
    cte_names = {c.alias_or_name for c in tree.find_all(exp.CTE)}
    tables = {t.name for t in tree.find_all(exp.Table)}
    for t in tree.find_all(exp.Table):
        if t.args.get("db") or t.args.get("catalog"):
            raise SqlRejected("schema-qualified names not allowed")
    unknown = tables - set(allowed) - cte_names
    if unknown:
        raise SqlRejected(f"view not allowed: {sorted(unknown)}")
    if any(isinstance(s, exp.Star) for s in tree.find_all(exp.Star)):
        raise SqlRejected("SELECT * not allowed; name the columns")
    allowed_cols = set().union(*[allowed[t] for t in tables if t in allowed]) if tables else set()
    aliases = {a.alias for a in tree.find_all(exp.Alias)}
    for col in tree.find_all(exp.Column):
        if col.name not in allowed_cols and col.name not in aliases:
            raise SqlRejected(f"column not allowed: {col.name}")
    return tree.sql(dialect="duckdb")


def view_columns(db_path: Path, views: list[str]) -> dict[str, set[str]]:
    """Allowlist built from the governed views' actual columns."""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        out: dict[str, set[str]] = {}
        for v in views:
            try:
                cols = con.execute(f"DESCRIBE {v}").fetchall()
            except duckdb.Error:
                continue
            out[v] = {c[0] for c in cols}
        return out
    finally:
        con.close()


class ReadOnlySql:
    """Executes validated SELECTs on a read-only connection with a row cap and timeout; logs every query."""

    def __init__(self, db_path: Path, allowed: dict[str, set[str]], max_rows: int, timeout_s: float) -> None:
        self.db_path = db_path
        self.allowed = allowed
        self.max_rows = max_rows
        self.timeout_s = timeout_s
        self.log: dict[str, QueryResult] = {}

    def run(self, sql: str) -> QueryResult:
        """Validate, execute read-only, cap rows, and register under a query_id."""
        norm = validate_sql(sql, self.allowed)
        con = duckdb.connect(str(self.db_path), read_only=True)
        timer = threading.Timer(self.timeout_s, con.interrupt)
        timer.start()
        try:
            cur = con.execute(norm)
            cols = [d[0] for d in cur.description] if cur.description else []
            rows = cur.fetchmany(self.max_rows)
        except duckdb.InterruptException as e:
            raise SqlRejected(f"query exceeded {self.timeout_s}s timeout") from e
        finally:
            timer.cancel()
            con.close()
        qid = "q_" + hashlib.sha256(f"{len(self.log)}|{norm}".encode()).hexdigest()[:10]
        res = QueryResult(query_id=qid, sql=norm, columns=cols, rows=[tuple(r) for r in rows])
        self.log[qid] = res
        return res
