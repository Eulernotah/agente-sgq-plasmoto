"""BLOCO 4 — Servidor Web Local do Agente Copiloto SGQ • Plasmoto.

Zero dependências externas (usa http.server.ThreadingHTTPServer embutido no Python).
Serve:
- Interface Web completa em `web/` (Chat + Foto + Áudio + Painel de Máquinas + Relatórios SGQ)
- API REST consumindo o MESMO `SGQAgentService` que o Bot do Telegram usará no Bloco 5
- Ponte opcional `/api/portal/sync` para importar dados do Portal SGQ quando estiver em uso
"""

from __future__ import annotations

import base64
import json
import logging
import mimetypes
import os
import threading
import urllib.parse
import webbrowser
from datetime import datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from src.agent_service import SGQAgentService
from src.brain import serialize_trace
from src.config import BASE_DIR, DATA_DIR, UPLOADS_DIR, load_config, save_env_value

logger = logging.getLogger("agente_sgq.web")
WEB_DIR = BASE_DIR / "web"


def _save_upload(raw_bytes: bytes, mime_type: str, prefix: str = "media") -> str:
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    ext = mimetypes.guess_extension(mime_type or "") or ".bin"
    if ext == ".jpe":
        ext = ".jpg"
    fname = f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}{ext}"
    out = UPLOADS_DIR / fname
    out.write_bytes(raw_bytes)
    return fname


