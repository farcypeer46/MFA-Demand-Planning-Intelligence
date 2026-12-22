"""Run manifests (ADR-013, eval plan v2 section 10): every reported number traces back to a complete manifest.

Every data, signals, inspection, backtest, eval, cycle and experiment step runs inside `RunContext`:

    with RunContext(cfg, "data") as run:
        run.record_raw_file(path)
        run.record_table_read(con, "sales_weekly")
        ...

The manifest is written atomically three times: status `running` when the run starts, then `completed` or `failed`
(with the error type and message). An interrupted run therefore stays `running`; it is never shown as completed.
Fields are built from an allowlist only: no environment variable or credential value is ever written.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import platform
import re
import secrets
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from types import TracebackType
from typing import Any

import duckdb

from mfa import artifacts
from mfa.config import CONFIG_DIR, Config
from mfa.table_hash import HASH_VERSION, table_hash

MANIFEST_VERSION = "manifest-v2"
CODE_ROOT = CONFIG_DIR.parent  # the repository whose code, plans and lockfile a run uses
RELEASE_ENV = "MFA_RELEASE"
IGNORED_UNTRACKED = (
    ".claude/",
    "docs/phase3_remediation/MFA_Blinded_AI_Review.xlsx",  # a person's review workbook: never opened, staged or used
)
KEY_PACKAGES = (
    "numpy",
    "pandas",
    "duckdb",
    "pandera",
    "pydantic",
    "lightgbm",
    "statsforecast",
    "anthropic",
    "openpyxl",
    "sqlglot",
)
REQUIRED_FIELDS = (
    "run_id",
    "git",
    "inputs",
    "config",
    "evaluation_plans",
    "environment",
    "seeds",
    "ai",
)


class DirtyTreeError(RuntimeError):
    """Release mode refuses to start a run on an uncommitted source tree."""


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    """Full SHA-256 of a file."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while block := fh.read(chunk):
            h.update(block)
    return h.hexdigest()


def file_hash(path: Path) -> str:
    """Short (16 hex) SHA-256, kept for displays and pre-manifest-v2 comparisons. Manifests use `sha256_file`."""
    return sha256_file(path)[:16]


def git_state(root: Path) -> dict[str, Any]:
    """Full revision, a separate dirty flag and the dirty paths (git status --porcelain)."""
    try:
        rev = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True
        ).stdout.strip()
        status = subprocess.run(
            ["git", "status", "--porcelain"], cwd=root, capture_output=True, text=True, check=True
        ).stdout
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {"revision": None, "dirty": None, "dirty_paths": [], "available": False}
    lines = [line for line in status.splitlines() if line.strip()]
    # Untracked files that no run reads (other sessions' worktrees, a person's review workbook) do not make the tree
    # dirty (ADR-037), but the manifest says that they were there.
    ignored = [
        line[3:] for line in lines if line.startswith("?? ") and line[3:].startswith(IGNORED_UNTRACKED)
    ]
    paths = [line[3:] for line in lines if line[3:] not in ignored]
    return {
        "revision": rev,
        "dirty": bool(paths),
        "dirty_paths": paths,
        "ignored_untracked": ignored,
        "available": True,
    }


def git_commit(root: Path) -> str:
    """Short revision with a '-dirty' suffix (legacy display form; manifests use `git_state`)."""
    g = git_state(root)
    if not g["available"]:
        return "uncommitted"
    return str(g["revision"])[:7] + ("-dirty" if g["dirty"] else "")


def release_mode(explicit: bool | None = None) -> bool:
    return bool(explicit) if explicit is not None else os.environ.get(RELEASE_ENV, "") in ("1", "true", "yes")


