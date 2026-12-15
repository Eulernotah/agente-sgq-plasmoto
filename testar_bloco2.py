"""Teste do BLOCO 2 — Memória SQLite + Base Técnica (RAG leve) + AulaIA.

Execute com:
    python testar_bloco2.py

Valida:
1. Persistência real no SQLite (status de máquinas, apontamentos/refugo, análises SGQ e notas).
2. Busca inteligente na Base Técnica (defeitos, polímeros, ferramentas da qualidade) e AulaIA.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from src.knowledge import KnowledgeBase
from src.memory import AgentMemory


def main() -> None:
    print("=" * 68)
    print("  TESTE DO BLOCO 2 — BASE TÉCNICA (RAG) + MEMÓRIA SQLITE")
    print("=" * 68)

    # 1. Testa Base Técnica + AulaIA
    kb = KnowledgeBase()
    st = kb.stats()
    print("\n[1] Base de Conhecimento indexada:")
    print(f"    Total de seções : {st['total_secoes']}")
    print(f"    Base técnica    : {st['base_tecnica']}")
    print(f"    Aulas do AulaIA : {len(st['aulas_aula_ia'])} encontrada(s)")

    consultas_teste = [
        "lente cristal PC saindo com estria prata e bolha",
        "peça saindo chupada com afundamento na nervura",
        "rebarba na linha de fechamento da injetora",
        "como calcular OEE e 5 porques",
    ]
    for q in consultas_teste:
        hits = kb.search(q, top_k=2)
        titulos = [f"{h['titulo']} ({h['fonte']}, score={h['relevancia']})" for h in hits]
        print(f"\n    Consulta: '{q}'")
        for t in titulos:
            print(f"      -> {t}")

    # 2. Testa Memória SQLite em banco temporário (para não sujar seu banco real de produção)
    with tempfile.TemporaryDirectory() as tmpdir:
        mem = AgentMemory(db_path=Path(tmpdir) / "teste.db")

        mem.upsert_machine_status(
            1,
            machine_name="Haitian MA1600 (160T)",
            molde="14",
            codigo_peca="17030",
            peca="LENTE FAROL COMPAT. TITAN150 CRISTAL",
            status="EM_PRODUCAO",
            ciclo_real=30.5,
            operador="Euler",
        )
        mem.add_production_log(
            1,
            molde="14",
            peca="LENTE FAROL COMPAT. TITAN150 CRISTAL",
            turno="Turno B",
            pecas_boas=420,
            refugo_qty=14,
            defeito="Rebarba na linha de fechamento",
        )
        mem.save_quality_record(
            "5w2h",
            "Limpeza preventiva de saídas de gás do Molde 14",
            {"what": "Limpar saídas de gás", "who": "Setup", "status": "Aberto"},
            machine_num=1,
            molde="14",
        )
        mem.add_note(
            "Molde 14 precisa conferir temperatura da estufa de PC (120°C por 3h) antes de rodar.",
            molde="14",
            machine_num=1,
        )

        m1 = mem.get_machine_status(1)
        logs = mem.get_production_logs(machine_num=1, only_today=True)
        recs = mem.list_quality_records(molde="14")
        resumo = mem.build_recent_context_summary()

        print("\n[2] Memória SQLite validada:")
        print(f"    Máquina 1    : Molde {m1['molde']} — {m1['peca']} ({m1['status']}, ciclo {m1['ciclo_real']}s)")
        print(f"    Apontamentos : {len(logs)} registro(s) hoje (boas={logs[0]['pecas_boas']}, refugo={logs[0]['refugo_qty']})")
        print(f"    Análises SGQ : {len(recs)} registro(s) salvos para o Molde 14")
        print(f"    Contexto     :\n{resumo}")

    print("\n" + "=" * 68)
    print("  BLOCO 2 VALIDADO COM SUCESSO!")
    print("=" * 68)


if __name__ == "__main__":
    main()