def create_web_server(
    service: SGQAgentService,
    host: str | None = None,
    port: int | None = None,
) -> ThreadingHTTPServer:
    cfg = service.config
    bind_host = host or cfg.web_host
    bind_port = port or cfg.web_port

    class SGQRequestHandler(BaseHTTPRequestHandler):
        server_version = "AgenteSGQPlasmoto/1.0"

        def log_message(self, format: str, *args: Any) -> None:
            logger.info("%s - %s", self.address_string(), format % args)

        def _send_json(self, data: Any, status: int = 200) -> None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)

        def _send_file(self, path: Path, download_name: str = "") -> None:
            if not path.exists() or not path.is_file():
                self.send_error(HTTPStatus.NOT_FOUND, "Arquivo não encontrado")
                return
            mime, _ = mimetypes.guess_type(str(path))
            content = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", f"{mime or 'application/octet-stream'}; charset=utf-8" if (mime or "").startswith("text/") or mime == "application/javascript" else (mime or "application/octet-stream"))
            self.send_header("Content-Length", str(len(content)))
            if download_name:
                self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
            self.end_headers()
            self.wfile.write(content)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or "0")
            if length <= 0:
                return {}
            if length > 25 * 1024 * 1024:
                raise ValueError("Arquivo/requisição excede o limite de 25 MB.")
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8"))

        def do_OPTIONS(self) -> None:
            self.send_response(HTTPStatus.NO_CONTENT)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            self.end_headers()

        def _check_web_auth(self) -> bool:
            """Se WEB_ACCESS_PASSWORD estiver definido (ex.: deploy na nuvem), exige login Basic Auth."""
            required_pwd = (os.getenv("WEB_ACCESS_PASSWORD") or "").strip()
            if not required_pwd:
                return True
            auth = self.headers.get("Authorization") or ""
            if auth.startswith("Basic "):
                try:
                    decoded = base64.b64decode(auth[6:]).decode("utf-8", errors="ignore")
                    _, _, pwd = decoded.partition(":")
                    if pwd == required_pwd:
                        return True
                except Exception:
                    pass
            self.send_response(HTTPStatus.UNAUTHORIZED)
            self.send_header("WWW-Authenticate", 'Basic realm="Copiloto SGQ Plasmoto"')
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("Acesso restrito. Informe qualquer usuário e a senha definida em WEB_ACCESS_PASSWORD.".encode("utf-8"))
            return False

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            route = parsed.path
            qs = urllib.parse.parse_qs(parsed.query)

            # Healthcheck aberto (usado por Render / Railway / UptimeRobot para manter 24h acordado)
            if route == "/health":
                self._send_json({"ok": True, "service": "agente-sgq-plasmoto"})
                return

            if not self._check_web_auth():
                return

            # --- API ROUTES ---
            if route == "/api/status":
                self._send_json(service.status_summary())
                return

            if route == "/api/history":
                session_id = (qs.get("session_id") or ["web-principal"])[0]
                limit = int((qs.get("limit") or ["40"])[0])
                msgs = service.memory.get_history(session_id, limit=limit)
                self._send_json({"session_id": session_id, "messages": msgs})
                return

            if route == "/api/machines":
                sync_res = service.sync_portal_cloud(force=False)
                statuses = {s["machine_num"]: s for s in service.memory.list_machine_statuses()}
                all_nums = sorted(
                    set(statuses.keys())
                    | {int(m.get("num") or 0) for m in service.catalog.machines if m.get("num")}
                )
                machines = []
                for num in all_nums:
                    info = service.catalog.get_machine_info(num)
                    st = statuses.get(num)
                    prec = service.portal_cloud.get_portal_machine(num)
                    logs_hoje = service.memory.get_production_logs(
                        machine_num=num, only_today=True, limit=30
                    )
                    boas_local = sum(l["pecas_boas"] for l in logs_hoje)
                    refugo_local = sum(l["refugo_qty"] for l in logs_hoje)
                    paradas_local = round(sum(l["parada_min"] for l in logs_hoje), 1)
                    molde_num = (prec.get("molde") if prec else "") or (st["molde"] if st else "")
                    cod_peca = (prec.get("peca") if prec else "") or (st["codigo_peca"] if st else "")
                    ficha = None
                    if molde_num:
                        hits = service.catalog.search_moldes(molde_num, limit=1)
                        ficha = hits[0] if hits else None
                    elif cod_peca:
                        hits = service.catalog.search_moldes(cod_peca, limit=1)
                        ficha = hits[0] if hits else None

                    machines.append(
                        {
                            "machine_num": num,
                            "shortName": info.get("shortName", f"Injetora {num:02d}"),
                            "status": (prec.get("workflowStage") or prec.get("status")) if prec else (st["status"] if st else "AGUARDANDO_REGISTRO"),
                            "portal_status_label": prec.get("status", "") if prec else "",
                            "op": prec.get("op", "") if prec else "",
                            "molde": molde_num,
                            "codigo_peca": cod_peca,
                            "peca": (prec.get("descricao") if prec else "") or (st["peca"] if st else ""),
                            "meta": prec.get("meta", 0) if prec else 0,
                            "prod_portal": prec.get("prod", 0) if prec else 0,
                            "refugo_portal": prec.get("refugo", 0) if prec else 0,
                            "paradas_portal_min": prec.get("paradas_min_total", 0) if prec else 0,
                            "ciclo_real": st["ciclo_real"] if st else 0,
                            "ciclo_padrao": ficha["ciclo_padrao_seg"] if ficha else 0,
                            "materia_prima": (prec.get("mp") if prec else "") or (ficha["materia_prima"] if ficha else ""),
                            "operador": (prec.get("lastOperator") if prec else "") or (st["operador"] if st else ""),
                            "observacao": st["observacao"] if st else "",
                            "updated_at": (prec.get("lastUpdate") if prec else "") or (st["updated_at"] if st else ""),
                            "source": "portal_cloud" if prec else (st["source"] if st else ""),
                            "hoje": {
                                "apontamentos": len(logs_hoje),
                                "pecas_boas": boas_local,
                                "refugo_qty": refugo_local,
                                "parada_min": paradas_local,
                            },
                        }
                    )
                self._send_json({"machines": machines, "portal_sync": sync_res})
                return

            if route == "/api/records":
                rec_type = (qs.get("type") or [""])[0] or None
                recs = service.memory.list_quality_records(record_type=rec_type, limit=50)
                self._send_json({"records": recs})
                return

            if route == "/api/export/central-qualidade":
                path = service.export_central_backup()
                self._send_file(path, download_name="backup-central-qualidade-plasmoto.json")
                return

            if route.startswith("/uploads/"):
                fname = Path(route[len("/uploads/"):]).name
                self._send_file(UPLOADS_DIR / fname)
                return

            # --- STATIC WEB FILES ---
            if route == "/" or route == "":
                self._send_file(WEB_DIR / "index.html")
                return

            safe_rel = route.lstrip("/")
            target = (WEB_DIR / safe_rel).resolve()
            if str(target).startswith(str(WEB_DIR.resolve())) and target.is_file():
                self._send_file(target)
                return

            self.send_error(HTTPStatus.NOT_FOUND, "Rota não encontrada")

        def do_POST(self) -> None:
            if not self._check_web_auth():
                return
            parsed = urllib.parse.urlparse(self.path)
            route = parsed.path

            try:
                body = self._read_json_body()
            except Exception as exc:
                self._send_json({"ok": False, "erro": f"JSON inválido: {exc}"}, status=400)
                return

            # --- CHAT MULTIMODAL COM O AGENTE ---
            if route == "/api/chat":
                session_id = str(body.get("session_id") or "web-principal").strip()
                message = str(body.get("message") or "").strip()

                image_bytes = None
                image_mime = str(body.get("image_mime") or "image/jpeg")
                saved_media = ""
                if body.get("image_base64"):
                    try:
                        b64 = str(body["image_base64"]).split(",")[-1]
                        image_bytes = base64.b64decode(b64)
                        saved_media = _save_upload(image_bytes, image_mime, prefix="peca")
                    except Exception as exc:
                        self._send_json({"ok": False, "erro": f"Imagem inválida: {exc}"}, status=400)
                        return

                audio_bytes = None
                audio_mime = str(body.get("audio_mime") or "audio/webm")
                if body.get("audio_base64"):
                    try:
                        b64 = str(body["audio_base64"]).split(",")[-1]
                        audio_bytes = base64.b64decode(b64)
                        if not saved_media:
                            saved_media = _save_upload(audio_bytes, audio_mime, prefix="audio")
                    except Exception as exc:
                        self._send_json({"ok": False, "erro": f"Áudio inválido: {exc}"}, status=400)
                        return

                if not message and not image_bytes and not audio_bytes:
                    self._send_json({"ok": False, "erro": "Envie uma mensagem, foto ou áudio."}, status=400)
                    return

                try:
                    result = service.chat(
                        session_id=session_id,
                        message=message,
                        channel="web",
                        image_bytes=image_bytes,
                        image_mime=image_mime,
                        audio_bytes=audio_bytes,
                        audio_mime=audio_mime,
                        saved_media_path=saved_media,
                    )
                    self._send_json(
                        {
                            "ok": True,
                            "answer": result.answer,
                            "model_used": result.model_used,
                            "trace": serialize_trace(result.steps),
                            "artifacts": result.artifacts,
                            "media_url": f"/uploads/{saved_media}" if saved_media else "",
                        }
                    )
                except Exception as exc:
                    logger.exception("Erro no /api/chat")
                    self._send_json({"ok": False, "erro": str(exc)}, status=500)
                return

            # --- LIMPAR HISTÓRICO DA SESSÃO ---
            if route == "/api/history/clear":
                session_id = str(body.get("session_id") or "web-principal").strip()
                deleted = service.memory.clear_session(session_id)
                self._send_json({"ok": True, "removidas": deleted})
                return

            # --- ATUALIZAR STATUS / APONTAMENTO PELO PAINEL DE MÁQUINAS ---
            if route == "/api/machines/update":
                try:
                    machine_num = int(body.get("machine_num") or 0)
                    if machine_num <= 0:
                        raise ValueError("Número da máquina inválido.")
                    molde = str(body.get("molde") or "").strip()
                    status = str(body.get("status") or "EM_PRODUCAO").strip().upper()
                    ciclo_real = float(body.get("ciclo_real") or 0)
                    operador = str(body.get("operador") or "").strip()
                    observacao = str(body.get("observacao") or "").strip()

                    info = service.catalog.get_machine_info(machine_num)
                    ficha = service.catalog.search_moldes(molde, limit=1)[0] if molde else None

                    updated = service.memory.upsert_machine_status(
                        machine_num,
                        machine_name=info.get("shortName", f"Injetora {machine_num:02d}"),
                        molde=molde,
                        codigo_peca=ficha["codigo"] if ficha else "",
                        peca=ficha["descricao"] if ficha else "",
                        status=status,
                        ciclo_real=ciclo_real,
                        operador=operador,
                        observacao=observacao,
                        source="painel_web",
                    )

                    boas = int(body.get("pecas_boas") or 0)
                    refugo = int(body.get("refugo_qty") or 0)
                    parada = float(body.get("parada_min") or 0)
                    defeito = str(body.get("defeito") or "").strip()
                    log_saved = None
                    if boas > 0 or refugo > 0 or parada > 0:
                        log_saved = service.memory.add_production_log(
                            machine_num,
                            molde=molde or updated.get("molde", ""),
                            peca=updated.get("peca", ""),
                            pecas_boas=boas,
                            refugo_qty=refugo,
                            defeito=defeito,
                            parada_min=parada,
                            observacao=observacao,
                            source="painel_web",
                        )

                    self._send_json({"ok": True, "machine": updated, "apontamento": log_saved})
                except Exception as exc:
                    self._send_json({"ok": False, "erro": str(exc)}, status=400)
                return

            # --- PONTE OPCIONAL: SINCRONIZAR BACKUP DO PORTAL SGQ ---
            if route == "/api/portal/sync":
                try:
                    DATA_DIR.mkdir(parents=True, exist_ok=True)
                    sync_path = DATA_DIR / "portal_sync.json"
                    sync_path.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")

                    synced_machines = 0
                    for m in body.get("machines") or []:
                        num = int(m.get("num") or 0)
                        if num > 0:
                            service.memory.upsert_machine_status(
                                num,
                                machine_name=str(m.get("shortName") or f"Injetora {num:02d}"),
                                molde=str(m.get("molde") or ""),
                                peca=str(m.get("peca") or ""),
                                status=str(m.get("workflowStage") or "EM_PRODUCAO"),
                                source="portal_sync",
                            )
                            synced_machines += 1

                    reloaded = service.reload_sources()
                    self._send_json(
                        {
                            "ok": True,
                            "maquinas_sincronizadas": synced_machines,
                            "reloaded": reloaded,
                        }
                    )
                except Exception as exc:
                    self._send_json({"ok": False, "erro": str(exc)}, status=400)
                return

            # --- SINCRONIZAR AO VIVO DA NUVEM DO PORTAL SGQ ---
            if route == "/api/portal/cloud-sync":
                res = service.sync_portal_cloud(force=True)
                self._send_json(res)
                return

            # --- RECARREGAR CATÁLOGO / AULAS / CONHECIMENTO ---
            if route == "/api/reload":
                reloaded = service.reload_sources()
                self._send_json({"ok": True, "reloaded": reloaded})
                return

            # --- SALVAR CONFIGURAÇÕES (.env) ---
            if route == "/api/settings":
                changed = []
                if "gemini_api_key" in body and str(body["gemini_api_key"]).strip():
                    save_env_value("GEMINI_API_KEY", str(body["gemini_api_key"]))
                    changed.append("GEMINI_API_KEY")
                if "gemini_model" in body and str(body["gemini_model"]).strip():
                    save_env_value("GEMINI_MODEL", str(body["gemini_model"]))
                    changed.append("GEMINI_MODEL")
                if "telegram_bot_token" in body and str(body["telegram_bot_token"]).strip():
                    save_env_value("TELEGRAM_BOT_TOKEN", str(body["telegram_bot_token"]))
                    changed.append("TELEGRAM_BOT_TOKEN")
                if "telegram_allowed_users" in body:
                    save_env_value("TELEGRAM_ALLOWED_USERS", str(body["telegram_allowed_users"]))
                    changed.append("TELEGRAM_ALLOWED_USERS")

                new_cfg = load_config()
                service.config = new_cfg
                service.brain.config = new_cfg
                service.brain._client = None
                service.brain._active_model = None
                self._send_json({"ok": True, "atualizados": changed, "status": service.status_summary()})
                return

            self.send_error(HTTPStatus.NOT_FOUND, "Rota POST não encontrada")

    class CleanThreadingHTTPServer(ThreadingHTTPServer):
        allow_reuse_address = False

    return CleanThreadingHTTPServer((bind_host, bind_port), SGQRequestHandler)


def run_web_app(open_browser: bool = True) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    service = SGQAgentService()
    server = create_web_server(service)
    host, port = server.server_address
    url = f"http://{host}:{port}"
    print("=" * 68)
    print(f"  AGENTE COPILOTO SGQ PLASMOTO — WEB ATIVO EM {url}")
    print("=" * 68)
    print(f"  Moldes: {len(service.catalog.moldes)} | Máquinas: {len(service.catalog.machines)} | BOM: {len(service.catalog.bom)}")
    print(f"  Modelo Gemini: {service.config.gemini_model} (autodescoberta ativa)")
    print("  Pressione Ctrl+C para encerrar.")

    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nEncerrando servidor Web...")
    finally:
        server.server_close()


if __name__ == "__main__":
    run_web_app(open_browser=True)
