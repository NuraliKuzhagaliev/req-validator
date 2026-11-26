#!/usr/bin/env bash
# Usage: ./run.sh <requirements-file> <report-file> [extra reqvalidator flags]
set -euo pipefail
cd "$(dirname "$0")"
if [ $# -lt 2 ]; then echo "usage: ./run.sh <requirements-file> <report-file> [flags]"; exit 2; fi
if [ ! -d .venv ]; then python3 -m venv .venv && .venv/bin/python -m pip install -q -r requirements.txt; fi
IN="$1"; OUT="$2"; shift 2
PYTHONPATH=src exec .venv/bin/python -m reqvalidator --input "$IN" --output "$OUT" "$@"
