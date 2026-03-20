.PHONY: test scan backtest status monitor dashboard

test:
	.venv/bin/python -m pytest tests/ -v --tb=short 2>&1

scan:
	.venv/bin/python main.py --scan --dry-run

scan-paper:
	.venv/bin/python main.py --scan --paper

backtest:
	.venv/bin/python backtest/run.py --days 90

status:
	.venv/bin/python main.py --status

monitor:
	.venv/bin/python bot/monitor.py --dry-run

dashboard:
	.venv/bin/python dashboard.py
