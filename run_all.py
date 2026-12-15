"""Launcher Unificado — Roda Interface Web + Bot do Telegram no MESMO Cérebro e Memória."""

from __future__ import annotations

import logging
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent_service import SGQAgentService
from src.telegram_bot import TelegramSGQBot
from src.web_server import create_web_server


def main(open_browser: bool = True) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    service = SGQAgentService(auto_sync_portal=True)
    tg_bot = TelegramSGQBot(service)
    tg_thread = tg_bot.start_in_background()

    server = create_web_server(service)
    host, port = server.server_address
    url = f"http://{host}:{port}"

    print("=" * 72)
    print(f"  AGENTE COPILOTO SGQ PLASMOTO — ONLINE EM {url}")
    print("=" * 72)
    print(
        f"  Catálogo : {len(service.catalog.moldes)} moldes | "
        f"{len(service.catalog.machines)} máquinas | {len(service.catalog.bom)} itens BOM"
    )
    print(f"  Modelo   : {service.config.gemini_model} (autodescoberta ativa)")
    if tg_thread:
        print("  Telegram : ATIVO (compartilhando o mesmo cérebro e banco SQLite)")
    else:
        print("  Telegram : Aguardando TELEGRAM_BOT_TOKEN (cole na aba Config da Web ou no .env)")
    print("  Pressione Ctrl+C para encerrar.")
    print("-" * 72)

    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nEncerrando Web e Telegram...")
    finally:
        tg_bot.stop()
        server.server_close()


if __name__ == "__main__":
    no_browser = "--no-browser" in sys.argv
    main(open_browser=not no_browser)
