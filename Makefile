.PHONY: test scan scan-paper backtest status monitor dashboard watch

PYTHON=.venv/bin/python

test:
	$(PYTHON) -m pytest tests/ -v --tb=short

scan:
	$(PYTHON) main.py --scan --dry-run

scan-paper:
	$(PYTHON) main.py --scan --paper

backtest:
	$(PYTHON) backtest/run.py --days 90

status:
	$(PYTHON) main.py --status

monitor:
	$(PYTHON) bot/monitor.py --dry-run

dashboard:
	$(PYTHON) dashboard.py --once

watch:
	$(PYTHON) dashboard.py
