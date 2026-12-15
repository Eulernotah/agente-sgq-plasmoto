"""BLOCO 2 — Memória Persistente em SQLite (compartilhada entre Web, Telegram e Terminal).

Conceito-chave de Engenharia de Agentes:
----------------------------------------
Sem memória persistente, toda vez que o programa reinicia o agente "esquece tudo".
Aqui usamos SQLite (já vem embutido no Python, arquivo único em data/agente_sgq.db) para:
1. Histórico de conversas (sessões compartilháveis ou separadas por canal).
2. Status ao vivo das máquinas injetoras (Modo Independente OU sincronizado com o Portal SGQ).
3. Apontamentos de produção, refugo e paradas por turno.
4. Análises da Qualidade geradas (Ishikawa, 5 Porquês, 5W2H, OEE, OS de Ferramentaria).
5. Notas / aprendizados de chão de fábrica (memória de longo prazo do agente).
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import sqlite3
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

from src.config import DB_PATH, ensure_directories


def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _today_prefix() -> str:
    return datetime.now().strftime("%Y-%m-%d")


class AgentMemory:
    """Camada de persistência SQLite do Agente Copiloto SGQ Plasmoto."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        ensure_directories()
        self.db_path = Path(db_path) if db_path else DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    channel TEXT NOT NULL DEFAULT 'web',
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    media_path TEXT DEFAULT '',
                    trace_json TEXT DEFAULT '[]',
                    model_used TEXT DEFAULT '',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_messages_session ON messages(session_id, id);

                CREATE TABLE IF NOT EXISTS machine_status (
                    machine_num INTEGER PRIMARY KEY,
                    machine_name TEXT DEFAULT '',
                    molde TEXT DEFAULT '',
                    codigo_peca TEXT DEFAULT '',
                    peca TEXT DEFAULT '',
                    status TEXT DEFAULT 'AGUARDANDO_SETUP',
                    ciclo_real REAL DEFAULT 0,
                    operador TEXT DEFAULT '',
                    observacao TEXT DEFAULT '',
                    source TEXT DEFAULT 'manual',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS production_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    machine_num INTEGER NOT NULL,
                    molde TEXT DEFAULT '',
                    peca TEXT DEFAULT '',
                    turno TEXT DEFAULT '',
                    pecas_boas INTEGER DEFAULT 0,
                    refugo_qty INTEGER DEFAULT 0,
                    defeito TEXT DEFAULT '',
                    parada_min REAL DEFAULT 0,
                    motivo_parada TEXT DEFAULT '',
                    observacao TEXT DEFAULT '',
                    source TEXT DEFAULT 'manual',
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_prod_machine_date ON production_logs(machine_num, created_at);

                CREATE TABLE IF NOT EXISTS quality_records (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    record_type TEXT NOT NULL,
                    title TEXT NOT NULL,
                    machine_num INTEGER DEFAULT 0,
                    molde TEXT DEFAULT '',
                    status TEXT DEFAULT 'Aberto',
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_qr_type ON quality_records(record_type, created_at);

                CREATE TABLE IF NOT EXISTS agent_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    category TEXT NOT NULL DEFAULT 'geral',
                    molde TEXT DEFAULT '',
                    machine_num INTEGER DEFAULT 0,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )

    # ------------------------------------------------------------------
    # 1. Histórico de conversas
    # ------------------------------------------------------------------
    def add_message(
        self,
        session_id: str,
        role: str,
        content: str,
        *,
        channel: str = "web",
        media_path: str = "",
        trace: list[dict[str, Any]] | None = None,
        model_used: str = "",
    ) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO messages
                    (session_id, channel, role, content, media_path, trace_json, model_used, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    channel,
                    role,
                    content,
                    media_path,
                    json.dumps(trace or [], ensure_ascii=False),
                    model_used,
                    _now_iso(),
                ),
            )
            return int(cur.lastrowid)

    def get_history(self, session_id: str, limit: int = 16) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT id, session_id, channel, role, content, media_path, trace_json, model_used, created_at
                FROM messages
                WHERE session_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_id, limit),
            ).fetchall()
        out = []
        for r in reversed(rows):
            d = dict(r)
            try:
                d["trace"] = json.loads(d.pop("trace_json") or "[]")
            except Exception:
                d["trace"] = []
            out.append(d)
        return out

    def list_sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT session_id, channel, COUNT(*) AS total_msgs, MAX(created_at) AS last_at
                FROM messages
                GROUP BY session_id
                ORDER BY last_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def clear_session(self, session_id: str) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM messages WHERE session_id = ?", (session_id,))
            return cur.rowcount

    # ------------------------------------------------------------------
    # 2. Status ao vivo das Máquinas (Independente ou sincronizado do Portal)
    # ------------------------------------------------------------------
    def upsert_machine_status(
        self,
        machine_num: int,
        *,
        machine_name: str = "",
        molde: str = "",
        codigo_peca: str = "",
        peca: str = "",
        status: str = "EM_PRODUCAO",
        ciclo_real: float = 0.0,
        operador: str = "",
        observacao: str = "",
        source: str = "manual",
    ) -> dict[str, Any]:
        ts = _now_iso()
        existing = self.get_machine_status(machine_num) or {}
        merged = {
            "machine_num": int(machine_num),
            "machine_name": machine_name or existing.get("machine_name", f"Máquina {int(machine_num):02d}"),
            "molde": molde if molde != "" else existing.get("molde", ""),
            "codigo_peca": codigo_peca if codigo_peca != "" else existing.get("codigo_peca", ""),
            "peca": peca if peca != "" else existing.get("peca", ""),
            "status": status or existing.get("status", "EM_PRODUCAO"),
            "ciclo_real": float(ciclo_real) if ciclo_real else float(existing.get("ciclo_real", 0.0) or 0.0),
            "operador": operador if operador != "" else existing.get("operador", ""),
            "observacao": observacao if observacao != "" else existing.get("observacao", ""),
            "source": source,
            "updated_at": ts,
        }
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO machine_status
                    (machine_num, machine_name, molde, codigo_peca, peca, status, ciclo_real, operador, observacao, source, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(machine_num) DO UPDATE SET
                    machine_name=excluded.machine_name,
                    molde=excluded.molde,
                    codigo_peca=excluded.codigo_peca,
                    peca=excluded.peca,
                    status=excluded.status,
                    ciclo_real=excluded.ciclo_real,
                    operador=excluded.operador,
                    observacao=excluded.observacao,
                    source=excluded.source,
                    updated_at=excluded.updated_at
                """,
                (
                    merged["machine_num"],
                    merged["machine_name"],
                    merged["molde"],
                    merged["codigo_peca"],
                    merged["peca"],
                    merged["status"],
                    merged["ciclo_real"],
                    merged["operador"],
                    merged["observacao"],
                    merged["source"],
                    merged["updated_at"],
                ),
            )
        return merged

    def get_machine_status(self, machine_num: int) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM machine_status WHERE machine_num = ?", (int(machine_num),)
            ).fetchone()
        return dict(row) if row else None

    def list_machine_statuses(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM machine_status ORDER BY machine_num ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # 3. Apontamentos de Produção, Refugo e Paradas
    # ------------------------------------------------------------------
    def add_production_log(
        self,
        machine_num: int,
        *,
        molde: str = "",
        peca: str = "",
        turno: str = "",
        pecas_boas: int = 0,
        refugo_qty: int = 0,
        defeito: str = "",
        parada_min: float = 0.0,
        motivo_parada: str = "",
        observacao: str = "",
        source: str = "manual",
    ) -> dict[str, Any]:
        ts = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO production_logs
                    (machine_num, molde, peca, turno, pecas_boas, refugo_qty, defeito, parada_min, motivo_parada, observacao, source, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(machine_num),
                    molde,
                    peca,
                    turno,
                    int(pecas_boas),
                    int(refugo_qty),
                    defeito,
                    float(parada_min),
                    motivo_parada,
                    observacao,
                    source,
                    ts,
                ),
            )
            log_id = int(cur.lastrowid)
        return {
            "id": log_id,
            "machine_num": int(machine_num),
            "molde": molde,
            "peca": peca,
            "turno": turno,
            "pecas_boas": int(pecas_boas),
            "refugo_qty": int(refugo_qty),
            "defeito": defeito,
            "parada_min": float(parada_min),
            "motivo_parada": motivo_parada,
            "observacao": observacao,
            "source": source,
            "created_at": ts,
        }

    def get_production_logs(
        self,
        *,
        machine_num: int | None = None,
        only_today: bool = False,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if machine_num is not None:
            clauses.append("machine_num = ?")
            params.append(int(machine_num))
        if only_today:
            clauses.append("created_at LIKE ?")
            params.append(f"{_today_prefix()}%")
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM production_logs {where} ORDER BY id DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # 4. Registros da Qualidade (Ishikawa, 5 Porquês, 5W2H, OEE, OS)
    # ------------------------------------------------------------------
    def save_quality_record(
        self,
        record_type: str,
        title: str,
        payload: dict[str, Any],
        *,
        machine_num: int = 0,
        molde: str = "",
        status: str = "Aberto",
    ) -> dict[str, Any]:
        ts = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO quality_records
                    (record_type, title, machine_num, molde, status, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record_type,
                    title,
                    int(machine_num or 0),
                    str(molde or ""),
                    status,
                    json.dumps(payload, ensure_ascii=False),
                    ts,
                ),
            )
            rec_id = int(cur.lastrowid)
        return {
            "id": rec_id,
            "record_type": record_type,
            "title": title,
            "machine_num": int(machine_num or 0),
            "molde": str(molde or ""),
            "status": status,
            "payload": payload,
            "created_at": ts,
        }

    def list_quality_records(
        self,
        *,
        record_type: str | None = None,
        molde: str | None = None,
        machine_num: int | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if record_type:
            clauses.append("record_type = ?")
            params.append(record_type)
        if molde:
            clauses.append("molde = ?")
            params.append(str(molde))
        if machine_num is not None:
            clauses.append("machine_num = ?")
            params.append(int(machine_num))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM quality_records {where} ORDER BY id DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["payload"] = json.loads(d.pop("payload_json") or "{}")
            except Exception:
                d["payload"] = {}
            out.append(d)
        return out

    # ------------------------------------------------------------------
    # 5. Notas / Memória de Longo Prazo de Chão de Fábrica
    # ------------------------------------------------------------------
    def add_note(
        self,
        content: str,
        *,
        category: str = "chao_de_fabrica",
        molde: str = "",
        machine_num: int = 0,
    ) -> dict[str, Any]:
        ts = _now_iso()
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO agent_notes (category, molde, machine_num, content, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (category, str(molde or ""), int(machine_num or 0), content.strip(), ts),
            )
            note_id = int(cur.lastrowid)
        return {
            "id": note_id,
            "category": category,
            "molde": str(molde or ""),
            "machine_num": int(machine_num or 0),
            "content": content.strip(),
            "created_at": ts,
        }

    def list_notes(
        self,
        *,
        molde: str | None = None,
        machine_num: int | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        clauses = []
        params: list[Any] = []
        if molde:
            clauses.append("molde = ?")
            params.append(str(molde))
        if machine_num is not None:
            clauses.append("machine_num = ?")
            params.append(int(machine_num))
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM agent_notes {where} ORDER BY id DESC LIMIT ?",
                tuple(params),
            ).fetchall()
        return [dict(r) for r in rows]

    def build_recent_context_summary(self) -> str:
        """Gera um pequeno resumo das notas recentes de fábrica para contextualizar o cérebro."""
        notes = self.list_notes(limit=6)
        if not notes:
            return ""
        lines = ["Notas salvas pelo usuário sobre a fábrica (memória de longo prazo):"]
        for n in notes:
            tag_parts = []
            if n["machine_num"]:
                tag_parts.append(f"Máquina {n['machine_num']}")
            if n["molde"]:
                tag_parts.append(f"Molde {n['molde']}")
            prefix = f"[{' • '.join(tag_parts)}] " if tag_parts else ""
            lines.append(f"- {prefix}{n['content']} ({n['created_at'][:10]})")
        return "\n".join(lines)
