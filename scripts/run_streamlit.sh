#!/bin/bash
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$DIR"
source .venv/bin/activate
exec streamlit run streamlit_app.py --server.port 8501 --server.address 0.0.0.0 "$@"
