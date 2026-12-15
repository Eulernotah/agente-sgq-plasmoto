"""Teste interativo do BLOCO 1 — Cérebro do Agente + Loop Agêntico.

Execute com:
    python testar_bloco1.py

Você verá AO VIVO o agente decidindo chamar ferramentas, recebendo o resultado
e montando a resposta técnica final. Também aceita foto de peça com:
    /foto C:\\caminho\\da\\peca.jpg Qual defeito parece ser esse?
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from src.brain import AgentBrain, AgentStep, ToolRegistry
from src.config import load_config


# --- 2 ferramentas didáticas iniciais (no Bloco 3 plugamos o SGQ + Moldes + AulaIA reais!) ---
def calcular_producao_ciclo(cavidades: int, tempo_ciclo_segundos: float, horas_turno: float = 8.0) -> dict:
    """Calcula a produção teórica por hora e por turno de um molde de injeção plástica.

    Use esta ferramenta sempre que o usuário perguntar quantas peças um molde produz por hora
    ou por turno a partir de cavidades e tempo de ciclo em segundos.
    """
    if cavidades <= 0 or tempo_ciclo_segundos <= 0:
        return {"erro": "Cavidades e tempo de ciclo devem ser maiores que zero."}
    pecas_hora = round((3600.0 / tempo_ciclo_segundos) * cavidades, 1)
    pecas_turno = round(pecas_hora * horas_turno)
    return {
        "cavidades": cavidades,
        "tempo_ciclo_segundos": tempo_ciclo_segundos,
        "pecas_por_hora": pecas_hora,
        "horas_turno": horas_turno,
        "pecas_teoricas_no_turno": pecas_turno,
    }


def consultar_turno_atual() -> dict:
    """Retorna a data, hora atual e o turno estimado da fábrica (A, B ou C)."""
    agora = datetime.now()
    hora = agora.hour
    if 6 <= hora < 14:
        turno = "Turno A (Manhã: 06h–14h)"
    elif 14 <= hora < 22:
        turno = "Turno B (Tarde: 14h–22h)"
    else:
        turno = "Turno C (Noite: 22h–06h)"
    return {
        "data": agora.strftime("%d/%m/%Y"),
        "hora": agora.strftime("%H:%M"),
        "turno_estimado": turno,
    }


def mostrar_passo(step: AgentStep) -> None:
    status = "OK" if step.ok else "ERRO"
    print(f"  [Passo {step.step_number}] Ferramenta: {step.tool_name}({step.arguments}) -> {status}")
    print(f"             Retorno: {step.result}")


def main() -> None:
    cfg = load_config()
    print("=" * 68)
    print("  AGENTE COPILOTO SGQ PLASMOTO — TESTE DO BLOCO 1 (O CÉREBRO)")
    print("=" * 68)
    print(f"  Modelo configurado : {cfg.gemini_model}")
    print(f"  Chave Gemini API   : {'Configurada' if cfg.gemini_api_key else 'NÃO CONFIGURADA!'}")
    print("  Dica: digite 'sair' para encerrar ou '/foto caminho.jpg pergunta'")
    print("-" * 68)

    if not cfg.gemini_api_key:
        print("Configure GEMINI_API_KEY no arquivo .env antes de testar.")
        return

    registry = ToolRegistry()
    registry.register_many([calcular_producao_ciclo, consultar_turno_atual])
    brain = AgentBrain(config=cfg, registry=registry)

    history: list[dict[str, str]] = []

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

        image_path: Path | None = None
        mensagem = entrada

        if entrada.startswith("/foto "):
            partes = entrada[6:].strip().split(" ", 1)
            caminho = Path(partes[0].strip('"').strip("'"))
            if not caminho.exists():
                print(f"Arquivo não encontrado: {caminho}")
                continue
            image_path = caminho
            mensagem = partes[1] if len(partes) > 1 else ""

        print("\n[Agente pensando...]")
        try:
            result = brain.run(
                message=mensagem,
                history=history[-12:],
                image_path=image_path,
                on_step=mostrar_passo,
            )
        except Exception as exc:
            print(f"Erro ao chamar o agente: {exc}")
            continue

        print(f"\nCopiloto SGQ ({result.model_used}):\n{result.answer}")

        history.append({"role": "user", "content": mensagem or "[Foto enviada]"})
        history.append({"role": "model", "content": result.answer})


if __name__ == "__main__":
    main()
