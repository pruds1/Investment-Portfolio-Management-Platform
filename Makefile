UV ?= uv
PYTHON := $(CURDIR)/.tools/python/cpython-3.12-macos-aarch64-none/bin/python3.12
export UV_CACHE_DIR := $(CURDIR)/.tools/uv-cache
export UV_PYTHON_INSTALL_DIR := $(CURDIR)/.tools/python

.PHONY: sync test run ui

sync:
	$(UV) sync --extra dev --python $(PYTHON)

test:
	$(UV) run --python $(PYTHON) pytest

run:
	$(UV) run --python $(PYTHON) uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

ui:
	PATH="$(CURDIR)/.tools/node-v26.14.0-darwin-arm64/bin:$$PATH" npm --prefix frontend ci
	PATH="$(CURDIR)/.tools/node-v26.14.0-darwin-arm64/bin:$$PATH" npm --prefix frontend run build
