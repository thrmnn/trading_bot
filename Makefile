.PHONY: test scan scan-paper backtest status monitor dashboard watch \
       optimize execute kill lint fmt full-report reconcile healthcheck

PYTHON=.venv/bin/python

test:
	$(PYTHON) -m pytest tests/ -v --tb=short

scan:
	$(PYTHON) main.py --scan --dry-run

scan-paper:
	$(PYTHON) main.py --scan --paper

backtest:
	$(PYTHON) backtest/run.py --days 90

full-report:
	$(PYTHON) backtest/full_report.py

optimize:
	$(PYTHON) backtest/optimizer.py

status:
	$(PYTHON) main.py --status

monitor:
	$(PYTHON) bot/monitor.py --dry-run

dashboard:
	$(PYTHON) dashboard.py --once

watch:
	$(PYTHON) dashboard.py

execute:
	$(PYTHON) main.py --scan --execute

kill:
	$(PYTHON) main.py --kill

reconcile:
	$(PYTHON) main.py --reconcile

healthcheck:
	$(PYTHON) bot/healthcheck.py

lint:
	$(PYTHON) -m ruff check .

fmt:
	$(PYTHON) -m ruff format .

strategy-report:
	$(PYTHON) main.py --strategy-report

correlation-report:
	$(PYTHON) main.py --correlation-report
