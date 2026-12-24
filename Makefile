.DEFAULT_GOAL := help
.PHONY: help install run test

PYTHON ?= python3
VENV_PYTHON := .venv/bin/python

help:
	@echo "make install - Create .venv and install dependencies"
	@echo "make run     - Launch the web app at http://localhost:8501"
	@echo "make test    - Run offline tests"

install:
	"$(PYTHON)" -m venv .venv
	"$(VENV_PYTHON)" -m pip install -r requirements.txt

run:
	"$(VENV_PYTHON)" -m streamlit run app.py

test:
	"$(VENV_PYTHON)" -m unittest discover -s tests -v
