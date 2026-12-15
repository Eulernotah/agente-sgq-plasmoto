"""BLOCO 3 — Leitor dos Catálogos Reais da Plasmoto (Moldes, Máquinas, BOM) e Exportador SGQ.

Extrai automaticamente de `portal-qualidade-plasmoto/gestao-moldes-plasmoto.html`:
- INITIAL_MOLDES  (prateleira, molde, descrição, código, local, máquina, cavidades, ciclo, prodHora)
- INITIAL_MACHINES (lista de injetoras com modelo e tonelagem)
- BASE_BOM        (matéria-prima exata e peso em gramas por código de peça)

Também suporta sobrescrita/atualização via arquivo `data/portal_sync.json` quando o usuário
exportar ou sincronizar dados ao vivo do Portal SGQ.
"""

from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any

from src.config import DATA_DIR, EXPORTS_DIR, GESTAO_MOLDES_HTML


def _norm(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(text or "").strip().lower())
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def _extract_js_const(html_text: str, const_name: str) -> Any:
    """Extrai um JSON atribuído a `const <NOME> = ...;` no HTML de gestão de moldes."""
    pattern = rf"const\s+{re.escape(const_name)}\s*=\s*(\[.*?\]|\{{.*?\}})\s*;"
    match = re.search(pattern, html_text, flags=re.DOTALL)
    if not match:
        return None
    raw = match.group(1)
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _parse_machine_numbers(raw: str) -> list[int]:
    nums = [int(x) for x in re.findall(r"\d+", str(raw or ""))]
    return sorted({n for n in nums if 1 <= n <= 30})