def environment() -> dict[str, Any]:
    """Python, OS, architecture, uv.lock hash and key package versions."""
    lock = CONFIG_DIR.parent / "uv.lock"
    pkgs: dict[str, str | None] = {}
    for p in KEY_PACKAGES:
        try:
            pkgs[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            pkgs[p] = None
    return {
        "python": sys.version.split()[0],
        "python_implementation": platform.python_implementation(),
        "os": platform.platform(),
        "architecture": platform.machine(),
        "uv_lock_sha256": sha256_file(lock) if lock.exists() else None,
        "packages": pkgs,
    }


def _plan_version(path: Path, default: str) -> str:
    if not path.exists():
        return default
    m = re.search(r"^Version (\d+\.\d+)", path.read_text(), flags=re.MULTILINE)
    return f"v{m.group(1)}" if m else default


def evaluation_plans(root: Path) -> dict[str, Any]:
    """Version label and full SHA-256 of both evaluation plans (v1 frozen, v2 active)."""
    docs = root / "docs"
    out: dict[str, Any] = {}
    for tag, name, default in (
        ("v1", artifacts.EVALUATION_PLAN, artifacts.EVALUATION_PLAN_V1_LABEL),
        ("v2", artifacts.EVALUATION_PLAN_V2, "v2.?"),
    ):
        p = docs / name
        out[tag] = {
            "file": f"docs/{name}",
            "version": _plan_version(p, default),
            "sha256": sha256_file(p) if p.exists() else None,
        }
    out["active"] = "v2"
    return out


def config_block(cfg: Config) -> dict[str, Any]:
    """Hash of the parsed configuration plus the SHA-256 of each YAML file."""
    payload = cfg.model_dump_json(exclude={"root"}).encode()
    files = {p.name: sha256_file(p) for p in sorted(CONFIG_DIR.glob("*.yaml"))}
    return {"parsed_sha256": hashlib.sha256(payload).hexdigest(), "files": files}


def _stamp() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")


def allocate_run_dir(runs: Path, kind: str, attempts: int = 20) -> tuple[str, Path]:
    """Create a new, empty run folder. `exist_ok=False`: an existing run is never reused or overwritten."""
    runs.mkdir(parents=True, exist_ok=True)
    for _ in range(attempts):
        run_id = f"{kind}-{_stamp()}-{secrets.token_hex(3)}"
        d = runs / run_id
        try:
            d.mkdir(exist_ok=False)
        except FileExistsError:
            continue
        return run_id, d
    raise RuntimeError(f"could not allocate a unique run folder for {kind}")


def atomic_write_text(path: Path, text: str) -> None:
    """Write via a temp file in the same folder, then rename (never a half-written file)."""
    tmp = path.with_name(f".{path.name}.{secrets.token_hex(4)}.tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def atomic_write_json(path: Path, obj: Any) -> None:
    atomic_write_text(path, json.dumps(obj, indent=2, default=_json_default))


def _json_default(o: object) -> object:
    import numpy as np

    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return o.as_posix()
    return str(o)


class RunContext:
    """One run: folder, manifest lifecycle and provenance (see module docstring)."""

    def __init__(self, cfg: Config, kind: str, release: bool | None = None) -> None:
        self.cfg = cfg
        self.kind = kind
        self.release = release_mode(release)
        self.run_id = ""
        self.dir = Path()
        self._started = ""
        self._raw: dict[str, dict[str, Any]] = {}
        self._tables_read: dict[str, str] = {}
        self._tables_written: dict[str, str] = {}
        self._files_written: dict[str, str] = {}
        self._seeds: dict[str, int] = {}
        self._ai_used: list[dict[str, Any]] = []
        self._extra: dict[str, Any] = {}
        self._git: dict[str, Any] = {}

    # lifecycle -------------------------------------------------------------------------------------------------
    def __enter__(self) -> RunContext:
        self._git = git_state(CODE_ROOT)  # the code that runs, also for sandbox data roots
        if self.release and (self._git["dirty"] or not self._git["available"]):
            raise DirtyTreeError(
                f"release mode: refusing to run on an uncommitted tree ({len(self._git['dirty_paths'])} changed "
                "paths). Commit first, or run without release mode (development run, dirty)."
            )
        self.run_id, self.dir = allocate_run_dir(self.cfg.path("runs"), self.kind)
        self.cfg.path("reports").mkdir(parents=True, exist_ok=True)
        self._started = dt.datetime.now(dt.UTC).isoformat()
        self._write("running")
        return self

    def __exit__(
        self, et: type[BaseException] | None, ev: BaseException | None, tb: TracebackType | None
    ) -> None:
        if et is None:
            self._write("completed")
        else:
            self._write("failed", error={"type": et.__name__, "message": str(ev)[:500]})

    # provenance ------------------------------------------------------------------------------------------------
    def _rel(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.cfg.root.resolve()).as_posix()
        except ValueError:
            return path.name

    def record_raw_file(self, path: Path) -> None:
        """A raw input file read by this run (full SHA-256, size)."""
        if path.exists():
            self._raw[self._rel(path)] = {"sha256": sha256_file(path), "bytes": path.stat().st_size}

    def record_table_read(self, con: duckdb.DuckDBPyConnection, name: str) -> None:
        self._tables_read[name] = table_hash(con, name)

    def record_table_written(self, con: duckdb.DuckDBPyConnection, name: str) -> None:
        self._tables_written[name] = table_hash(con, name)

    def record_table_hash(self, name: str, digest: str, written: bool) -> None:
        (self._tables_written if written else self._tables_read)[name] = digest

    def record_output_file(self, path: Path) -> None:
        if path.exists():
            self._files_written[self._rel(path)] = sha256_file(path)

    def record_seed(self, name: str, value: int) -> None:
        self._seeds[name] = int(value)

    def record_ai(
        self, agent: str, model: str, prompt_version: str | None, mode: str, calls: int = 0
    ) -> None:
        """An AI step that actually ran (live, replay or cache), with the model and prompt version it used."""
        self._ai_used.append(
            {
                "agent": agent,
                "model": model,
                "prompt_version": prompt_version,
                "mode": mode,
                "calls": int(calls),
            }
        )

    def add(self, key: str, value: Any) -> None:
        if key in REQUIRED_FIELDS or key in ("status", "kind", "started_utc", "finished_utc"):
            raise ValueError(f"'{key}' is a reserved manifest field")
        self._extra[key] = value

    # manifest --------------------------------------------------------------------------------------------------
    def manifest(self, status: str, error: dict[str, str] | None = None) -> dict[str, Any]:
        cfg = self.cfg
        m: dict[str, Any] = {
            "manifest_version": MANIFEST_VERSION,
            "run_id": self.run_id,
            "kind": self.kind,
            "status": status,
            "started_utc": self._started,
            "finished_utc": dt.datetime.now(dt.UTC).isoformat() if status != "running" else None,
            "release_mode": self.release,
            "evidence_class": (
                "release (clean tree)" if self._git.get("dirty") is False else "development run (dirty)"
            ),
            "git": self._git,
            "inputs": {"raw_files": self._raw, "processed_tables_read": self._tables_read},
            "outputs": {
                "processed_tables_written": self._tables_written,
                "files_written": self._files_written,
            },
            "table_hash": {"algorithm": HASH_VERSION, "mode": "exact"},
            "config": config_block(cfg),
            "evaluation_plans": evaluation_plans(CODE_ROOT),
            "environment": environment(),
            "seeds": {"settings.seed": cfg.settings.seed, **self._seeds},
            "ai": {
                "used": self._ai_used,
                "configured": {
                    "models": cfg.settings.llm.models.model_dump(),
                    "prompt_versions": cfg.settings.llm.prompt_versions.model_dump(),
                },
            },
        }
        if error:
            m["error"] = error
        m.update(self._extra)
        return m

    def _write(self, status: str, error: dict[str, str] | None = None) -> None:
        atomic_write_json(self.dir / "manifest.json", self.manifest(status, error))


def manifest_completeness(m: dict[str, Any]) -> dict[str, bool]:
    """The nine fields of eval plan v2 section 10, checked on a manifest dict (True = present and well formed)."""
    g = m.get("git", {})
    env = m.get("environment", {})
    plans = m.get("evaluation_plans", {})
    inputs = m.get("inputs", {})
    return {
        "1_run_id": bool(m.get("run_id")),
        "2_git_revision_and_dirty_separate": len(str(g.get("revision") or "")) == 40
        and isinstance(g.get("dirty"), bool),
        "3_raw_input_sha256": isinstance(inputs.get("raw_files"), dict)
        and all(len(v.get("sha256", "")) == 64 for v in inputs.get("raw_files", {}).values()),
        "4_processed_table_hashes": isinstance(inputs.get("processed_tables_read"), dict)
        and isinstance(m.get("outputs", {}).get("processed_tables_written"), dict),
        "5_config_hash": len(m.get("config", {}).get("parsed_sha256", "")) == 64,
        "6_eval_plan_version_and_hash": all(
            plans.get(t, {}).get("version") and len(plans.get(t, {}).get("sha256") or "") == 64
            for t in ("v1", "v2")
        ),
        "7_environment": all(env.get(k) for k in ("python", "os", "architecture", "uv_lock_sha256")),
        "8_seeds": isinstance(m.get("seeds"), dict) and "settings.seed" in m.get("seeds", {}),
        "9_ai_models_and_prompts": isinstance(m.get("ai", {}).get("used"), list),
    }
