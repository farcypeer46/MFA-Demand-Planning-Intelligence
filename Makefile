# Monthly Forecast Assistant. Every target calls the `mfa` CLI (one deterministic pipeline step each).
UV ?= uv
MFA = $(UV) run python -m mfa.cli
SYNTH_ROOT ?= runs/_synthetic_demo
SYNTH_PKG_ROOT ?= runs/_synthetic_package

.PHONY: setup data dev-data phase2-dev inspect signals backtest cycle approvals release check-state recover planner export-ui benchmark-workbook eval eval-final test lint typecheck ci coverage-gates eval-regression audit-verify demo-synthetic demo-package clean-synthetic

setup:            ## environment + dependencies + git hooks
	$(UV) sync --all-extras
	$(UV) run pre-commit install || true

data:             ## download M5 (Kaggle rules must be accepted) and build data/processed/mfa.duckdb
	$(MFA) data

dev-data:         ## isolated development database (sales and prices up to week_idx 264 only; ADR-020)
	$(MFA) dev-data

phase2-dev:       ## Phase 2 development experiments E1-E15 + TB on the isolated dev database (release mode)
	$(MFA) --release phase2-dev

inspect:          ## check the clean modeling table is ready for modeling and profile it (writes reports/MFA_Data_Inspection_Report.md)
	$(MFA) inspect

signals:          ## promo emails -> verified promo_events (Signal Agent if credentials, else regex baseline)
	$(MFA) signals

backtest:         ## rolling-origin backtest (dev window), champion selection, inventory simulation
	$(MFA) backtest --window dev

cycle:            ## one demand review: make cycle [TRACK=A|B] [ASOF=<week_idx>] (Track B = SYNTHETIC scenario)
	$(MFA) cycle $(if $(TRACK),--track $(TRACK)) $(if $(ASOF),--as-of $(ASOF))

approvals:        ## record a filled-in planner workbook: make approvals WORKBOOK=<file>
	$(MFA) approvals "$(WORKBOOK)"

release:          ## publish the draft consensus: make release NAME="<name>" ROLE="Demand planner" [ACK=1 = publish with open work]
	$(MFA) release --by "$(NAME)" --role "$(ROLE)" $(if $(ACK),--acknowledge-open)

check-state:      ## read-only check of the current plan, its files and its audit chain
	$(MFA) check-state

recover:          ## rebuild the current files from the planning database
	$(MFA) recover

planner:          ## menu for planners (no commands to type)
	$(MFA) planner

export-ui:        ## read-only files for the separate UI (docs/MFA_UI_Data_Contract.md)
	$(MFA) export-ui

benchmark-workbook: ## separate FRN investigation benchmark workbook
	$(MFA) benchmark-workbook

eval:             ## development evaluation report (never reads frozen test sets)
	$(MFA) eval

eval-final:       ## frozen test sets: run ONCE at the end
	$(MFA) eval-final

audit-verify:
	$(MFA) audit-verify

test:
	$(UV) run pytest

lint:
	$(UV) run ruff check mfa tests
	$(UV) run ruff format --check mfa tests

typecheck:
	$(UV) run mypy mfa

demo-synthetic:   ## whole pipeline on SYNTHETIC data in an isolated folder (no download, no API)
	$(MFA) demo-synthetic $(SYNTH_ROOT)

demo-package:     ## SYNTHETIC demonstration package: synthetic ids, investigations, Track B approvals, UI exports
	$(MFA) demo-package $(SYNTH_PKG_ROOT)

clean-synthetic:
	rm -rf $(SYNTH_ROOT) $(SYNTH_PKG_ROOT)

coverage-gates:   ## floors: 75% overall, 90% governance controls and metrics (run after pytest --cov=mfa)
	$(UV) run coverage report --fail-under=75 --format=total
	$(UV) run coverage report --fail-under=90 --include="mfa/governance_controls/*,mfa/demand_forecasting/metrics.py"

eval-regression:  ## recorded development inbox only, no API call
	$(UV) run pytest -q tests/governance_controls/test_phase3_remediation.py -k regress

ci: lint typecheck       ## what CI runs
	$(UV) run pytest --cov=mfa --cov-report=
	$(MAKE) coverage-gates eval-regression
