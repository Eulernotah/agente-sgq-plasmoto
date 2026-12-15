"""Orquestrador Único do Agente Copiloto SGQ • Plasmoto.

Conecta:
- Bloco 1: Cérebro (AgentBrain + Loop Agêntico)
- Bloco 2: Memória SQLite (AgentMemory) + Base Técnica / AulaIA (KnowledgeBase)
- Bloco 3: Catálogo Real Plasmoto (SGQCatalog) + 14 Ferramentas SGQ

Este mesmo serviço será consumido pelo Terminal, pela Interface Web (Bloco 4)
e pelo Bot do Telegram (Bloco 5) — garantindo 1 cérebro único e 1 memória única!
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any, Callable

from src.brain import AgentBrain, AgentResult, AgentStep, ToolRegistry, serialize_trace
from src.config import AppConfig, load_config
from src.knowledge import KnowledgeBase
from src.memory import AgentMemory
from src.portal_cloud import PortalCloudSync
from src.sgq_data import SGQCatalog, export_central_qualidade_backup
from src.tools import build_sgq_tools


class SGQAgentService:
    """Serviço completo e thread-safe do Agente Copiloto SGQ Plasmoto."""

    def __init__(self, config: AppConfig | None = None, auto_sync_portal: bool = True) -> None:
        self.config = config or load_config()
        self.memory = AgentMemory()
        self.knowledge = KnowledgeBase()
        self.catalog = SGQCatalog()
        self.portal_cloud = PortalCloudSync(cache_ttl_seconds=30)
        self._lock = threading.Lock()

        if auto_sync_portal:
            try:
                self.portal_cloud.sync(memory=self.memory, catalog=self.catalog, force=True)
            except Exception:
                pass

        self.registry = ToolRegistry()
        self.registry.register_many(
            build_sgq_tools(
                catalog=self.catalog,
                memory=self.memory,
                knowledge=self.knowledge,
                portal_cloud=self.portal_cloud,
            )
        )
        self.brain = AgentBrain(
            config=self.config,
            registry=self.registry,
            max_steps=8,
        )

    def sync_portal_cloud(self, force: bool = True) -> dict[str, Any]:
        return self.portal_cloud.sync(memory=self.memory, catalog=self.catalog, force=force)

    def reload_sources(self) -> dict[str, Any]:
        """Recarrega catálogo de moldes/máquinas/BOM, base técnica e aulas do AulaIA."""
        return {
            "catalogo": self.catalog.reload(),
            "conhecimento": self.knowledge.reload(),
        }

    def status_summary(self) -> dict[str, Any]:
        """Resumo de saúde do sistema para painel Web, Telegram e diagnóstico."""
        kb_stats = self.knowledge.stats()
        return {
            "gemini_configurado": bool(self.config.gemini_api_key),
            "modelo_configurado": self.config.gemini_model,
            "modelo_ativo": self.brain._active_model or self.config.gemini_model,
            "telegram_configurado": bool(self.config.telegram_bot_token),
            "ferramentas_registradas": self.registry.names(),
            "total_ferramentas": len(self.registry.names()),
            "total_moldes_catalogo": len(self.catalog.moldes),
            "total_maquinas_catalogo": len(self.catalog.machines),
            "total_itens_bom": len(self.catalog.bom),
            "secoes_conhecimento": kb_stats["total_secoes"],
            "aulas_aula_ia": len(kb_stats["aulas_aula_ia"]),
            "maquinas_com_status_vivo": len(self.memory.list_machine_statuses()),
            "registros_qualidade": len(self.memory.list_quality_records(limit=200)),
        }

    def chat(
        self,
        session_id: str,
        message: str = "",
        *,
        channel: str = "web",
        image_path: str | Path | None = None,
        image_bytes: bytes | None = None,
        image_mime: str = "image/jpeg",
        audio_path: str | Path | None = None,
        audio_bytes: bytes | None = None,
        audio_mime: str = "audio/ogg",
        saved_media_path: str = "",
        on_step: Callable[[AgentStep], None] | None = None,
    ) -> AgentResult:
        """Executa 1 turno completo com histórico persistente, contexto vivo e ferramentas reais."""
        # Carrega últimas mensagens da sessão
        past_msgs = self.memory.get_history(session_id, limit=14)
        history_for_brain = [
            {"role": m["role"], "content": m["content"]} for m in past_msgs
        ]

        # Contexto dinâmico leve (notas salvas + canal atual)
        notes_ctx = self.memory.build_recent_context_summary()
        channel_ctx = (
            f"Canal atual: {channel}. "
            + (
                "No Telegram, mantenha respostas bem organizadas e diretas para leitura no celular."
                if channel == "telegram"
                else "Na interface Web/Terminal, pode detalhar tabelas e listas técnicas quando útil."
            )
        )
        dynamic_context = "\n\n".join(p for p in (channel_ctx, notes_ctx) if p)

        # Grava mensagem do usuário antes ou depois (evitando race condition por sessão)
        user_display = (message or "").strip()
        if not user_display:
            if image_bytes or image_path:
                user_display = "[Foto enviada para análise]"
            elif audio_bytes or audio_path:
                user_display = "[Áudio enviado]"

        with self._lock:
            result = self.brain.run(
                message=message,
                history=history_for_brain,
                image_path=image_path,
                image_bytes=image_bytes,
                image_mime=image_mime,
                audio_path=audio_path,
                audio_bytes=audio_bytes,
                audio_mime=audio_mime,
                dynamic_context=dynamic_context,
                on_step=on_step,
            )

            self.memory.add_message(
                session_id=session_id,
                role="user",
                content=user_display,
                channel=channel,
                media_path=saved_media_path,
            )
            self.memory.add_message(
                session_id=session_id,
                role="model",
                content=result.answer,
                channel=channel,
                trace=serialize_trace(result.steps),
                model_used=result.model_used,
            )

        return result

    def export_central_backup(self) -> Path:
        return export_central_qualidade_backup(self.memory)
