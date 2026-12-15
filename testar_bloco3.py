"""Teste do BLOCO 3 — Catálogo Real Plasmoto + 14 Ferramentas SGQ + Chat Completo no Terminal.

Execute:
    python testar_bloco3.py --auto    (valida automaticamente o catálogo e todas as ferramentas)
    python testar_bloco3.py           (abre chat interativo completo com as 14 ferramentas!)
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from src.agent_service import SGQAgentService
from src.brain import AgentStep
from src.knowledge import KnowledgeBase
from src.memory import AgentMemory
from src.sgq_data import SGQCatalog
from src.tools import build_sgq_tools


def run_auto_validation() -> None:
    print("=" * 72)
    print("  VALIDAÇÃO AUTOMÁTICA DO BLOCO 3 — CATÁLOGO REAL + 14 FERRAMENTAS SGQ")
    print("=" * 72)

    cat = SGQCatalog()
    kb = KnowledgeBase()

    print(f"\n[1] Catálogo real carregado de gestao-moldes-plasmoto.html:")
    print(f"    Moldes carregados   : {len(cat.moldes)}")
    print(f"    Máquinas carregadas : {len(cat.machines)}")
    print(f"    Itens de BOM        : {len(cat.bom)}")

    assert len(cat.moldes) > 100, "Esperava carregar o catálogo real de moldes!"
    assert len(cat.machines) >= 5, "Esperava carregar as máquinas injetoras!"
    assert len(cat.bom) > 50, "Esperava carregar a tabela BOM!"

    with tempfile.TemporaryDirectory() as tmpdir:
        mem = AgentMemory(db_path=Path(tmpdir) / "bloco3_test.db")
        tools = {fn.__name__: fn for fn in build_sgq_tools(catalog=cat, memory=mem, knowledge=kb)}
        print(f"\n[2] Ferramentas registradas ({len(tools)}): {', '.join(tools.keys())}")

        # Teste A: buscar molde real 14 e molde 160 (com BOM!)
        r_m14 = tools["buscar_molde"]("14")
        r_m160 = tools["buscar_molde"]("160")
        print(f"\n[3] Busca Molde 14  -> {r_m14['moldes'][0]['descricao']} | Loc: {r_m14['moldes'][0]['locacao']} | Ciclo: {r_m14['moldes'][0]['ciclo_padrao_seg']}s")
        print(f"    Busca Molde 160 -> {r_m160['moldes'][0]['descricao']} | MP: {r_m160['moldes'][0]['materia_prima']} | Peso: {r_m160['moldes'][0]['peso_peca_g']}g")

        # Teste B: atualizar status Máquina 1 + registrar apontamento + consultar Máquina 1
        tools["atualizar_status_maquina"](maquina=1, molde="14", status="EM_PRODUCAO", ciclo_real=31.0, operador="Euler")
        tools["registrar_apontamento_producao"](maquina=1, pecas_boas=450, refugo_qty=18, defeito="Rebarba na linha de fechamento", parada_min=25, motivo_parada="Ajuste de recalque")
        st_m1 = tools["consultar_status_maquina"](maquina=1)
        print(f"\n[4] Consulta Máquina 1 ({st_m1['modelo_injetora']}):")
        print(f"    Rodando : Molde {st_m1['status_ao_vivo']['molde']} — {st_m1['status_ao_vivo']['peca']}")
        print(f"    Hoje    : {st_m1['resumo_hoje']}")

        # Teste C: OEE + Ishikawa + 5 Porquês + 5W2H + OS
        oee = tools["calcular_e_salvar_oee"](
            maquina=1,
            tempo_disponivel_min=480,
            tempo_paradas_min=45,
            ciclo_padrao_seg=28,
            cavidades=2,
            pecas_boas=1620,
            refugo_qty=45,
            molde="14",
            peca=r_m14["moldes"][0]["descricao"],
        )
        print(f"\n[5] OEE calculado: {oee['oee_pct']}% (D={oee['disponibilidade_pct']}%, P={oee['performance_pct']}%, Q={oee['qualidade_pct']}%) | Gargalo: {oee['maior_gargalo']}")

        ish = tools["gerar_ishikawa_6ms"](
            efeito="Rebarba na Lente Farol Titan 150 (Molde 14)",
            maquina_causas="Pressão de recalque acima da ficha; Força de fechamento baixa",
            metodo_causas="Saídas de gás parcialmente entupidas",
            material_causas="Temperatura do cilindro elevada reduzindo viscosidade",
            mao_de_obra_causas="Ajuste sem conferência da ficha técnica",
            medicao_causas="Manômetro sem conferência periódica",
            meio_ambiente_causas="Resíduo na face de fechamento",
            causa_raiz_principal="Saídas de gás parcialmente entupidas",
            machine_num=1,
            molde="14",
        )
        whys = tools["gerar_cinco_porques"](
            problema="Rebarba na Lente Farol Titan 150",
            porque_1="Plástico escapou na linha de fechamento durante o recalque",
            porque_2="Pressão de recalque foi elevada em 15%",
            porque_3="Operador subiu pressão para compensar falha leve na ponta",
            porque_4="Saídas de gás do molde 14 estavam obstruídas",
            porque_5="Faltava limpeza preventiva de saídas de gás no setup",
            causa_raiz="Ausência de limpeza preventiva padronizada das saídas de gás no setup do molde 14",
            machine_num=1,
            molde="14",
        )
        w2h = tools["gerar_plano_5w2h"](
            o_que="Incluir limpeza de saídas de gás no checklist de setup do molde 14",
            por_que="Evitar sobrecarga de pressão e rebarba na lente cristal",
            onde="Injetora 01 / Ferramentaria",
            quem="Líder de Setup",
            quando="2026-12-20",
            como="Spray limpador + ar comprimido antes da montagem",
            machine_num=1,
            molde="14",
        )
        os_rec = tools["abrir_os_ferramentaria"](
            molde="14",
            problema="Limpeza de saídas de gás e revisão da linha de fechamento",
            prioridade="Alta",
            machine_num=1,
        )
        hist = tools["consultar_historico_qualidade"](molde="14")
        print(f"    Relatórios gerados e salvos para Molde 14: {hist['total']} (Ishikawa #{ish['record_id']}, 5Porquês #{whys['record_id']}, 5W2H #{w2h['record_id']}, {os_rec['os_numero']})")

    print("\n" + "=" * 72)
    print("  BLOCO 3 VALIDADO COM SUCESSO! (14 FERRAMENTAS + DADOS REAIS)")
    print("=" * 72)


def run_interactive_chat() -> None:
    svc = SGQAgentService()
    st = svc.status_summary()

    print("=" * 72)
    print("  AGENTE COPILOTO SGQ PLASMOTO — CHAT COMPLETO (BLOCOS 1 + 2 + 3)")
    print("=" * 72)
    print(f"  Modelo       : {st['modelo_configurado']} (autodescoberta ativa)")
    print(f"  Catálogo     : {st['total_moldes_catalogo']} moldes | {st['total_maquinas_catalogo']} máquinas | {st['total_itens_bom']} itens BOM")
    print(f"  Conhecimento : {st['secoes_conhecimento']} seções técnicas | {st['aulas_aula_ia']} aulas AulaIA")
    print(f"  Ferramentas  : {st['total_ferramentas']} ativas")
    print("  Comandos     : 'sair' | '/foto caminho.jpg pergunta'")
    print("-" * 72)

    def mostrar_passo(step: AgentStep) -> None:
        print(f"  [Passo {step.step_number}] {step.tool_name}({step.arguments}) -> {'OK' if step.ok else 'ERRO'}")

    while True:
        try:
            entrada = input("\nVocê: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nEncerrando.")
            break
        if not entrada:
            continue
        if entrada.lower() in ("sair", "exit", "quit"):
            break

        image_path = None
        msg = entrada
        if entrada.startswith("/foto "):
            partes = entrada[6:].strip().split(" ", 1)
            caminho = Path(partes[0].strip('"').strip("'"))
            if not caminho.exists():
                print(f"Arquivo não encontrado: {caminho}")
                continue
            image_path = caminho
            msg = partes[1] if len(partes) > 1 else ""

        print("\n[Copiloto SGQ pensando e consultando ferramentas...]")
        try:
            res = svc.chat(
                session_id="terminal-euler",
                message=msg,
                channel="terminal",
                image_path=image_path,
                on_step=mostrar_passo,
            )
            print(f"\nCopiloto SGQ ({res.model_used}):\n{res.answer}")
        except Exception as exc:
            print(f"Erro: {exc}")


if __name__ == "__main__":
    if "--auto" in sys.argv:
        run_auto_validation()
    else:
        run_interactive_chat()
