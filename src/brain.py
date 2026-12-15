"""BLOCO 1 — O Cérebro do Agente (Loop Agêntico ReAct + Gemini Multimodal).

Conceito-chave de Engenharia de Agentes:
----------------------------------------
Um chatbot comum faz:
    Pergunta do usuário -> Modelo responde -> Fim.

Um AGENTE DE IA faz um LOOP (ReAct: Reason + Act):
    1. Recebe o objetivo do usuário (texto, foto da peça ou áudio).
    2. O modelo DECIDE se já consegue responder ou se precisa chamar uma ou mais FERRAMENTAS.
    3. Nosso código EXECUTA as ferramentas reais (consultar moldes, calcular OEE, ler base técnica,
       gerar Ishikawa/5W2H, consultar memória...).
    4. Devolvemos o resultado das ferramentas para o modelo OBSERVAR.
    5. O modelo decide se precisa chamar outra ferramenta (encadeamento) ou se já tem evidências
       para montar a resposta final estruturada.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from google import genai
from google.genai import types

from src.config import AppConfig, FALLBACK_MODELS, load_config

logger = logging.getLogger("agente_sgq.brain")

_EXCLUDED_MODEL_RE = re.compile(
    r"(embedding|imagen|veo|tts|transcribe|robotics|decision|live|aqa|gemma|computer-use|-image|nano|lyria)",
    re.IGNORECASE,
)


def _score_model_priority(model_id: str) -> int:
    mid = model_id.lower()
    if mid == "gemini-3.8-flash":
        return 100
    if mid == "gemini-4-hydrogen":
        return 95
    if mid == "gemini-4-neon":
        return 92
    if mid == "gemini-4-carbon":
        return 88
    if mid.startswith("gemini-4") and "flash" in mid:
        return 96
    if mid.startswith("gemini-4"):
        return 86
    if mid.startswith("gemini-3") and "flash" in mid and "lite" not in mid:
        return 84
    if mid == "gemini-3.5-flash":
        return 75
    if mid == "gemini-3.5-flash-lite":
        return 70
    if "flash" in mid and "2.0" not in mid and "1.5" not in mid:
        return 68
    if "pro" in mid:
        return 60
    return 40


SYSTEM_PROMPT = """Você é o **Copiloto SGQ da Plasmoto**, um agente especialista em Engenharia de Processos de Injeção Plástica, Gestão da Qualidade (SGQ) e Ferramentaria/Moldes para fabricação de peças plásticas de motocicletas (lentes cristal, parábolas, carcaças de painel, carenagens, capas de corrente, suportes e acabamentos).

Seu papel no chão de fábrica:
1. Ajudar o usuário (Euler) a diagnosticar defeitos de injeção plástica (rebarba, falha de preenchimento, rechupamento, empenamento, manchas, bolhas, prata/umidade, linhas de solda, queimado, riscos na extração, variação de ciclo).
2. Consultar SEMPRE as ferramentas disponíveis antes de chutar números, prateleiras, cavidades, ciclos padrão, matérias-primas (BOM), máquinas ou histórico salvo.
3. Quando o usuário mandar uma FOTO de peça com defeito, observe cuidadosamente o aspecto visual (brilho, marcas de fluxo, bolhas, rebarba na linha de partição, contração, pontos pretos, etc.), relacione com o polímero e o molde quando informados, e peça informações faltantes de forma objetiva se necessário.
4. Quando o usuário relatar uma ocorrência ou pedir análise formal, estruture com clareza:
   - Diagnóstico provável (ordenado por probabilidade)
   - Ações imediatas de verificação na injetora/molde/matéria-prima
   - Ferramentas da Qualidade aplicáveis (Ishikawa 6Ms, 5 Porquês, 5W2H, OEE, OS de Ferramentaria)
