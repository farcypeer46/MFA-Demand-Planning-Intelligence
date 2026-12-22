# Contributing to the Monthly Forecast Assistant (MFA)

MFA is a personal portfolio project. Issues that report a defect or an unclear result are welcome. Pull requests
are reviewed at the author's discretion. Until a license is added, contributions cannot be accepted into a
redistributable release (see the License note in the README's About section).

## Development setup

```bash
uv sync --all-extras --frozen
uv run pre-commit install
make ci        # lint, strict types, tests, coverage floors, eval regression
```

UI changes: create `ui/.venv` as in the README's Getting Started section and run `ui/.venv/bin/python -m pytest` from `ui/`.

## Rules every change must follow

1. **No made-up results.** Numbers in documentation are copied from generated reports or committed evidence, with the
   source named.
2. **LLMs never compute numbers.** Calculations stay in Python or SQL; model output may only cite evidence ids or
   query ids.
3. **Frozen and answer-key data stay unreachable** from operational code. Never read `data/signals/test/` or any
   FreshRetailNet evaluation file in development code.
4. **Thresholds belong in `config/`**, with the business rule described in the handbook.
5. **Label everything that is not raw dataset content as SYNTHETIC** in file names, headers and displays.
6. **Never commit raw or processed data, run outputs or secrets** (`data/raw/`, `data/processed/`, `runs/`, `.env`).
7. **Tests pass before a change is described as done.** Add a test for every business rule or metric change.
8. **Significant design changes get a decision record** in handbook section 9 (context, decision, alternatives,
   consequences).

## Style

Python 3.11, type hints everywhere, mypy strict on `mfa/`, ruff for lint and formatting (line length 110), structlog
instead of `print`, small functions with docstrings that state the business meaning.
