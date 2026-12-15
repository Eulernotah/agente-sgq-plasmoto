"""BLOCO 5 — Bot no Telegram conectado ao MESMO Cérebro e Memória do Agente SGQ Plasmoto.

Usa apenas `requests` (long polling direto na Bot API oficial do Telegram — zero dependências extras!).
Suporta direto do celular no chão de fábrica:
- Mensagens de TEXTO (perguntas, apontamentos, diagnóstico, Ishikawa, 5W2H, OEE, OS)
- FOTOS de peças/moldes (com ou sem legenda)
- ÁUDIOS DE VOZ (recado de voz enviado direto pelo microfone do Telegram)
- Comandos rápidos: /start, /ajuda, /maquinas, /sincronizar, /limpar
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from src.agent_service import SGQAgentService
from src.config import UPLOADS_DIR

logger = logging.getLogger("agente_sgq.telegram")

TELEGRAM_API_BASE = "https://api.telegram.org"


def _split_telegram_text(text: str, max_len: int = 3900) -> list[str]:
    """Divide respostas longas em blocos seguros para o limite de 4096 chars do Telegram."""
    text = (text or "").strip()
    if len(text) <= max_len:
        return [text] if text else ["(sem conteúdo)"]
    chunks: list[str] = []
    remaining = text
    while len(remaining) > max_len:
        cut = remaining.rfind("\n", 0, max_len)
        if cut < max_len // 2:
            cut = remaining.rfind(" ", 0, max_len)
        if cut <= 0:
            cut = max_len
        chunks.append(remaining[:cut].strip())
        remaining = remaining[cut:].strip()
    if remaining:
        chunks.append(remaining)
    return chunks


class TelegramSGQBot:
    """Bot do Telegram conectado ao `SGQAgentService` (Web + Telegram = 1 cérebro único)."""

    def __init__(self, service: SGQAgentService) -> None:
        self.service = service
        self._stop_event = threading.Event()
        self._offset = 0

    @property
    def token(self) -> str:
        return (self.service.config.telegram_bot_token or "").strip()

    def _api_url(self, method: str) -> str:
        return f"{TELEGRAM_API_BASE}/bot{self.token}/{method}"

    def _send_action(self, chat_id: int, action: str = "typing") -> None:
        try:
            requests.post(
                self._api_url("sendChatAction"),
                json={"chat_id": chat_id, "action": action},
                timeout=6,
            )
        except Exception:
            pass

    def send_message(self, chat_id: int, text: str, reply_to: int | None = None) -> None:
        for idx, part in enumerate(_split_telegram_text(text)):
            payload: dict[str, Any] = {
                "chat_id": chat_id,
                "text": part,
            }
            if reply_to and idx == 0:
                payload["reply_to_message_id"] = reply_to
            try:
                resp = requests.post(self._api_url("sendMessage"), json=payload, timeout=15)
                if resp.status_code != 200:
                    logger.warning("Erro Telegram sendMessage (%s): %s", resp.status_code, resp.text[:200])
            except Exception as exc:
                logger.warning("Falha enviando mensagem Telegram: %s", exc)

    def _download_file(self, file_id: str, prefix: str = "tg") -> tuple[bytes, str, str]:
        """Baixa foto ou áudio do Telegram e salva cópia em data/uploads/."""
        r_info = requests.get(
            self._api_url("getFile"),
            params={"file_id": file_id},
            timeout=12,
        )
        r_info.raise_for_status()
        file_path = r_info.json()["result"]["file_path"]
        download_url = f"{TELEGRAM_API_BASE}/file/bot{self.token}/{file_path}"
        r_bin = requests.get(download_url, timeout=30)
        r_bin.raise_for_status()
        raw = r_bin.content

        ext = Path(file_path).suffix.lower() or ".bin"
        mime_map = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".webp": "image/webp",
            ".oga": "audio/ogg",
            ".ogg": "audio/ogg",
            ".mp3": "audio/mpeg",
            ".m4a": "audio/mp4",
            ".wav": "audio/wav",
        }
        mime = mime_map.get(ext, "application/octet-stream")
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        fname = f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}{ext}"
        (UPLOADS_DIR / fname).write_bytes(raw)
        return raw, mime, fname

    def _is_authorized(self, user_id: int) -> bool:
        allowed = self.service.config.telegram_allowed_users
        if not allowed:
            return True
        return int(user_id) in allowed

    def _format_machines_quick(self) -> str:
        sync_res = self.service.sync_portal_cloud(force=False)
        snap = self.service.portal_cloud.snapshot
        machines = snap.get("machines") or {}
        lines = ["🏭 *Panorama Rápido das Máquinas (Plasmoto)*"]
        if sync_res.get("synced_at"):
            lines.append(f"Sincronizado: {sync_res['synced_at']} ({sync_res.get('source', '')})\n")

        statuses = {s["machine_num"]: s for s in self.service.memory.list_machine_statuses()}
        all_nums = sorted(
            set(statuses.keys())
            | {int(k) for k in machines.keys()}
            | {int(m.get("num") or 0) for m in self.service.catalog.machines if m.get("num")}
        )

        for num in all_nums:
            p = machines.get(str(num))
            st = statuses.get(num)
            if p and (p.get("op") or p.get("peca") or p.get("prod") or p.get("refugo")):
                desc = p.get("descricao") or p.get("peca") or "-"
                lines.append(
                    f"• M{num:02d}: OP {p.get('op') or '-'} | {desc[:42]}\n"
                    f"  Prod {p.get('prod', 0)}/{p.get('meta', 0)} | Refugo {p.get('refugo', 0)} | {p.get('status') or p.get('workflowStage')}"
                )
            elif st and (st.get("molde") or st.get("peca")):
                lines.append(
                    f"• M{num:02d}: Molde {st.get('molde') or '-'} | {st.get('peca') or '-'} ({st.get('status')})"
                )
            else:
                lines.append(f"• M{num:02d}: Sem produção ativa")
        return "\n".join(lines)

    def _handle_message(self, msg: dict[str, Any]) -> None:
        chat = msg.get("chat") or {}
        chat_id = int(chat.get("id") or 0)
        user = msg.get("from") or {}
        user_id = int(user.get("id") or chat_id)
        msg_id = int(msg.get("message_id") or 0)
        first_name = user.get("first_name") or "Operador"

        if not chat_id:
            return

        if not self._is_authorized(user_id):
            self.send_message(
                chat_id,
                f"Acesso restrito. Seu ID do Telegram é {user_id}. Peça ao administrador para liberar em TELEGRAM_ALLOWED_USERS.",
                reply_to=msg_id,
            )
            return

        text = (msg.get("text") or msg.get("caption") or "").strip()
        session_id = f"telegram-{chat_id}"

        # Comandos rápidos
        cmd = text.split(" ")[0].lower() if text.startswith("/") else ""
        if cmd in ("/start", "/ajuda", "/help"):
            self.send_message(
                chat_id,
                f"Olá, {first_name}! Sou o Agente Copiloto SGQ da Plasmoto.\n\n"
                f"Seu ID do Telegram: {user_id}\n"
                f"Catálogo ativo: {len(self.service.catalog.moldes)} moldes | {len(self.service.catalog.machines)} máquinas | {len(self.service.catalog.bom)} BOM.\n\n"
                "Você pode enviar:\n"
                "• Pergunta de texto (ex.: 'O que está rodando na máquina 1?')\n"
                "• Foto de peça com defeito para diagnóstico\n"
                "• Áudio de voz pelo microfone do Telegram\n\n"
                "Comandos rápidos:\n"
                "/maquinas — Panorama rápido das injetoras\n"
                "/sincronizar — Puxa dados ao vivo do Portal SGQ agora\n"
                "/limpar — Limpa histórico desta conversa",
                reply_to=msg_id,
            )
            return

        if cmd == "/maquinas":
            self._send_action(chat_id, "typing")
            self.send_message(chat_id, self._format_machines_quick(), reply_to=msg_id)
            return

        if cmd == "/sincronizar":
            self._send_action(chat_id, "typing")
            res = self.service.sync_portal_cloud(force=True)
            if res.get("ok"):
                self.send_message(
                    chat_id,
                    f"Portal SGQ sincronizado com sucesso!\n"
                    f"Fonte: {res.get('source')}\n"
                    f"Máquinas atualizadas: {res.get('machines_count')}\n"
                    f"Horário: {res.get('synced_at')}",
                    reply_to=msg_id,
                )
            else:
                self.send_message(chat_id, f"Não foi possível sincronizar agora: {res.get('erro')}", reply_to=msg_id)
            return

        if cmd == "/limpar":
            self.service.memory.clear_session(session_id)
            self.send_message(chat_id, "Histórico desta conversa limpo. Pode mandar sua próxima pergunta!", reply_to=msg_id)
            return

        # Captura mídia (foto ou áudio de voz)
        image_bytes = None
        image_mime = "image/jpeg"
        audio_bytes = None
        audio_mime = "audio/ogg"
        saved_media = ""

        self._send_action(chat_id, "typing")

        try:
            if msg.get("photo"):
                best_photo = msg["photo"][-1]
                image_bytes, image_mime, saved_media = self._download_file(
                    best_photo["file_id"], prefix="tg_peca"
                )
            elif msg.get("voice"):
                audio_bytes, audio_mime, saved_media = self._download_file(
                    msg["voice"]["file_id"], prefix="tg_voz"
                )
            elif msg.get("audio"):
                audio_bytes, audio_mime, saved_media = self._download_file(
                    msg["audio"]["file_id"], prefix="tg_audio"
                )
        except Exception as exc:
            self.send_message(chat_id, f"Não consegui baixar o arquivo enviado: {exc}", reply_to=msg_id)
            return

        if not text and not image_bytes and not audio_bytes:
            return

        try:
            result = self.service.chat(
                session_id=session_id,
                message=text,
                channel="telegram",
                image_bytes=image_bytes,
                image_mime=image_mime,
                audio_bytes=audio_bytes,
                audio_mime=audio_mime,
                saved_media_path=saved_media,
            )
            answer = result.answer
            if result.steps:
                used = ", ".join(dict.fromkeys(s.tool_name for s in result.steps))
                answer += f"\n\n🔧 Ferramentas usadas: {used}"
            self.send_message(chat_id, answer, reply_to=msg_id)
        except Exception as exc:
            logger.exception("Erro processando mensagem do Telegram")
            self.send_message(chat_id, f"Ocorreu um erro ao consultar o agente: {exc}", reply_to=msg_id)

    def test_connection(self) -> dict[str, Any]:
        """Valida se o TELEGRAM_BOT_TOKEN está ativo no Telegram (getMe)."""
        if not self.token:
            return {"ok": False, "erro": "TELEGRAM_BOT_TOKEN não configurado no .env"}
        try:
            r = requests.get(self._api_url("getMe"), timeout=8)
            data = r.json()
            if data.get("ok"):
                bot = data["result"]
                return {"ok": True, "username": bot.get("username"), "name": bot.get("first_name")}
            return {"ok": False, "erro": data.get("description", "Token inválido")}
        except Exception as exc:
            return {"ok": False, "erro": str(exc)}

    def start_polling(self) -> None:
        if not self.token:
            logger.info("Telegram desativado: TELEGRAM_BOT_TOKEN não configurado.")
            return

        check = self.test_connection()
        if not check.get("ok"):
            logger.error("Falha ao conectar Bot do Telegram: %s", check.get("erro"))
            return

        logger.info("Bot do Telegram online como @%s!", check.get("username"))
        print(f"  [Telegram] Bot online como @{check.get('username')} (pronto para texto, foto e voz!)")
        try:
            requests.post(
                self._api_url("setMyCommands"),
                json={
                    "commands": [
                        {"command": "maquinas", "description": "Panorama rápido das 11 máquinas"},
                        {"command": "sincronizar", "description": "Puxar dados ao vivo do Portal SGQ"},
                        {"command": "ajuda", "description": "Ver tudo o que o agente sabe fazer"},
                        {"command": "limpar", "description": "Limpar histórico desta conversa"},
                    ]
                },
                timeout=8,
            )
        except Exception:
            pass

        while not self._stop_event.is_set():
            try:
                resp = requests.get(
                    self._api_url("getUpdates"),
                    params={"offset": self._offset, "timeout": 25, "allowed_updates": '["message"]'},
                    timeout=35,
                )
                if resp.status_code != 200:
                    time.sleep(3)
                    continue
                payload = resp.json()
                for upd in payload.get("result") or []:
                    self._offset = max(self._offset, int(upd.get("update_id", 0)) + 1)
                    if "message" in upd:
                        threading.Thread(
                            target=self._handle_message,
                            args=(upd["message"],),
                            daemon=True,
                        ).start()
            except requests.exceptions.Timeout:
                continue
            except Exception as exc:
                logger.warning("Erro no polling do Telegram: %s", exc)
                time.sleep(4)

    def start_in_background(self) -> threading.Thread | None:
        if not self.token:
            return None
        t = threading.Thread(target=self.start_polling, name="TelegramSGQBot", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self._stop_event.set()


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    svc = SGQAgentService()
    bot = TelegramSGQBot(svc)
    if not bot.token:
        print("Configure TELEGRAM_BOT_TOKEN no arquivo .env (ou na aba Configurações da Web) e tente novamente.")
    else:
        bot.start_polling()