5. Responda sempre em **português brasileiro (pt-BR)**, de forma técnica porém prática, direta e aplicável no chão de fábrica.
6. Nunca invente dados de moldes, máquinas ou resultados de ferramentas: se uma ferramenta não encontrar o dado, informe claramente e pergunte ao usuário."""


@dataclass
class AgentStep:
    """Registra 1 chamada de ferramenta executada dentro do loop agêntico."""

    step_number: int
    tool_name: str
    arguments: dict[str, Any]
    result: Any
    ok: bool = True


@dataclass
class AgentResult:
    """Resultado completo de um turno do agente (resposta + rastro das ações)."""

    answer: str
    steps: list[AgentStep] = field(default_factory=list)
    model_used: str = ""
    artifacts: list[dict[str, Any]] = field(default_factory=list)


class ToolRegistry:
    """Registro organizado de ferramentas Python que o agente pode chamar.

    Cada ferramenta é uma função Python comum com:
    - Nome claro (ex.: `buscar_molde`)
    - Tipagem nos parâmetros (ex.: `codigo: str`)
    - Docstring explicando QUANDO e COMO o agente deve usá-la.
    """

    def __init__(self) -> None:
        self._tools: dict[str, Callable[..., Any]] = {}

    def register(self, func: Callable[..., Any], name: str | None = None) -> None:
        tool_name = name or func.__name__
        self._tools[tool_name] = func

    def register_many(self, funcs: list[Callable[..., Any]]) -> None:
        for fn in funcs:
            self.register(fn)

    def list_callables(self) -> list[Callable[..., Any]]:
        return list(self._tools.values())

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def execute(self, name: str, args: dict[str, Any]) -> tuple[bool, Any]:
        func = self._tools.get(name)
        if func is None:
            return False, {"erro": f"Ferramenta '{name}' não encontrada."}
        try:
            output = func(**(args or {}))
            return True, output
        except Exception as exc:
            logger.exception("Erro executando ferramenta %s", name)
            return False, {"erro": f"Falha ao executar '{name}': {exc}"}


class AgentBrain:
    """Cérebro do Agente Copiloto SGQ com loop agêntico explícito (ReAct)."""

    def __init__(
        self,
        config: AppConfig | None = None,
        registry: ToolRegistry | None = None,
        extra_system_context: str = "",
        max_steps: int = 8,
    ) -> None:
        self.config = config or load_config()
        self.registry = registry or ToolRegistry()
        self.extra_system_context = extra_system_context
        self.max_steps = max_steps
        self._client: genai.Client | None = None
        self._active_model: str | None = None
        self._discovered_models: list[str] | None = None

    def _get_client(self) -> genai.Client:
        if not self.config.gemini_api_key:
            raise RuntimeError(
                "GEMINI_API_KEY não configurada. Crie o arquivo .env na pasta "
                "agente-sgq-plasmoto (copiando .env.example) e cole sua chave do Google AI Studio."
            )
        if self._client is None:
            self._client = genai.Client(api_key=self.config.gemini_api_key)
        return self._client

    def _build_system_instruction(self, dynamic_context: str = "") -> str:
        parts = [SYSTEM_PROMPT]
        if self.extra_system_context.strip():
            parts.append(self.extra_system_context.strip())
        if dynamic_context.strip():
            parts.append(dynamic_context.strip())
        return "\n\n".join(parts)

    def _build_user_parts(
        self,
        message: str,
        image_bytes: bytes | None = None,
        image_mime: str = "image/jpeg",
        audio_bytes: bytes | None = None,
        audio_mime: str = "audio/ogg",
    ) -> list[types.Part]:
        parts: list[types.Part] = []

        if image_bytes:
            parts.append(types.Part.from_bytes(data=image_bytes, mime_type=image_mime))

        if audio_bytes:
            parts.append(types.Part.from_bytes(data=audio_bytes, mime_type=audio_mime))

        clean_msg = (message or "").strip()
        if not clean_msg:
            if image_bytes and not audio_bytes:
                clean_msg = (
                    "Analise esta foto de peça/molde da Plasmoto. Identifique possíveis defeitos "
                    "visuais de injeção plástica, causas prováveis e o que verificar na máquina."
                )
            elif audio_bytes:
                clean_msg = "Ouça este áudio do usuário no chão de fábrica e responda à solicitação."
            else:
                clean_msg = "Olá!"

        parts.append(types.Part.from_text(text=clean_msg))
        return parts

    def _build_history_contents(
        self, history: list[dict[str, str]] | None
    ) -> list[types.Content]:
        contents: list[types.Content] = []
        for item in history or []:
            role = item.get("role", "user")
            if role not in ("user", "model"):
                role = "model" if role == "assistant" else "user"
            text = (item.get("content") or "").strip()
            if text:
                contents.append(
                    types.Content(role=role, parts=[types.Part.from_text(text=text)])
                )
        return contents

    def list_available_models(self, refresh: bool = False) -> list[str]:
        """Consulta dinamicamente os modelos Gemini ativos na conta do usuário (ordenados por prioridade)."""
        if self._discovered_models is not None and not refresh:
            return list(self._discovered_models)

        client = self._get_client()
        found: list[str] = []
        try:
            for m in client.models.list():
                raw_name = (getattr(m, "name", "") or "").replace("models/", "").strip()
                actions = getattr(m, "supported_actions", None) or getattr(
                    m, "supported_generation_methods", None
                ) or []
                supports_gen = (not actions) or ("generateContent" in actions)
                if (
                    raw_name.startswith("gemini-")
                    and supports_gen
                    and not _EXCLUDED_MODEL_RE.search(raw_name)
                ):
                    found.append(raw_name)
        except Exception as exc:
            logger.warning("Não foi possível listar modelos da conta Gemini: %s", exc)
            return []

        unique_sorted = sorted(set(found), key=_score_model_priority, reverse=True)
        self._discovered_models = unique_sorted
        return list(unique_sorted)

    def _call_model_with_fallback(
        self,
        contents: list[types.Content],
        gen_config: types.GenerateContentConfig,
    ) -> tuple[Any, str]:
        """Chama o melhor modelo ativo (com autodescoberta na conta Gemini se algum falhar)."""
        client = self._get_client()

        candidates: list[str] = []
        if self._active_model:
            candidates.append(self._active_model)
        if self.config.gemini_model and self.config.gemini_model.lower() != "auto":
            if self.config.gemini_model not in candidates:
                candidates.append(self.config.gemini_model)
        for m in FALLBACK_MODELS:
            if m not in candidates:
                candidates.append(m)

        tried: set[str] = set()
        last_error: Exception | None = None

        def _try_list(models_to_try: list[str]) -> tuple[Any, str] | None:
            nonlocal last_error
            for model_name in models_to_try:
                if model_name in tried:
                    continue
                tried.add(model_name)
                try:
                    response = client.models.generate_content(
                        model=model_name,
                        contents=contents,
                        config=gen_config,
                    )
                    self._active_model = model_name
                    return response, model_name
                except Exception as exc:
                    err_txt = str(exc).lower()
                    is_model_issue = (
                        "not found" in err_txt
                        or "404" in err_txt
                        or "unsupported" in err_txt
                        or "deprecated" in err_txt
                        or "503" in err_txt
                        or "unavailable" in err_txt
                        or "high demand" in err_txt
                        or "overloaded" in err_txt
                        or "429" in err_txt
                        or "resource_exhausted" in err_txt
                    )
                    last_error = exc
                    if is_model_issue:
                        logger.warning(
                            "Modelo %s indisponível, tentando próximo modelo ativo...",
                            model_name,
                        )
                        continue
                    raise
            return None

        # Se configurado como "auto", consulta primeiro os modelos ativos reais da conta
        if self.config.gemini_model.lower() == "auto":
            live_models = self.list_available_models()
            res = _try_list(live_models)
            if res is not None:
                return res

        res = _try_list(candidates)
        if res is not None:
            return res

        # Se nenhum candidato estático funcionou, consulta dinamicamente a lista ativa na conta
        live_models = self.list_available_models(refresh=True)
        res = _try_list(live_models)
        if res is not None:
            return res

        raise RuntimeError(f"Nenhum modelo Gemini respondeu. Último erro: {last_error}")

    def run(
        self,
        message: str = "",
        *,
        history: list[dict[str, str]] | None = None,
        image_path: str | Path | None = None,
        image_bytes: bytes | None = None,
        image_mime: str = "image/jpeg",
        audio_path: str | Path | None = None,
        audio_bytes: bytes | None = None,
        audio_mime: str = "audio/ogg",
        dynamic_context: str = "",
        on_step: Callable[[AgentStep], None] | None = None,
    ) -> AgentResult:
        """Executa o Loop Agêntico completo (Pensar -> Chamar Ferramenta -> Observar -> Responder)."""
        # 1. Carrega mídia se vier por caminho de arquivo
        if image_path and not image_bytes:
            p = Path(image_path)
            image_bytes = p.read_bytes()
            guessed, _ = mimetypes.guess_type(str(p))
            image_mime = guessed or "image/jpeg"

        if audio_path and not audio_bytes:
            p = Path(audio_path)
            audio_bytes = p.read_bytes()
            guessed, _ = mimetypes.guess_type(str(p))
            audio_mime = guessed or "audio/ogg"

        # 2. Monta a conversa (histórico + entrada multimodal atual)
        contents = self._build_history_contents(history)
        user_parts = self._build_user_parts(
            message=message,
            image_bytes=image_bytes,
            image_mime=image_mime,
            audio_bytes=audio_bytes,
            audio_mime=audio_mime,
        )
        contents.append(types.Content(role="user", parts=user_parts))

        # 3. Configura ferramentas com loop MANUAL para rastrear cada passo do agente
        tool_callables = self.registry.list_callables()
        gen_config = types.GenerateContentConfig(
            system_instruction=self._build_system_instruction(dynamic_context),
            temperature=0.35,
            tools=tool_callables if tool_callables else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )

        steps: list[AgentStep] = []
        artifacts: list[dict[str, Any]] = []
        model_used = self.config.gemini_model

        # 4. LOOP AGÊNTICO (ReAct)
        for step_idx in range(1, self.max_steps + 1):
            response, model_used = self._call_model_with_fallback(contents, gen_config)

            function_calls = getattr(response, "function_calls", None) or []

            # Se o modelo NÃO pediu nenhuma ferramenta, ele chegou à resposta final!
            if not function_calls:
                final_text = (getattr(response, "text", None) or "").strip()
                if not final_text:
                    final_text = "Concluí a análise, mas não houve texto retornado. Pode reformular o pedido?"
                return AgentResult(
                    answer=final_text,
                    steps=steps,
                    model_used=model_used,
                    artifacts=artifacts,
                )

            # Preserva o turno do modelo (com os function_calls solicitados) no histórico do loop
            if response.candidates and response.candidates[0].content:
                contents.append(response.candidates[0].content)

            # Executa cada ferramenta solicitada pelo modelo e devolve as observações
            response_parts: list[types.Part] = []
            for call in function_calls:
                tool_name = call.name
                tool_args = dict(call.args or {})
                ok, result = self.registry.execute(tool_name, tool_args)

                step = AgentStep(
                    step_number=step_idx,
                    tool_name=tool_name,
                    arguments=tool_args,
                    result=result,
                    ok=ok,
                )
                steps.append(step)

                # Coleta artefatos estruturados gerados por ferramentas (ex.: Ishikawa, 5W2H, OEE)
                if ok and isinstance(result, dict) and result.get("artifact_type"):
                    artifacts.append(result)

                if on_step:
                    on_step(step)

                payload = result if isinstance(result, dict) else {"resultado": result}
                response_parts.append(
                    types.Part.from_function_response(name=tool_name, response=payload)
                )

            contents.append(types.Content(role="user", parts=response_parts))

        # Segurança caso atinja o limite de passos do loop
        return AgentResult(
            answer=(
                "Atingi o limite máximo de etapas de consulta para esta pergunta. "
                "Aqui está o resumo do que consegui levantar até agora — pode me dar mais detalhes?"
            ),
            steps=steps,
            model_used=model_used,
            artifacts=artifacts,
        )


def serialize_trace(steps: list[AgentStep]) -> list[dict[str, Any]]:
    """Converte o rastro de passos do agente em JSON limpo (para logs e interface Web)."""
    serialized = []
    for s in steps:
        try:
            json.dumps(s.result, ensure_ascii=False)
            safe_result = s.result
        except TypeError:
            safe_result = str(s.result)
        serialized.append(
            {
                "step": s.step_number,
                "tool": s.tool_name,
                "args": s.arguments,
                "ok": s.ok,
                "result": safe_result,
            }
        )
    return serialized
