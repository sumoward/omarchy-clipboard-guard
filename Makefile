QMLFORMAT ?= qmlformat

.PHONY: install uninstall check lint test

install:
	./install.sh

uninstall:
	./uninstall.sh

check: lint test

lint:
	@if command -v shellcheck >/dev/null; then \
		shellcheck install.sh uninstall.sh scripts/clipboard-guard-daemon tests/test_install.sh; \
	else \
		echo 'SKIP: shellcheck not found'; \
	fi
	python3 -m json.tool manifest.json >/dev/null
	@if command -v "$(QMLFORMAT)" >/dev/null; then \
		"$(QMLFORMAT)" ClipboardGuard.qml >/dev/null && echo 'PASS: QML parses'; \
	else \
		echo 'SKIP: Qt 6 qmlformat not found'; \
	fi

test:
	python3 -m unittest discover -s tests -v
	bash tests/test_install.sh
