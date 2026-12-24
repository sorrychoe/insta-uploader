.DEFAULT_GOAL := help
.PHONY: help install run test clean

PYTHON ?= python3
VENV_PYTHON := .venv/bin/python

help:
	@echo "make install - Create .venv and install dependencies"
	@echo "make run     - Launch the web app at http://localhost:8501"
	@echo "make test    - Run offline tests"
	@echo "make clean   - Remove Python and test caches (keeps .venv and secrets)"

install:
	"$(PYTHON)" -m venv .venv
	"$(VENV_PYTHON)" -m pip install -r requirements.txt

run:
	"$(VENV_PYTHON)" -m streamlit run app.py

test:
	"$(VENV_PYTHON)" -m unittest discover -s tests -v

clean:
	find . \( -name .venv -o -name .git \) -prune -o -type d \( -name __pycache__ -o -name .pytest_cache -o -name .ruff_cache -o -name .mypy_cache \) -prune -exec rm -rf {} +
	find . \( -name .venv -o -name .git \) -prune -o -type f \( -name '*.pyc' -o -name '*.pyo' \) -exec rm -f {} +
