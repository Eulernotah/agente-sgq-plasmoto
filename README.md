# Agente Copiloto SGQ • Plasmoto

Agente de IA industrial construído **passo a passo** em Python + Google Gemini API, integrado ao ecossistema real da Plasmoto (**Gestão de Moldes & Ferramentaria**, **Portal SGQ / Central da Qualidade** e **AulaIA • Plasmoto**), acessível tanto por **Interface Web local no PC** quanto por **Bot no Telegram** (compartilhando o mesmo cérebro e a mesma memória).

---

## Arquitetura em 5 Blocos (Guia de Aprendizado)

```text
  [ Interface Web Local (PC) ]        [ Bot no Telegram (Celular) ]
                 \                              /
                  \--- Texto, Foto e Áudio ----/
                                |
                                v
               +--------------------------------+
               |  BLOCO 1: Cérebro (brain.py)   |
               |  Loop Agêntico (ReAct):        |
               |  Pensar -> Agir -> Observar    |
               +--------------------------------+
                  /            |              \
                 v             v               v
      +--------------+  +--------------+  +------------------+
      |   BLOCO 2    |  |   BLOCO 2    |  |     BLOCO 3      |
      | Base Técnica |  |   Memória    |  |   Ferramentas    |
      | (Injeção +   |  |   SQLite     |  | (Moldes, BOM,    |
      |   AulaIA)    |  | (Histórico)  |  |  OEE, Ishikawa,  |
      |              |  |              |  |  5 Porquês/5W2H) |
      +--------------+  +--------------+  +------------------+
```

### Status da construção guiada
- [x] **Bloco 0:** Estrutura do projeto e mapeamento real dos dados (`INITIAL_MOLDES`, `INITIAL_MACHINES`, `BASE_BOM`, `Central da Qualidade` e `AulaIA`).
- [x] **Bloco 1:** O Cérebro do Agente (`src/brain.py`) — Loop agêntico explícito, registro de ferramentas e entrada multimodal (texto, foto da peça e áudio).
- [x] **Bloco 2:** Base Técnica de Injeção Plástica (RAG leve) + leitor das aulas do `AulaIA` + Memória persistente em SQLite.
- [x] **Bloco 3:** Ferramentas reais integradas ao SGQ, Moldes, BOM, OEE e gerador de Ishikawa / 5 Porquês / 5W2H / OS.
- [x] **Bloco 4:** Interface Web local no navegador (chat + envio de foto + cards interativos + exportação compatível com a Central da Qualidade).
- [x] **Bloco 5:** Bot no Telegram conectado ao mesmo cérebro (texto, áudio de voz e foto direto do chão de fábrica).

---

## Configuração rápida

1. Copie `.env.example` para `.env` e preencha sua `GEMINI_API_KEY` (se você já configurou no `assistente-voz-pc/.env`, o sistema também consegue detectá-la automaticamente).
2. Instale as dependências (ou use o ambiente Python já existente):
   ```powershell
   pip install -r requirements.txt
   ```
3. Teste o **Bloco 1** no terminal:
   ```powershell
   python testar_bloco1.py
   ```
