.PHONY: sync test lint fmt typecheck check models install uninstall status logs restart

DAEMON_DIR := daemon

sync:
	cd $(DAEMON_DIR) && uv sync --extra dev

test:
	cd $(DAEMON_DIR) && uv run pytest -v

lint:
	cd $(DAEMON_DIR) && uv run ruff check src tests

fmt:
	cd $(DAEMON_DIR) && uv run ruff format src tests

fmt-check:
	cd $(DAEMON_DIR) && uv run ruff format --check src tests

typecheck:
	cd $(DAEMON_DIR) && uv run mypy src

check: lint fmt-check typecheck test
	jq empty plugin/omi/manifest.json
	jq empty daemon/src/omi/data/rioplatense_kb.json
	bash -n scripts/download-models.sh scripts/install.sh scripts/uninstall.sh

models:
	./scripts/download-models.sh

install:
	./scripts/install.sh

uninstall:
	./scripts/uninstall.sh

status:
	systemctl --user status ryoku-omi.service --no-pager
	omi-ctl status | jq '{ready: .snapshot.ready, state: .snapshot.state, mode: .snapshot.brain_mode, hands_free: .snapshot.hands_free}'

logs:
	journalctl --user -u ryoku-omi.service -f

restart:
	systemctl --user restart ryoku-omi.service
