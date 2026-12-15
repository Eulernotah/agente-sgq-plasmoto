"""BLOCO 3 — Arsenal de Ferramentas (Tools) do Agente Copiloto SGQ Plasmoto.

Conceito-chave de Engenharia de Agentes:
----------------------------------------
As ferramentas abaixo são funções Python comuns que o Gemini aciona sozinho durante o
Loop Agêntico (Bloco 1). Cada ferramenta lê ou grava dados REAIS:
- Catálogo real da Plasmoto (Moldes, Máquinas, Matéria-Prima/BOM)
- Base Técnica de Injeção Plástica + Aulas do AulaIA
- Memória SQLite (status ao vivo das máquinas, apontamentos/refugo, histórico SGQ e notas)
- Geradores estruturados de OEE, Ishikawa 6Ms, 5 Porquês, 5W2H e OS de Ferramentaria
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

from src.knowledge import KnowledgeBase
from src.memory import AgentMemory
from src.sgq_data import SGQCatalog, export_central_qualidade_backup


def _split_causes(raw: str, root_cause: str = "") -> list[dict[str, Any]]:
    items = [c.strip() for c in str(raw or "").split(";") if c.strip()]
    rc_low = (root_cause or "").strip().lower()
    out = []
    for txt in items:
        is_prio = bool(rc_low and (rc_low in txt.lower() or txt.lower() in rc_low))
        out.append({"text": txt, "priority": is_prio})
    return out


def _estimar_turno_atual() -> str:
    h = datetime.now().hour
    if 6 <= h < 14:
        return "Turno A"
    if 14 <= h < 22:
        return "Turno B"
    return "Turno C"


def build_sgq_tools(
    *,
    catalog: SGQCatalog,
    memory: AgentMemory,
    knowledge: KnowledgeBase,
    portal_cloud: Any = None,
) -> list[Callable[..., Any]]:
    """Constrói todas as ferramentas ligadas às instâncias reais de catálogo, memória e RAG."""

    # ==================================================================
    # GRUPO A — CATÁLOGO PLASMOTO & BASE TÉCNICA
    # ==================================================================
    def buscar_molde(consulta: str) -> dict[str, Any]:
        """Busca moldes da Plasmoto por número (ex: '14'), código da peça (ex: '17030' ou '3004'),
        prateleira (ex: 'B-46') ou descrição (ex: 'lente farol biz', 'capa corrente titan').
        Retorna locação, máquinas compatíveis, cavidades, ciclo padrão, pç/h, matéria-prima (BOM) e peso em gramas.
        """
        hits = catalog.search_moldes(consulta, limit=8)
        if not hits:
            return {
                "encontrados": 0,
                "mensagem": f"Nenhum molde encontrado para '{consulta}'. Tente outro número, código ou palavra-chave.",
            }
        return {"encontrados": len(hits), "moldes": hits}

    def listar_moldes_por_maquina_ou_setor(
        maquina: int = 0,
        prateleira_setor: str = "",
        local: str = "",
    ) -> dict[str, Any]:
        """Lista moldes filtrados por número da máquina injetora (1 a 10), setor/prateleira
        ('A', 'B', 'C', 'D', 'E', 'CHAO', 'EXTERNO') ou local ('SV', 'CV', 'SF', 'NL', 'SUL', 'INATIVO').
        """
        hits = catalog.filter_moldes(
            maquina=maquina, setor=prateleira_setor, local=local, limit=25
        )
        return {
            "filtros": {"maquina": maquina, "setor": prateleira_setor, "local": local},
            "encontrados": len(hits),
            "moldes": hits,
        }

    def consultar_base_tecnica(pergunta: str, origem: str = "") -> dict[str, Any]:
        """Pesquisa na base técnica de injeção plástica (defeitos, polímeros, secagem, parâmetros,
        OEE, Ishikawa, SMED, CEP) e nos resumos de aulas salvos no AulaIA.
        Use `origem='base_tecnica'`, `origem='aula_ia'` ou deixe vazio para buscar em ambos.
        """
        orig = origem.strip() or None
        hits = knowledge.search(pergunta, top_k=3, origin=orig)
        if not hits:
            return {
                "encontrados": 0,
                "dica": "Nenhum trecho direto encontrado na base local; responda usando conhecimento técnico geral de injeção plástica.",
            }
        return {"encontrados": len(hits), "trechos": hits}

    # ==================================================================
    # GRUPO B — CHÃO DE FÁBRICA AO VIVO (MÁQUINAS, APONTAMENTOS, REFUGO)
    # ==================================================================
    def consultar_status_maquina(maquina: int = 0) -> dict[str, Any]:
        """Consulta em tempo real o que está rodando na(s) máquina(s) injetora(s), OP, meta,
        produção acumulada, refugos, paradas, operador e apontamentos recentes — puxando
        automaticamente os dados ao vivo do Portal Qualidade Plasmoto (Google Sheets/WebApp)
        e combinando com a memória local SQLite.
        Passe `maquina=1` para consultar a Máquina 1, ou `maquina=0` para ver o panorama geral de todas.
        """
        sync_info = None
        if portal_cloud is not None:
            try:
                sync_info = portal_cloud.sync(memory=memory, catalog=catalog, force=False)
            except Exception:
                sync_info = None

        if maquina > 0:
            info = catalog.get_machine_info(maquina)
            live = memory.get_machine_status(maquina)
            portal_rec = portal_cloud.get_portal_machine(maquina) if portal_cloud else None
            logs_hoje = memory.get_production_logs(machine_num=maquina, only_today=True, limit=20)
            logs_recentes = (
                logs_hoje
                if logs_hoje
                else memory.get_production_logs(machine_num=maquina, only_today=False, limit=5)
            )

            molde_atual = (portal_rec or {}).get("molde") or (live or {}).get("molde") or info.get("molde", "")
            peca_codigo = (portal_rec or {}).get("peca") or (live or {}).get("codigo_peca") or ""
            molde_ficha = None
            if molde_atual:
                hits = catalog.search_moldes(molde_atual, limit=1)
                molde_ficha = hits[0] if hits else None
            elif peca_codigo:
                hits = catalog.search_moldes(peca_codigo, limit=1)
                molde_ficha = hits[0] if hits else None

            total_boas = sum(l["pecas_boas"] for l in logs_hoje)
            total_refugo = sum(l["refugo_qty"] for l in logs_hoje)
            total_parada = round(sum(l["parada_min"] for l in logs_hoje), 1)
            pct_refugo = (
                round((total_refugo / (total_boas + total_refugo)) * 100, 2)
                if (total_boas + total_refugo) > 0
                else 0.0
            )

            return {
                "maquina": maquina,
                "modelo_injetora": info.get("shortName", f"Injetora {maquina:02d}"),
                "portal_sincronizado": sync_info,
                "dados_ao_vivo_portal": portal_rec,
                "status_local_sqlite": live,
                "ficha_molde_ou_peca": molde_ficha,
                "apontamentos_locais_hoje": {
                    "apontamentos_hoje": len(logs_hoje),
                    "pecas_boas": total_boas,
                    "refugo_total": total_refugo,
                    "percentual_refugo": pct_refugo,
                    "paradas_min": total_parada,
                },
                "ultimos_apontamentos_locais": logs_recentes[:5],
            }

        # Panorama geral (maquina == 0)
        statuses = {s["machine_num"]: s for s in memory.list_machine_statuses()}
        all_nums = sorted(
            set(statuses.keys()) | {int(m.get("num") or 0) for m in catalog.machines if m.get("num")}
        )
        resumo_maquinas = []
        for num in all_nums:
            info = catalog.get_machine_info(num)
            st = statuses.get(num)
            prec = portal_cloud.get_portal_machine(num) if portal_cloud else None
            resumo_maquinas.append(
                {
                    "maquina": num,
                    "modelo": info.get("shortName", f"Injetora {num:02d}"),
                    "op": prec["op"] if prec else "",
                    "status": (prec.get("status") or prec.get("workflowStage")) if prec else (st["status"] if st else "SEM_REGISTRO"),
                    "etapa_workflow": prec.get("workflowStage", "") if prec else "",
                    "molde": (prec.get("molde") if prec else "") or (st["molde"] if st else ""),
                    "codigo_peca": (prec.get("peca") if prec else "") or (st["codigo_peca"] if st else ""),
                    "peca": (prec.get("descricao") if prec else "") or (st["peca"] if st else ""),
                    "prod_vs_meta": f"{prec.get('prod', 0)}/{prec.get('meta', 0)}" if prec else "",
                    "refugo_portal": prec.get("refugo", 0) if prec else 0,
                    "operador": (prec.get("lastOperator") if prec else "") or (st["operador"] if st else ""),
                    "atualizado_em": (prec.get("lastUpdate") if prec else "") or (st["updated_at"] if st else ""),
                }
            )
        logs_hoje = memory.get_production_logs(only_today=True, limit=30)
        return {
            "portal_sincronizado": sync_info,
            "total_maquinas": len(resumo_maquinas),
            "maquinas": resumo_maquinas,
            "apontamentos_locais_hoje": len(logs_hoje),
            "refugo_local_hoje": sum(l["refugo_qty"] for l in logs_hoje),
        }

    def consultar_portal_rncs_laudos_eventos(tipo: str = "tudo") -> dict[str, Any]:
        """Consulta RNCs (Registros de Não Conformidade), Laudos Emitidos e últimos eventos/apontamentos
        diretamente da nuvem do Portal Qualidade Plasmoto.
        `tipo` pode ser: 'tudo', 'rncs', 'laudos' ou 'eventos'.
        """
        if portal_cloud is None:
            return {"erro": "Conector do Portal não inicializado."}
        sync_res = portal_cloud.sync(memory=memory, catalog=catalog, force=True)
        snap = portal_cloud.snapshot
        t = (tipo or "tudo").strip().lower()
        out: dict[str, Any] = {
            "sincronizacao": sync_res,
            "atualizado_em": snap.get("synced_at", ""),
            "fonte": snap.get("source", ""),
        }
        if t in ("tudo", "rncs"):
            out["rncs"] = (snap.get("rncs") or [])[:15]
        if t in ("tudo", "laudos"):
            out["laudos"] = (snap.get("laudos") or [])[:15]
        if t in ("tudo", "eventos"):
            out["ultimos_eventos"] = (snap.get("recent_events") or [])[:15]
        return out

    def atualizar_status_maquina(
        maquina: int,
        molde: str = "",
        status: str = "EM_PRODUCAO",
        ciclo_real: float = 0.0,
        operador: str = "",
        observacao: str = "",
    ) -> dict[str, Any]:
        """Registra ou atualiza o que está rodando agora em uma máquina injetora no banco SQLite.
        Status válidos comuns: 'EM_PRODUCAO', 'SETUP', 'PARADA_MANUTENCAO', 'AGUARDANDO_QUALIDADE', 'PARADA'.
        Se informar o número do molde, preenche automaticamente código e descrição da peça pelo catálogo!
        """
        info = catalog.get_machine_info(maquina)
        codigo_peca = ""
        peca = ""
        molde_ficha = None
        if molde:
            hits = catalog.search_moldes(molde, limit=1)
            if hits:
                molde_ficha = hits[0]
                codigo_peca = molde_ficha["codigo"]
                peca = molde_ficha["descricao"]

        saved = memory.upsert_machine_status(
            maquina,
            machine_name=info.get("shortName", f"Injetora {maquina:02d}"),
            molde=molde,
            codigo_peca=codigo_peca,
            peca=peca,
            status=status.upper(),
            ciclo_real=ciclo_real,
            operador=operador,
            observacao=observacao,
            source="agente",
        )
        return {
            "salvo": True,
            "status_atualizado": saved,
            "ficha_molde": molde_ficha,
        }

    def registrar_apontamento_producao(
        maquina: int,
        pecas_boas: int = 0,
        refugo_qty: int = 0,
        defeito: str = "",
        parada_min: float = 0.0,
        motivo_parada: str = "",
        turno: str = "",
        molde: str = "",
        observacao: str = "",
    ) -> dict[str, Any]:
        """Registra um apontamento de produção, refugo (com tipo de defeito) e/ou parada de máquina
        no banco SQLite da fábrica. Se `molde` não for informado, usa o molde ativo na máquina.
        """
        st = memory.get_machine_status(maquina)
        molde_use = molde or (st["molde"] if st else "")
        peca_use = st["peca"] if st else ""
        if molde_use and not peca_use:
            hits = catalog.search_moldes(molde_use, limit=1)
            if hits:
                peca_use = hits[0]["descricao"]

        rec = memory.add_production_log(
            maquina,
            molde=molde_use,
            peca=peca_use,
            turno=turno or _estimar_turno_atual(),
            pecas_boas=pecas_boas,
            refugo_qty=refugo_qty,
            defeito=defeito,
            parada_min=parada_min,
            motivo_parada=motivo_parada,
            observacao=observacao,
            source="agente",
        )
        return {"salvo": True, "apontamento": rec}

    # ==================================================================
    # GRUPO C — FERRAMENTAS DA QUALIDADE & RELATÓRIOS SGQ
    # ==================================================================
    def calcular_e_salvar_oee(
        maquina: int,
        tempo_disponivel_min: float,
        tempo_paradas_min: float,
        ciclo_padrao_seg: float,
        cavidades: int,
        pecas_boas: int,
        refugo_qty: int,
        molde: str = "",
        peca: str = "",
        salvar: bool = True,
    ) -> dict[str, Any]:
        """Calcula o OEE (Disponibilidade, Performance e Qualidade) de uma injetora, identifica
        o principal gargalo de perda e salva o resultado no histórico SGQ (compatível com a Central da Qualidade).
        """
        if tempo_disponivel_min <= 0 or ciclo_padrao_seg <= 0 or cavidades <= 0:
            return {"erro": "Tempo disponível, ciclo padrão e cavidades devem ser maiores que zero."}

        tempo_operando_min = max(0.0, tempo_disponivel_min - tempo_paradas_min)
        disp = tempo_operando_min / tempo_disponivel_min
        total_pecas = pecas_boas + refugo_qty

        if tempo_operando_min > 0:
            cap_teorica = (tempo_operando_min * 60.0 / ciclo_padrao_seg) * cavidades
            perf = min(1.2, total_pecas / cap_teorica) if cap_teorica > 0 else 0.0
        else:
            cap_teorica = 0.0
            perf = 0.0

        qual = (pecas_boas / total_pecas) if total_pecas > 0 else 0.0
        oee = disp * min(1.0, perf) * qual

        disp_pct = round(disp * 100, 1)
        perf_pct = round(min(1.0, perf) * 100, 1)
        qual_pct = round(qual * 100, 1)
        oee_pct = round(oee * 100, 1)

        pilares = {"Disponibilidade": disp_pct, "Performance": perf_pct, "Qualidade": qual_pct}
        gargalo = min(pilares, key=pilares.get)
        classificacao = (
            "Classe Mundial (>= 85%)"
            if oee_pct >= 85
            else "Competitivo (70%–84%)"
            if oee_pct >= 70
            else "Abaixo da meta (< 70% — ação prioritária)"
        )

        info = catalog.get_machine_info(maquina)
        payload = {
            "artifact_type": "oee",
            "maquina": maquina,
            "maquina_label": info.get("shortName", f"Injetora {maquina:02d}"),
            "molde": molde,
            "peca": peca,
            "tempo_disponivel_min": tempo_disponivel_min,
            "tempo_paradas_min": tempo_paradas_min,
            "tempo_operando_min": round(tempo_operando_min, 1),
            "capacidade_teorica_pecas": round(cap_teorica),
            "pecas_boas": pecas_boas,
            "refugo_qty": refugo_qty,
            "disponibilidade_pct": disp_pct,
            "performance_pct": perf_pct,
            "qualidade_pct": qual_pct,
            "oee_pct": oee_pct,
            "classificacao": classificacao,
            "maior_gargalo": gargalo,
        }
        if salvar:
            rec = memory.save_quality_record(
                "oee",
                f"OEE {oee_pct}% — M{maquina:02d} {peca or ('Molde ' + molde)}".strip(),
                payload,
                machine_num=maquina,
                molde=molde,
                status="Registrado",
            )
            payload["record_id"] = rec["id"]
        return payload

    def gerar_ishikawa_6ms(
        efeito: str,
        maquina_causas: str,
        metodo_causas: str,
        material_causas: str,
        mao_de_obra_causas: str,
        medicao_causas: str,
        meio_ambiente_causas: str,
        causa_raiz_principal: str = "",
        machine_num: int = 0,
        molde: str = "",
    ) -> dict[str, Any]:
        """Gera e salva um Diagrama de Ishikawa (6Ms) no formato exato da Central da Qualidade Plasmoto.
        Separe múltiplas causas dentro de cada M usando ponto e vírgula ';'.
        """
        causes = {
            "maquina": _split_causes(maquina_causas, causa_raiz_principal),
            "metodo": _split_causes(metodo_causas, causa_raiz_principal),
            "material": _split_causes(material_causas, causa_raiz_principal),
            "maoDeObra": _split_causes(mao_de_obra_causas, causa_raiz_principal),
            "medicao": _split_causes(medicao_causas, causa_raiz_principal),
            "meioAmbiente": _split_causes(meio_ambiente_causas, causa_raiz_principal),
        }
        payload = {
            "artifact_type": "ishikawa",
            "effect": efeito,
            "rootCauseHighlight": causa_raiz_principal,
            "causes": causes,
        }
        rec = memory.save_quality_record(
            "ishikawa",
            efeito,
            payload,
            machine_num=machine_num,
            molde=molde,
            status="Salvo",
        )
        payload["record_id"] = rec["id"]
        return payload

    def gerar_cinco_porques(
        problema: str,
        porque_1: str,
        porque_2: str,
        porque_3: str,
        porque_4: str,
        porque_5: str,
        causa_raiz: str,
        machine_num: int = 0,
        molde: str = "",
    ) -> dict[str, Any]:
        """Estrutura e salva uma análise de 5 Porquês com causa raiz no formato compatível com o SGQ."""
        payload = {
            "artifact_type": "5whys",
            "problem": problema,
            "whys": [porque_1, porque_2, porque_3, porque_4, porque_5],
            "rootCause": causa_raiz,
        }
        rec = memory.save_quality_record(
            "5whys",
            problema,
            payload,
            machine_num=machine_num,
            molde=molde,
            status="Concluído",
        )
        payload["record_id"] = rec["id"]
        return payload

    def gerar_plano_5w2h(
        o_que: str,
        por_que: str,
        onde: str,
        quem: str,
        quando: str,
        como: str,
        quanto: str = "Sem custo adicional",
        machine_num: int = 0,
        molde: str = "",
    ) -> dict[str, Any]:
        """Cria e salva uma ação no Plano de Ação 5W2H (compatível com a Central da Qualidade)."""
        payload = {
            "artifact_type": "5w2h",
            "what": o_que,
            "why": por_que,
            "where": onde,
            "who": quem,
            "when": quando,
            "how": como,
            "howMuch": quanto,
            "status": "Pendente",
        }
        rec = memory.save_quality_record(
            "5w2h",
            o_que,
            payload,
            machine_num=machine_num,
            molde=molde,
            status="Pendente",
        )
        payload["record_id"] = rec["id"]
        return payload

    def abrir_os_ferramentaria(
        molde: str,
        problema: str,
        prioridade: str = "Alta",
        machine_num: int = 0,
        solicitante: str = "Euler",
    ) -> dict[str, Any]:
        """Gera e salva uma Ordem de Serviço (OS) de Manutenção para a Ferramentaria vinculada ao molde."""
        hits = catalog.search_moldes(molde, limit=1)
        ficha = hits[0] if hits else None
        payload = {
            "artifact_type": "os",
            "molde": molde,
            "descricao_peca": ficha["descricao"] if ficha else "",
            "locacao": ficha["locacao"] if ficha else "",
            "machine_num": machine_num,
            "problema": problema,
            "prioridade": prioridade,
            "solicitante": solicitante,
            "aberta_em": datetime.now().strftime("%d/%m/%Y %H:%M"),
            "status": "Aberta",
        }
        rec = memory.save_quality_record(
            "os",
            f"OS Molde {molde}: {problema[:60]}",
            payload,
            machine_num=machine_num,
            molde=molde,
            status="Aberta",
        )
        payload["os_numero"] = f"OS-{rec['id']:04d}"
        payload["record_id"] = rec["id"]
        return payload

    def consultar_historico_qualidade(
        tipo: str = "",
        molde: str = "",
        maquina: int = 0,
    ) -> dict[str, Any]:
        """Consulta análises e planos salvos anteriormente ('oee', 'ishikawa', '5whys', '5w2h', 'os'
        ou vazio para listar todos)."""
        recs = memory.list_quality_records(
            record_type=tipo.strip() or None,
            molde=molde.strip() or None,
            machine_num=maquina if maquina > 0 else None,
            limit=15,
        )
        return {"total": len(recs), "registros": recs}

    def salvar_nota_fabrica(
        nota: str,
        molde: str = "",
        maquina: int = 0,
        categoria: str = "chao_de_fabrica",
    ) -> dict[str, Any]:
        """Salva uma observação ou aprendizado importante na memória de longo prazo do agente
        (ex.: detalhe recorrente de um molde, ajuste validado de uma máquina)."""
        saved = memory.add_note(nota, category=categoria, molde=molde, machine_num=maquina)
        return {"salvo": True, "nota": saved}

    def exportar_backup_central_qualidade() -> dict[str, Any]:
        """Exporta todos os OEEs, Ishikawas, 5 Porquês e planos 5W2H gerados pelo agente
        em um arquivo JSON pronto para importar na Central da Qualidade Plasmoto."""
        path = export_central_qualidade_backup(memory)
        return {
            "exportado": True,
            "arquivo": str(path),
            "instrucao": "Na Central da Qualidade Plasmoto, clique em 'Usar em Outro PC / Backup' -> Importar JSON e selecione este arquivo.",
        }

    return [
        buscar_molde,
        listar_moldes_por_maquina_ou_setor,
        consultar_base_tecnica,
        consultar_status_maquina,
        consultar_portal_rncs_laudos_eventos,
        atualizar_status_maquina,
        registrar_apontamento_producao,
        calcular_e_salvar_oee,
        gerar_ishikawa_6ms,
        gerar_cinco_porques,
        gerar_plano_5w2h,
        abrir_os_ferramentaria,
        consultar_historico_qualidade,
        salvar_nota_fabrica,
        exportar_backup_central_qualidade,
    ]