class SGQCatalog:
    """Catálogo técnico vivo da Plasmoto (Moldes + Máquinas + Matéria-Prima/BOM)."""

    def __init__(self, html_path: Path | None = None) -> None:
        self.html_path = html_path or GESTAO_MOLDES_HTML
        self.bundled_catalog_path = DATA_DIR / "catalogo_plasmoto.json"
        self.sync_path = DATA_DIR / "portal_sync.json"
        self.moldes: list[dict[str, Any]] = []
        self.machines: list[dict[str, Any]] = []
        self.bom: dict[str, dict[str, Any]] = {}
        self.reload()

    def reload(self) -> dict[str, int]:
        self.moldes = []
        self.machines = []
        self.bom = {}

        if self.html_path.exists():
            html = self.html_path.read_text(encoding="utf-8", errors="ignore")
            m = _extract_js_const(html, "INITIAL_MOLDES")
            if isinstance(m, list):
                self.moldes = m
            mc = _extract_js_const(html, "INITIAL_MACHINES")
            if isinstance(mc, list):
                self.machines = mc
            b = _extract_js_const(html, "BASE_BOM")
            if isinstance(b, dict):
                self.bom = b
        elif self.bundled_catalog_path.exists():
            try:
                bundled = json.loads(self.bundled_catalog_path.read_text(encoding="utf-8"))
                if isinstance(bundled.get("moldes"), list):
                    self.moldes = bundled["moldes"]
                if isinstance(bundled.get("machines"), list):
                    self.machines = bundled["machines"]
                if isinstance(bundled.get("bom"), dict):
                    self.bom = bundled["bom"]
            except Exception:
                pass

        # Se houver arquivo sincronizado do Portal SGQ, mescla moldes/máquinas atualizados
        if self.sync_path.exists():
            try:
                synced = json.loads(self.sync_path.read_text(encoding="utf-8"))
                if isinstance(synced.get("moldes"), list) and synced["moldes"]:
                    self.moldes = synced["moldes"]
                if isinstance(synced.get("machines"), list) and synced["machines"]:
                    self.machines = synced["machines"]
            except Exception:
                pass

        return {
            "total_moldes": len(self.moldes),
            "total_maquinas": len(self.machines),
            "total_bom": len(self.bom),
        }

    def get_bom(self, codigo: str) -> dict[str, Any] | None:
        raw = str(codigo or "").strip().upper().split("/")[0].split(",")[0].strip()
        if not raw:
            return None
        no_zero = raw.lstrip("0") or raw
        pad5 = no_zero.zfill(5) if no_zero.isdigit() and len(no_zero) < 5 else raw
        for key in (raw, no_zero, pad5):
            if key in self.bom:
                return self.bom[key]
        return None

    def enrich_molde(self, item: dict[str, Any]) -> dict[str, Any]:
        bom = self.get_bom(item.get("codigo", ""))
        enriched = {
            "molde": str(item.get("molde", "")).strip(),
            "codigo": str(item.get("codigo", "")).strip(),
            "descricao": str(item.get("descricao", "")).strip(),
            "locacao": str(item.get("locacao", "")).strip() or "SEM_LOCACAO",
            "local": str(item.get("local", "")).strip() or "-",
            "maquinas_compativeis": str(item.get("maquina", "")).strip() or "-",
            "cavidades": int(item.get("cavidades") or 0),
            "ciclo_padrao_seg": float(item.get("ciclo") or 0),
            "prod_hora": int(item.get("prodHora") or 0),
            "pecas_por_caixa": int(item.get("pcaCxa") or 0),
        }
        if bom:
            enriched["materia_prima"] = bom.get("mp", "") or "Não informada"
            enriched["peso_peca_g"] = bom.get("pesoG", 0)
        else:
            enriched["materia_prima"] = "Não encontrada no BOM"
            enriched["peso_peca_g"] = 0
        return enriched

    def get_machine_info(self, machine_num: int) -> dict[str, Any]:
        for m in self.machines:
            if int(m.get("num") or 0) == int(machine_num):
                return dict(m)
        return {
            "id": f"M{int(machine_num):02d}",
            "num": int(machine_num),
            "shortName": f"Injetora {int(machine_num):02d}",
            "workflowStage": "AGUARDANDO_SETUP",
            "molde": "",
            "peca": "",
        }

    def search_moldes(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        q = _norm(query)
        if not q:
            return []

        # Extrai número puro se o usuário escreveu "molde 14" ou "m14"
        num_match = re.fullmatch(r"(?:molde\s*)?(\d+)", q)
        exact_num = num_match.group(1) if num_match else ""

        scored: list[tuple[int, dict[str, Any]]] = []
        q_words = [w for w in re.findall(r"[a-z0-9]+", q) if len(w) >= 2]

        for item in self.moldes:
            molde_num = str(item.get("molde", "")).strip()
            codigo = _norm(item.get("codigo", ""))
            loc = _norm(item.get("locacao", ""))
            desc = _norm(item.get("descricao", ""))
            local = _norm(item.get("local", ""))

            score = 0
            if exact_num and molde_num == exact_num:
                score += 500
            elif q == codigo and codigo:
                score += 400
            elif q == loc and loc:
                score += 350
            else:
                if exact_num and exact_num in codigo:
                    score += 80
                if q in desc:
                    score += 50
                if q_words:
                    hits = sum(1 for w in q_words if w in desc or w in codigo or w == molde_num or w == loc or w == local)
                    if hits == len(q_words):
                        score += 45 + hits * 5
                    elif hits > 0:
                        score += hits * 10

            if score > 0:
                scored.append((score, item))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [self.enrich_molde(item) for _, item in scored[:limit]]

    def filter_moldes(
        self,
        *,
        maquina: int = 0,
        setor: str = "",
        local: str = "",
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        setor_u = (setor or "").strip().upper()
        local_u = (local or "").strip().upper()
        out = []
        for item in self.moldes:
            if maquina > 0:
                nums = _parse_machine_numbers(item.get("maquina", ""))
                if maquina not in nums:
                    continue
            if setor_u:
                loc = str(item.get("locacao", "")).strip().upper()
                if setor_u in ("A", "B", "C", "D", "E"):
                    if not loc.startswith(f"{setor_u}-"):
                        continue
                elif setor_u in ("CHAO", "CHÃO"):
                    if loc not in ("CHAO", "CHÃO"):
                        continue
                elif setor_u not in loc:
                    continue
            if local_u:
                loc_field = str(item.get("local", "")).strip().upper()
                if loc_field != local_u:
                    continue
            out.append(self.enrich_molde(item))
            if len(out) >= limit:
                break
        return out


def export_central_qualidade_backup(memory: Any) -> Path:
    """Gera um arquivo JSON 100% compatível com a importação da Central da Qualidade Plasmoto."""
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)

    oee_recs = memory.list_quality_records(record_type="oee", limit=50)
    ish_recs = memory.list_quality_records(record_type="ishikawa", limit=30)
    whys_recs = memory.list_quality_records(record_type="5whys", limit=10)
    w2h_recs = memory.list_quality_records(record_type="5w2h", limit=100)

    oee_history = []
    for r in oee_recs:
        p = r["payload"]
        oee_history.append(
            {
                "id": f"agente-oee-{r['id']}",
                "date": r["created_at"],
                "machine": p.get("maquina_label", f"Injetora {r['machine_num']:02d}"),
                "part": p.get("peca") or f"Molde {r['molde']}",
                "disp": p.get("disponibilidade_pct", 0),
                "perf": p.get("performance_pct", 0),
                "qual": p.get("qualidade_pct", 0),
                "oee": p.get("oee_pct", 0),
                "good": p.get("pecas_boas", 0),
                "scrap": p.get("refugo_qty", 0),
            }
        )

    ishikawa_saved = []
    for r in ish_recs:
        p = r["payload"]
        ishikawa_saved.append(
            {
                "id": f"agente-ish-{r['id']}",
                "savedAt": r["created_at"][:10],
                "effect": p.get("effect", r["title"]),
                "causes": p.get("causes", {}),
            }
        )

    ishikawa_current = (
        {
            "effect": ishikawa_saved[0]["effect"],
            "causes": ishikawa_saved[0]["causes"],
        }
        if ishikawa_saved
        else {
            "effect": "",
            "causes": {
                "maquina": [],
                "metodo": [],
                "material": [],
                "maoDeObra": [],
                "medicao": [],
                "meioAmbiente": [],
            },
        }
    )

    five_whys = (
        whys_recs[0]["payload"]
        if whys_recs
        else {"problem": "", "whys": ["", "", "", "", ""], "rootCause": ""}
    )

    actions_5w2h = []
    for r in w2h_recs:
        p = r["payload"]
        actions_5w2h.append(
            {
                "id": f"agente-act-{r['id']}",
                "what": p.get("what", r["title"]),
                "why": p.get("why", ""),
                "where": p.get("where", ""),
                "who": p.get("who", ""),
                "when": p.get("when", ""),
                "how": p.get("how", ""),
                "howMuch": p.get("howMuch", "Sem custo adicional"),
                "status": r.get("status", "Pendente"),
            }
        )

    backup = {
        "exportedAt": datetime.now().isoformat(),
        "source": "Agente Copiloto SGQ Plasmoto",
        "oeeHistory": oee_history,
        "ishikawaCurrent": ishikawa_current,
        "ishikawaSaved": ishikawa_saved,
        "fiveWhys": five_whys,
        "actions5w2h": actions_5w2h,
    }

    out_path = EXPORTS_DIR / "backup-central-qualidade-plasmoto.json"
    out_path.write_text(json.dumps(backup, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path
