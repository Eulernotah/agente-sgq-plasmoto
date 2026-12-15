"""BLOCO 2 — Base Técnica (RAG leve) + Leitor Automático das Aulas do AulaIA.

Conceito-chave de Engenharia de Agentes (RAG — Retrieval-Augmented Generation):
-------------------------------------------------------------------------------
Em vez de colocar 50 páginas inteiras no prompt toda hora (o que gasta tokens e piora
o foco), o agente usa RAG:
1. Carrega documentos técnicos em `conhecimento/*.md` e aulas salvas em `aula-ia-plasmoto/aulas`.
2. Divide cada documento em seções/trechos (chunks).
3. Quando o usuário pergunta algo, o agente busca APENAS os trechos mais relevantes
   usando normalização de acentos + sinônimos de injeção plástica + pontuação por relevância.
4. O usuário pode jogar novos arquivos .md ou .txt dentro de `conhecimento/` a qualquer
   momento e o agente passa a conhecê-los automaticamente!
"""

from __future__ import annotations

import json
import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from src.config import AULA_IA_AULAS_DIR, KNOWLEDGE_DIR

STOPWORDS = {
    "a", "o", "as", "os", "de", "da", "do", "das", "dos", "e", "em", "no", "na",
    "nos", "nas", "para", "por", "com", "sem", "um", "uma", "uns", "umas", "que",
    "se", "ou", "ao", "aos", "esta", "este", "essa", "esse", "isso", "como", "mais",
    "muito", "esta", "estao", "foi", "ser", "ter", "tem", "sao", "pode", "fazer",
    "qual", "quais", "quando", "onde", "porque", "nao", "sim", "ja", "so", "ate",
}

# Sinônimos práticos de chão de fábrica de injeção plástica para melhorar a busca
SYNONYM_GROUPS = [
    {"rebarba", "flash", "escapamento", "sobra", "fechamento"},
    {"falha", "preenchimento", "incompleta", "curta", "short", "shot", "faltando"},
    {"rechupamento", "chupado", "chupada", "rechupe", "sink", "afundamento"},
    {"empenamento", "empenada", "torta", "deformacao", "deformada", "torcida"},
    {"mancha", "manchas", "ponto", "preto", "pretos", "contaminacao", "sujeira", "purga"},
    {"prata", "prateada", "prateadas", "estria", "estrias", "splay", "umidade", "bolha", "bolhas", "estufa", "secagem"},
    {"queimado", "queimada", "diesel", "gas", "gases", "respiro"},
    {"solda", "emenda", "fluxo"},
    {"extracao", "extrator", "pino", "risco", "riscos", "esbranquicado"},
    {"pc", "policarbonato", "cristal", "lente"},
    {"pmma", "acrilico"},
    {"abs", "parabola", "metalizacao"},
    {"pp", "polipropileno"},
    {"pa", "nylon", "poliamida"},
    {"oee", "disponibilidade", "performance", "qualidade", "eficiencia"},
    {"ishikawa", "espinha", "peixe", "6ms", "causa"},
    {"5w2h", "plano", "acao"},
    {"smed", "setup", "troca", "molde"},
    {"cep", "cp", "cpk", "desvio"},
]


