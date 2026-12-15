"""Configurações centrais e descoberta automática dos sistemas da Plasmoto."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import dotenv_values, load_dotenv, set_key

BASE_DIR = Path(__file__).resolve().parent.parent
SCRATCH_ROOT = BASE_DIR.parent
ENV_PATH = BASE_DIR / ".env"

DATA_DIR = BASE_DIR / "data"
UPLOADS_DIR = DATA_DIR / "uploads"
EXPORTS_DIR = DATA_DIR / "exports"
KNOWLEDGE_DIR = BASE_DIR / "conhecimento"
DB_PATH = DATA_DIR / "agente_sgq.db"

# Caminhos reais dos projetos já construídos no PC
PORTAL_SGQ_DIR = SCRATCH_ROOT / "portal-qualidade-plasmoto"
GESTAO_MOLDES_HTML = PORTAL_SGQ_DIR / "gestao-moldes-plasmoto.html"
CENTRAL_QUALIDADE_DIR = SCRATCH_ROOT / "central-qualidade-plasmoto"
AULA_IA_DIR = SCRATCH_ROOT / "aula-ia-plasmoto"
AULA_IA_AULAS_DIR = AULA_IA_DIR / "aulas"
JARVIS_ENV_PATH = SCRATCH_ROOT / "assistente-voz-pc" / ".env"

DEFAULT_MODEL = "gemini-3.8-flash"
FALLBACK_MODELS = [
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
    "gemini-4-neon",
    "gemini-4-carbon",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
]


@dataclass
class AppConfig:
    gemini_api_key: str
    gemini_model: str
    telegram_bot_token: str
    telegram_allowed_users: list[int]
    web_host: str
    web_port: int


def ensure_directories() -> None:
    """Garante que todas as pastas de dados e conhecimento existam."""
    for folder in (DATA_DIR, UPLOADS_DIR, EXPORTS_DIR, KNOWLEDGE_DIR):
        folder.mkdir(parents=True, exist_ok=True)


def _read_jarvis_fallback_key() -> str:
    """Se o usuário ainda não configurou .env aqui, tenta reutilizar a chave do Jarvis."""
    if not JARVIS_ENV_PATH.exists():
        return ""
    try:
        vals = dotenv_values(JARVIS_ENV_PATH)
        return (vals.get("GEMINI_API_KEY") or "").strip()
    except Exception:
        return ""


def load_config() -> AppConfig:
    """Carrega variáveis do .env com valores padrão seguros."""
    ensure_directories()
    if ENV_PATH.exists():
        load_dotenv(ENV_PATH, override=True)

    api_key = (os.getenv("GEMINI_API_KEY") or "").strip()
    if not api_key:
        api_key = _read_jarvis_fallback_key()

    model = (os.getenv("GEMINI_MODEL") or DEFAULT_MODEL).strip() or DEFAULT_MODEL
    tg_token = (os.getenv("TELEGRAM_BOT_TOKEN") or "").strip()

    raw_allowed = (os.getenv("TELEGRAM_ALLOWED_USERS") or "").strip()
    allowed_ids: list[int] = []
    for part in raw_allowed.split(","):
        part = part.strip()
        if part.isdigit():
            allowed_ids.append(int(part))

    port_env = (os.getenv("PORT") or "").strip()
    if port_env.isdigit():
        web_host = (os.getenv("WEB_HOST") or "0.0.0.0").strip()
        web_port = int(port_env)
    else:
        web_host = (os.getenv("WEB_HOST") or "127.0.0.1").strip()
        try:
            web_port = int(os.getenv("WEB_PORT") or "8780")
        except ValueError:
            web_port = 8780

    return AppConfig(
        gemini_api_key=api_key,
        gemini_model=model,
        telegram_bot_token=tg_token,
        telegram_allowed_users=allowed_ids,
        web_host=web_host,
        web_port=web_port,
    )


def save_env_value(key: str, value: str) -> None:
    """Salva uma chave no arquivo .env local do projeto."""
    ensure_directories()
    if not ENV_PATH.exists():
        ENV_PATH.write_text("", encoding="utf-8")
    set_key(str(ENV_PATH), key, value.strip())
    os.environ[key] = value.strip()
