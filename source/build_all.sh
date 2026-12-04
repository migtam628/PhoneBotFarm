#!/usr/bin/env bash
# Rebuild all three PDFs into ../docs. Run from anywhere.
set -euo pipefail
cd "$(dirname "$0")"
python3 setup-guide/build.py  && python3 setup-guide/render.py
python3 ip-guide/build_ip.py  && python3 ip-guide/render_ip.py
python3 quick-start/build_one.py && python3 quick-start/render_one.py
echo "PDFs written to $(cd ../docs && pwd)"
