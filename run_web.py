"""Inicia a Interface Web do Agente Copiloto SGQ Plasmoto e abre o navegador."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.web_server import run_web_app

if __name__ == "__main__":
    run_web_app(open_browser=True)