def _normalize(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", (text or "").lower())
    clean = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return clean


def _tokenize(text: str) -> list[str]:
    norm = _normalize(text)
    raw = re.findall(r"[a-z0-9]+", norm)
    return [w for w in raw if len(w) >= 2 and w not in STOPWORDS]


def _expand_query_tokens(tokens: list[str]) -> set[str]:
    expanded = set(tokens)
    for tok in tokens:
        for group in SYNONYM_GROUPS:
            if tok in group:
                expanded.update(group)
    return expanded


@dataclass
class KnowledgeChunk:
    source: str
    origin: str  # "base_tecnica" ou "aula_ia"
    title: str
    content: str
    tokens: list[str]
    title_tokens: set[str]


class KnowledgeBase:
    """Indexa e pesquisa na base técnica (`conhecimento/`) e nas aulas do `AulaIA`."""

    def __init__(
        self,
        knowledge_dir: Path | None = None,
        aula_ia_dir: Path | None = None,
    ) -> None:
        self.knowledge_dir = knowledge_dir or KNOWLEDGE_DIR
        self.aula_ia_dir = aula_ia_dir or AULA_IA_AULAS_DIR
        self._chunks: list[KnowledgeChunk] = []
        self.reload()

    def reload(self) -> dict[str, int]:
        """Recarrega todos os arquivos técnicos e aulas do disco."""
        self._chunks = []
        tech_files = 0
        aula_files = 0

        # 1. Arquivos em conhecimento/ (.md e .txt)
        if self.knowledge_dir.exists():
            for path in sorted(self.knowledge_dir.rglob("*")):
                if path.is_file() and path.suffix.lower() in (".md", ".txt"):
                    try:
                        text = path.read_text(encoding="utf-8", errors="ignore")
                    except Exception:
                        continue
                    tech_files += 1
                    self._add_markdown_chunks(
                        text=text,
                        source=path.name,
                        origin="base_tecnica",
                        fallback_title=path.stem.replace("_", " ").title(),
                    )

        # 2. Aulas salvas no AulaIA • Plasmoto (resumo.md e aula.json)
        if self.aula_ia_dir.exists():
            for path in sorted(self.aula_ia_dir.rglob("*")):
                if not path.is_file():
                    continue
                if path.name.lower() == "resumo.md":
                    try:
                        text = path.read_text(encoding="utf-8", errors="ignore")
                    except Exception:
                        continue
                    aula_files += 1
                    rel = str(path.relative_to(self.aula_ia_dir))
                    self._add_markdown_chunks(
                        text=text,
                        source=f"AulaIA/{rel}",
                        origin="aula_ia",
                        fallback_title=path.parent.name,
                    )
                elif path.name.lower() == "aula.json":
                    # Só lê aula.json se não houver resumo.md na mesma pasta
                    if (path.parent / "resumo.md").exists():
                        continue
                    try:
                        data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
                    except Exception:
                        continue
                    text = self._extract_aula_json_text(data)
                    if text.strip():
                        aula_files += 1
                        rel = str(path.relative_to(self.aula_ia_dir))
                        self._add_markdown_chunks(
                            text=text,
                            source=f"AulaIA/{rel}",
                            origin="aula_ia",
                            fallback_title=data.get("title") or path.parent.name,
                        )

        return {
            "arquivos_base_tecnica": tech_files,
            "arquivos_aula_ia": aula_files,
            "total_secoes_indexadas": len(self._chunks),
        }

    def _extract_aula_json_text(self, data: dict[str, Any]) -> str:
        parts = []
        title = data.get("title") or data.get("titulo") or ""
        if title:
            parts.append(f"## {title}")
        for key in ("summary", "resumo", "keyPoints", "pontosImportantes", "plasmotoExamples", "exemplosPlasmoto"):
            val = data.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val.strip())
            elif isinstance(val, list):
                for item in val:
                    if isinstance(item, str):
                        parts.append(f"- {item}")
                    elif isinstance(item, dict):
                        parts.append(" - ".join(str(v) for v in item.values() if v))
        return "\n".join(parts)

    def _add_markdown_chunks(
        self,
        *,
        text: str,
        source: str,
        origin: str,
        fallback_title: str,
    ) -> None:
        # Divide por subtítulos ## ou ### mantendo cada bloco completo e legível
        sections = re.split(r"(?m)^(?=#{2,3}\s+)", text.strip())
        for sec in sections:
            sec = sec.strip()
            if not sec:
                continue
            lines = sec.splitlines()
            first_line = lines[0].strip()
            if first_line.startswith("#"):
                title = first_line.lstrip("#").strip()
                body = "\n".join(lines[1:]).strip()
            else:
                title = fallback_title
                body = sec
            if not body:
                continue
            full_text = f"{title}\n{body}"
            self._chunks.append(
                KnowledgeChunk(
                    source=source,
                    origin=origin,
                    title=title,
                    content=body,
                    tokens=_tokenize(full_text),
                    title_tokens=set(_tokenize(title)),
                )
            )

    def stats(self) -> dict[str, Any]:
        sources_tech = sorted({c.source for c in self._chunks if c.origin == "base_tecnica"})
        sources_aulas = sorted({c.source for c in self._chunks if c.origin == "aula_ia"})
        return {
            "total_secoes": len(self._chunks),
            "base_tecnica": sources_tech,
            "aulas_aula_ia": sources_aulas,
        }

    def search(
        self,
        query: str,
        *,
        top_k: int = 3,
        origin: str | None = None,
    ) -> list[dict[str, Any]]:
        """Busca os trechos mais relevantes para a pergunta do usuário."""
        q_tokens = _tokenize(query)
        if not q_tokens:
            return []
        expanded = _expand_query_tokens(q_tokens)
        direct_set = set(q_tokens)

        scored: list[tuple[float, KnowledgeChunk]] = []
        for chunk in self._chunks:
            if origin and chunk.origin != origin:
                continue
            if not chunk.tokens:
                continue

            score = 0.0
            token_counts: dict[str, int] = {}
            for t in chunk.tokens:
                token_counts[t] = token_counts.get(t, 0) + 1

            for qt in expanded:
                is_direct = qt in direct_set
                weight = 2.0 if is_direct else 0.9
                if qt in chunk.title_tokens:
                    score += 4.0 * weight
                if qt in token_counts:
                    tf = 1.0 + math.log(token_counts[qt])
                    score += tf * weight

            if score > 0:
                scored.append((score, chunk))

        scored.sort(key=lambda item: item[0], reverse=True)
        results = []
        for sc, ch in scored[:top_k]:
            results.append(
                {
                    "titulo": ch.title,
                    "fonte": ch.source,
                    "origem": ch.origin,
                    "relevancia": round(sc, 2),
                    "conteudo": ch.content[:1800],
                }
            )
        return results
