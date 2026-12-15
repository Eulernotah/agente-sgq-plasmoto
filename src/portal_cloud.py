"""Conector Ao Vivo com o Portal Qualidade Plasmoto (Google Apps Script WebApp + Sheets gviz).

Lê automaticamente `SHEET_ID` e `DEFAULT_WEBAPP_URL` do `portal-qualidade-plasmoto.html`
(ou do `.env`) e sincroniza:
- Estado ao vivo das 11 máquinas (OP, peça, descrição, meta, produção, refugo, MP, peso, status, etapa, operador, molde, paradas e histórico da OP)
- Eventos recentes de produção/parada
- RNCs registradas e Laudos emitidos

Se estiver sem internet ou se o Portal não estiver em uso, mantém normalmente o Modo Independente
usando o SQLite local sem quebrar nada.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import requests

from src.config import DATA_DIR, PORTAL_SGQ_DIR

logger = logging.getLogger("agente_sgq.portal_cloud")

PORTAL_HTML_PATH = PORTAL_SGQ_DIR / "portal-qualidade-plasmoto.html"
CLOUD_CACHE_PATH = DATA_DIR / "portal_cloud_cache.json"
DEFAULT_SHEET_ID = "10DThjOm7E27Wts6kgSdUhC9qyJdHrfy1c2OQGWU8SsA"


def _extract_portal_endpoints(html_path: Path = PORTAL_HTML_PATH) -> tuple[str, str]:
    """Descobre SHEET_ID e DEFAULT_WEBAPP_URL direto do HTML do Portal ou variáveis de ambiente."""
    sheet_id = (os.getenv("PORTAL_SHEET_ID") or "").strip()
    webapp_url = (os.getenv("PORTAL_WEBAPP_URL") or "").strip()

    if (not sheet_id or not webapp_url) and html_path.exists():
        text = html_path.read_text(encoding="utf-8", errors="ignore")
        if not sheet_id:
            m = re.search(r"const\s+SHEET_ID\s*=\s*['\"]([^'\"]+)['\"]", text)
            if m:
                sheet_id = m.group(1).strip()
        if not webapp_url:
            m = re.search(r"const\s+DEFAULT_WEBAPP_URL\s*=\s*['\"]([^'\"]+)['\"]", text)
            if m:
                webapp_url = m.group(1).strip()
    if not sheet_id:
        sheet_id = DEFAULT_SHEET_ID
    return sheet_id, webapp_url


def _parse_gviz_json(raw_text: str) -> list[dict[str, Any]]:
    if "google.visualization.Query.setResponse" not in raw_text or "{" not in raw_text:
        return []
    start = raw_text.index("{")
    end = raw_text.rindex("}") + 1
    data = json.loads(raw_text[start:end])
    return (data.get("table") or {}).get("rows") or []


def _cell(row: dict[str, Any], idx: int, formatted: bool = False) -> Any:
    cells = row.get("c") or []
    if idx >= len(cells) or not cells[idx]:
        return None
    if formatted and cells[idx].get("f") is not None:
        return cells[idx].get("f")
    return cells[idx].get("v")


def _machine_num_from_id(mid: str) -> int:
    m = re.search(r"(\d+)", str(mid or ""))
    return int(m.group(1)) if m else 0


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    if isinstance(val, (int, float)):
        return float(val)
    txt = str(val).strip().replace(",", ".")
    try:
        return float(txt)
    except ValueError:
        return default


def _safe_int(val: Any, default: int = 0) -> int:
    return int(round(_safe_float(val, float(default))))


def _clean_code(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    txt = str(val).strip()
    if re.fullmatch(r"\d+\.0", txt):
        return txt[:-2]
    return txt


class PortalCloudSync:
    """Sincroniza dados ao vivo do Portal Qualidade Plasmoto para o Agente SGQ."""

    def __init__(self, cache_ttl_seconds: int = 120) -> None:
        self.sheet_id, self.webapp_url = _extract_portal_endpoints()
        self.cache_ttl = cache_ttl_seconds
        self._last_sync_ts: float = 0.0
        self._webapp_disabled: bool = False
        self.last_source: str = "cache"
        self.last_error: str = ""
        self.snapshot: dict[str, Any] = self._load_cache()
        if self.snapshot.get("synced_at"):
            self._last_sync_ts = time.time()

    def _load_cache(self) -> dict[str, Any]:
        if CLOUD_CACHE_PATH.exists():
            try:
                return json.loads(CLOUD_CACHE_PATH.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {
            "synced_at": "",
            "source": "",
            "machines": {},
            "recent_events": [],
            "rncs": [],
            "laudos": [],
        }

    def _save_cache(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CLOUD_CACHE_PATH.write_text(
            json.dumps(self.snapshot, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def _fetch_via_webapp(self, timeout: int = 12) -> dict[str, Any] | None:
        if not self.webapp_url:
            return None
        sep = "&" if "?" in self.webapp_url else "?"
        url = f"{self.webapp_url}{sep}action=summary&_t={int(time.time() * 1000)}"
        resp = requests.get(url, timeout=timeout, allow_redirects=True)
        if resp.status_code != 200:
            return None
        data = resp.json()
        if not isinstance(data, dict) or not data.get("ok"):
            return None

        machines: dict[int, dict[str, Any]] = {}
        moinhos = data.get("moinhos") if isinstance(data.get("moinhos"), dict) else {}
        for rec in data.get("estadoMaquinas") or []:
            mid = str(rec.get("id") or "").strip().upper()
            num = _machine_num_from_id(mid)
            if num <= 0:
                continue
            paradas = rec.get("paradasTurno") if isinstance(rec.get("paradasTurno"), list) else []
            op_hist = rec.get("opHistory") if isinstance(rec.get("opHistory"), list) else []
            machines[num] = {
                "id": mid,
                "machine_num": num,
                "op": str(rec.get("op") or ""),
                "molde": str(rec.get("molde") or ""),
                "peca": str(rec.get("peca") or ""),
                "descricao": str(rec.get("descricao") or ""),
                "meta": int(float(rec.get("meta") or 0)),
                "prod": int(float(rec.get("prod") or 0)),
                "refugo": int(float(rec.get("refugo") or 0)),
                "mp": str(rec.get("mp") or ""),
                "pesoG": float(rec.get("pesoG") or 0),
                "beneficiamento": str(rec.get("beneficiamento") or ""),
                "status": str(rec.get("status") or ""),
                "workflowStage": str(rec.get("workflowStage") or ""),
                "lastOperator": str(rec.get("lastOperator") or ""),
                "moinho": str(rec.get("moinho") or moinhos.get(mid, "") or ""),
                "paradasTurno": paradas,
                "paradas_min_total": round(sum(float(p.get("minutos") or 0) for p in paradas if isinstance(p, dict)), 1),
                "opHistory": op_hist[:20],
                "lastUpdate": str(rec.get("lastUpdate") or ""),
                "prodEstimadaDia": int(float(rec.get("prodEstimadaDia") or 0)),
            }

        return {
            "synced_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "source": "WebApp SGQ (Apps Script)",
            "machines": {str(k): v for k, v in sorted(machines.items())},
            "recent_events": (data.get("recentEvents") or [])[:30],
            "rncs": (data.get("rncs") or [])[:40],
            "laudos": (data.get("laudos") or [])[:30],
        }

    def _fetch_via_gviz(self, timeout: int = 7) -> dict[str, Any] | None:
        if not self.sheet_id:
            return None
        ts = int(time.time() * 1000)
        machines: dict[int, dict[str, Any]] = {}
        refugo_por_maq_op: dict[str, int] = {}

        def _get_sheet(sheet_name: str) -> list[dict[str, Any]]:
            url = f"https://docs.google.com/spreadsheets/d/{self.sheet_id}/gviz/tq?tqx=out:json&sheet={sheet_name}&_t={ts}"
            try:
                r = requests.get(url, timeout=timeout)
                if r.status_code == 200:
                    return _parse_gviz_json(r.text)
            except Exception:
                pass
            return []

        # Busca todas as 4 abas em PARALELO (~1.5s no total em vez de sequencial)
        with ThreadPoolExecutor(max_workers=4) as pool:
            f_ap = pool.submit(_get_sheet, "apontamentorespostas")
            f_est = pool.submit(_get_sheet, "Estado_Maquinas")
            f_rnc = pool.submit(_get_sheet, "Registros_RNC")
            f_lau = pool.submit(_get_sheet, "Laudos_Emitidos")
            ap_rows = f_ap.result()
            est_rows = f_est.result()
            rnc_rows = f_rnc.result()
            lau_rows = f_lau.result()

        # 1) Aba apontamentorespostas (reconstrói produção, refugo, paradas e últimos apontamentos)
        recent_events = []
        if ap_rows:
            rows = ap_rows
            for row in rows:
                maq_str = str(_cell(row, 3) or "")
                m_match = re.search(r"M[áa]quina\s*(\d+)", maq_str, flags=re.IGNORECASE)
                if m_match:
                    num = int(m_match.group(1))
                    mid = f"M{num:02d}"
                    m_rec = machines.setdefault(
                        num,
                        {
                            "id": mid,
                            "machine_num": num,
                            "op": "",
                            "molde": "",
                            "peca": "",
                            "descricao": "",
                            "meta": 0,
                            "prod": 0,
                            "refugo": 0,
                            "mp": "",
                            "pesoG": 0.0,
                            "beneficiamento": "",
                            "status": "",
                            "workflowStage": "",
                            "lastOperator": "",
                            "moinho": "",
                            "paradasTurno": [],
                            "paradas_min_total": 0.0,
                            "opHistory": [],
                            "lastUpdate": "",
                            "prodEstimadaDia": 0,
                        },
                    )
                    obs_raw = str(_cell(row, 18) or "").strip()
                    status_raw = str(_cell(row, 19) or "").strip()
                    if (
                        "CICLO ZERADO" in obs_raw.upper()
                        or "LAUDO EMITIDO" in obs_raw.upper()
                        or status_raw in ("Aguardando Troca de Molde", "Aguardando Trocador de Molde")
                    ):
                        m_rec.update(
                            {
                                "op": "",
                                "peca": "",
                                "descricao": "",
                                "mp": "",
                                "meta": 0,
                                "pesoG": 0.0,
                                "molde": "",
                                "prod": 0,
                                "refugo": 0,
                                "lastOperator": "",
                                "status": "Aguardando Trocador de Molde",
                                "workflowStage": "AGUARDANDO_SETUP",
                                "paradasTurno": [],
                                "paradas_min_total": 0.0,
                            }
                        )
                    else:
                        molde_match = re.search(r"Molde:\s*([A-Z0-9\-_]+)", obs_raw, flags=re.IGNORECASE)
                        if molde_match:
                            m_rec["molde"] = molde_match.group(1).strip()
                        st_low = status_raw.lower()
                        if "aguardando regulador" in st_low or "aguardando regulagem" in st_low:
                            m_rec["workflowStage"] = "AGUARDANDO_REGULAGEM"
                        elif "aguardando libera" in st_low or "try-out conclu" in st_low:
                            m_rec["workflowStage"] = "AGUARDANDO_QUALIDADE"
                        elif "produção finalizada" in st_low or "producao finalizada" in st_low:
                            m_rec["workflowStage"] = "AGUARDANDO_LAUDO"
                        elif st_low == "conforme":
                            m_rec["workflowStage"] = "LIBERADA"
                        op_val = _clean_code(_cell(row, 5))
                        if op_val:
                            m_rec["op"] = op_val
                        peca_val = _clean_code(_cell(row, 6))
                        if peca_val:
                            m_rec["peca"] = peca_val
                        meta_val = _safe_int(_cell(row, 7), 0)
                        if meta_val > 0:
                            m_rec["meta"] = meta_val
                        prod_cell = _cell(row, 8)
                        if prod_cell is not None and str(prod_cell).strip() != "":
                            m_rec["prod"] = _safe_int(prod_cell, m_rec["prod"])
                        mp_val = str(_cell(row, 9) or "").strip()
                        if mp_val:
                            m_rec["mp"] = mp_val
                        ref_row = _safe_int(_cell(row, 14), 0)
                        op_key = f"{mid}|{m_rec['op']}"
                        refugo_por_maq_op[op_key] = refugo_por_maq_op.get(op_key, 0) + ref_row
                        m_rec["refugo"] = refugo_por_maq_op[op_key]
                        insp_txt = str(_cell(row, 4) or "").strip()
                        if insp_txt:
                            m_rec["lastOperator"] = insp_txt
                        tempo_par = _safe_float(_cell(row, 17), 0.0)
                        mot_par = str(_cell(row, 16) or "").strip()
                        if tempo_par > 0:
                            m_rec["paradas_min_total"] = round(m_rec["paradas_min_total"] + tempo_par, 1)
                            m_rec["paradasTurno"].append(
                                {
                                    "hora": str(_cell(row, 2, formatted=True) or "")[:5],
                                    "minutos": tempo_par,
                                    "motivo": mot_par or "Parada",
                                    "responsavel": insp_txt,
                                    "obs": obs_raw,
                                }
                            )
                        if status_raw:
                            m_rec["status"] = status_raw
                        peso_val = _safe_float(_cell(row, 20), 0.0)
                        if peso_val > 0:
                            m_rec["pesoG"] = peso_val
                        data_raw = str(_cell(row, 1, formatted=True) or "").strip()
                        hora_raw = str(_cell(row, 2, formatted=True) or "").strip()[:5]
                        m_rec["lastUpdate"] = f"{data_raw[:10]} {hora_raw}".strip()

            for row in rows[-30:]:
                maq = str(_cell(row, 3) or "")
                if not maq:
                    continue
                recent_events.append(
                    {
                        "data": str(_cell(row, 1, formatted=True) or ""),
                        "hora": str(_cell(row, 2, formatted=True) or ""),
                        "maquina": maq,
                        "operador": str(_cell(row, 4) or ""),
                        "op": str(_cell(row, 5) or ""),
                        "peca": str(_cell(row, 6) or ""),
                        "meta": _safe_int(_cell(row, 7), 0),
                        "prod": _safe_int(_cell(row, 8), 0),
                        "refugo_tipo": str(_cell(row, 13) or ""),
                        "refugo": _safe_int(_cell(row, 14), 0),
                        "motivo_parada": str(_cell(row, 16) or ""),
                        "parada_min": _safe_float(_cell(row, 17), 0.0),
                        "obs": str(_cell(row, 18) or ""),
                        "status": str(_cell(row, 19) or ""),
                    }
                )
            recent_events.reverse()

        # 2) Aba Estado_Maquinas (sobrescreve com estado mais recente da máquina)
        if est_rows:
            for row in est_rows:
                mid = str(_cell(row, 0) or "").strip().upper()
                if not re.fullmatch(r"M(0[1-9]|1[0-1])", mid):
                    continue
                num = _machine_num_from_id(mid)
                paradas = []
                op_hist = []
                try:
                    raw_p = _cell(row, 16)
                    if raw_p:
                        paradas = json.loads(str(raw_p))
                except Exception:
                    pass
                try:
                    raw_h = _cell(row, 17)
                    if raw_h:
                        op_hist = json.loads(str(raw_h))
                except Exception:
                    pass
                prev = machines.get(num, {})
                machines[num] = {
                    "id": mid,
                    "machine_num": num,
                    "op": str(_cell(row, 1) or prev.get("op", "")),
                    "peca": str(_cell(row, 2) or prev.get("peca", "")),
                    "descricao": str(_cell(row, 3) or prev.get("descricao", "")),
                    "meta": _safe_int(_cell(row, 4), prev.get("meta", 0)),
                    "prod": _safe_int(_cell(row, 5), prev.get("prod", 0)),
                    "refugo": _safe_int(_cell(row, 6), prev.get("refugo", 0)),
                    "mp": str(_cell(row, 7) or prev.get("mp", "")),
                    "pesoG": _safe_float(_cell(row, 8), prev.get("pesoG", 0.0)),
                    "beneficiamento": str(_cell(row, 9) or ""),
                    "status": str(_cell(row, 10) or prev.get("status", "")),
                    "workflowStage": str(_cell(row, 11) or prev.get("workflowStage", "")),
                    "lastOperator": str(_cell(row, 14) or prev.get("lastOperator", "")),
                    "moinho": str(_cell(row, 15) or ""),
                    "paradasTurno": paradas or prev.get("paradasTurno", []),
                    "paradas_min_total": round(
                        sum(_safe_float(p.get("minutos"), 0.0) for p in (paradas or prev.get("paradasTurno", [])) if isinstance(p, dict)),
                        1,
                    ),
                    "opHistory": (op_hist or prev.get("opHistory", []))[:20],
                    "lastUpdate": str(_cell(row, 18) or prev.get("lastUpdate", "")),
                    "molde": str(_cell(row, 21) or prev.get("molde", "")),
                    "prodEstimadaDia": _safe_int(_cell(row, 22), 0),
                }

        # 3) Aba Registros_RNC
        rncs = []
        if rnc_rows:
            for row in rnc_rows:
                rid = str(_cell(row, 0) or "").strip()
                if rid.startswith("RNC-"):
                    rncs.append(
                        {
                            "id": rid,
                            "data": str(_cell(row, 1, formatted=True) or ""),
                            "maquinaId": str(_cell(row, 4) or ""),
                            "maquinaNome": str(_cell(row, 5) or ""),
                            "op": str(_cell(row, 6) or ""),
                            "peca": str(_cell(row, 7) or ""),
                            "qtd": _safe_int(_cell(row, 9), 0),
                            "gravidade": str(_cell(row, 10) or ""),
                            "status": str(_cell(row, 11) or ""),
                            "descricao": str(_cell(row, 12) or ""),
                            "responsavel": str(_cell(row, 15) or ""),
                        }
                    )
            rncs.reverse()

        # 4) Aba Laudos_Emitidos
        laudos = []
        if lau_rows:
            for row in lau_rows:
                lid = str(_cell(row, 0) or "").strip()
                if lid.startswith("LAUDO-"):
                    raw_json = _cell(row, 18)
                    if raw_json:
                        try:
                            laudos.append(json.loads(str(raw_json)))
                            continue
                        except Exception:
                            pass
                    laudos.append(
                        {
                            "id": lid,
                            "data": str(_cell(row, 1, formatted=True) or ""),
                            "maquinaId": str(_cell(row, 3) or ""),
                            "op": str(_cell(row, 4) or ""),
                            "peca": str(_cell(row, 5) or ""),
                        }
                    )
            laudos.reverse()

        if not machines and not recent_events and not rncs:
            return None

        return {
            "synced_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "source": "Google Sheets (Portal SGQ)",
            "machines": {str(k): v for k, v in sorted(machines.items())},
            "recent_events": recent_events[:30],
            "rncs": rncs[:40],
            "laudos": laudos[:30],
        }

    def sync(self, memory: Any = None, catalog: Any = None, force: bool = False) -> dict[str, Any]:
        """Sincroniza da nuvem do Portal SGQ para o cache e para o SQLite do Agente."""
        now = time.time()
        if not force and self._last_sync_ts and (now - self._last_sync_ts) < self.cache_ttl:
            return {
                "ok": True,
                "from_cache": True,
                "source": self.snapshot.get("source") or self.last_source,
                "synced_at": self.snapshot.get("synced_at", ""),
                "machines_count": len(self.snapshot.get("machines") or {}),
                "rncs_count": len(self.snapshot.get("rncs") or []),
                "laudos_count": len(self.snapshot.get("laudos") or []),
            }

        data = None
        err_msgs = []
        if not self._webapp_disabled:
            try:
                data = self._fetch_via_webapp(timeout=5)
                if data is None:
                    self._webapp_disabled = True
            except Exception as exc:
                self._webapp_disabled = True
                err_msgs.append(f"WebApp: {exc}")

        if data is None:
            try:
                data = self._fetch_via_gviz()
            except Exception as exc:
                err_msgs.append(f"Sheets gviz: {exc}")

        if data is None:
            self.last_error = " | ".join(err_msgs) or "Sem retorno da nuvem do Portal."
            return {
                "ok": False,
                "erro": self.last_error,
                "source": "cache_local",
                "synced_at": self.snapshot.get("synced_at", ""),
                "machines_count": len(self.snapshot.get("machines") or {}),
            }

        self.snapshot = data
        self._last_sync_ts = now
        self.last_source = data["source"]
        self.last_error = ""
        # Enriquece descrições e MP com o catálogo/BOM e espelha no SQLite do Agente
        synced_sql = 0
        for num_str, rec in (data.get("machines") or {}).items():
            rec["op"] = _clean_code(rec.get("op"))
            rec["peca"] = _clean_code(rec.get("peca"))
            rec["molde"] = _clean_code(rec.get("molde"))
            if catalog is not None and rec.get("peca"):
                bom = catalog.get_bom(rec["peca"])
                if bom:
                    if not rec.get("descricao") and bom.get("desc"):
                        rec["descricao"] = bom["desc"]
                    if not rec.get("mp") and bom.get("mp"):
                        rec["mp"] = bom["mp"]
                    if not rec.get("pesoG") and bom.get("pesoG"):
                        rec["pesoG"] = bom["pesoG"]
                if not rec.get("descricao") or not rec.get("molde"):
                    hits = catalog.search_moldes(rec["peca"], limit=1)
                    if hits and hits[0]["codigo"].upper() == rec["peca"].upper():
                        if not rec.get("descricao"):
                            rec["descricao"] = hits[0]["descricao"]
                        if not rec.get("molde"):
                            rec["molde"] = hits[0]["molde"]

        self._save_cache()

        if memory is not None:
            for num_str, rec in (data.get("machines") or {}).items():
                num = int(num_str)
                info = catalog.get_machine_info(num) if catalog else {}
                peca_label = rec.get("descricao") or rec.get("peca") or ""
                obs_parts = []
                if rec.get("op"):
                    obs_parts.append(f"OP {rec['op']}")
                if rec.get("prod") or rec.get("meta"):
                    obs_parts.append(f"Prod {rec.get('prod', 0)}/{rec.get('meta', 0)} pçs")
                if rec.get("refugo"):
                    obs_parts.append(f"Refugo {rec['refugo']} pçs")
                if rec.get("status"):
                    obs_parts.append(f"Status: {rec['status']}")
                if rec.get("lastUpdate"):
                    obs_parts.append(f"Portal {rec['lastUpdate']}")

                memory.upsert_machine_status(
                    num,
                    machine_name=info.get("shortName", f"Injetora {num:02d}"),
                    molde=rec.get("molde", ""),
                    codigo_peca=rec.get("peca", ""),
                    peca=peca_label,
                    status=rec.get("workflowStage") or rec.get("status") or "EM_PRODUCAO",
                    operador=rec.get("lastOperator", ""),
                    observacao=" • ".join(obs_parts),
                    source="portal_cloud",
                )
                synced_sql += 1

        return {
            "ok": True,
            "from_cache": False,
            "source": data["source"],
            "synced_at": data["synced_at"],
            "machines_count": synced_sql or len(data.get("machines") or {}),
            "events_count": len(data.get("recent_events") or []),
            "rncs_count": len(data.get("rncs") or []),
            "laudos_count": len(data.get("laudos") or []),
        }

    def get_portal_machine(self, machine_num: int) -> dict[str, Any] | None:
        return (self.snapshot.get("machines") or {}).get(str(int(machine_num)))
