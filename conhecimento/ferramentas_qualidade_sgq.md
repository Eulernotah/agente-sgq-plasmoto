# Ferramentas da Qualidade e Indicadores — SGQ Plasmoto

## OEE (Overall Equipment Effectiveness) na Injeção Plástica
**Fórmula:** `OEE = Disponibilidade × Performance × Qualidade`
- **Disponibilidade** = `(Tempo Disponível - Tempo de Paradas) / Tempo Disponível`
  - Paradas incluem setup/troca de molde, ajuste de regulagem, manutenção corretiva, falta de matéria-prima, falta de operador.
- **Performance** = `(Peças Totais Produzidas × Tempo de Ciclo Padrão) / (Tempo Operando × Cavidades)`
  - Se o ciclo real subir (ex.: padrão 35s rodando a 42s) ou cavidades estiverem bloqueadas, a Performance cai diretamente!
- **Qualidade** = `Peças Boas / (Peças Boas + Refugo)`
- **Referências práticas:**
  - `>= 85%`: Classe Mundial (excelente).
  - `70% a 84%`: Bom / competitivo, com espaço de melhoria em setup ou ciclo.
  - `< 70%`: Alerta — investigar qual dos 3 pilares (D, P ou Q) está puxando o índice para baixo.

## Diagrama de Ishikawa (Espinha de Peixe — 6Ms)
Sempre distribuir as causas potenciais nos 6Ms usados na Central da Qualidade da Plasmoto:
1. **Máquina (Injetora):** fechamento, pressão, recalque, rosca, bico, termopar, resistência, cilindro.
2. **Método / Molde:** ficha técnica, saídas de gás, refrigeração, setup, sequência de cor, cavidade, extração.
3. **Matéria-Prima:** secagem/umidade, MFI/fluidez, percentual de moído, contaminação, masterbatch/pigmento.
4. **Mão de Obra:** regulagem fora do padrão, conferência de funil/estufa, manuseio e embalagem a quente.
5. **Medição:** balança, paquímetro, pirômetro, manômetro, inspeção de primeira peça e frequência de ronda.
6. **Meio Ambiente:** poeira, óleo, corrente de ar no bico/molde, temperatura ambiente, layout de ponte rolante.

## 5 Porquês (Causa Raiz)
- Não parar no sintoma ("operador mexeu na máquina" não é causa raiz!).
- Aprofundar perguntando "Por quê?" até chegar em uma falha de **processo, padrão, manutenção preventiva ou treinamento** que, se eliminada, impede o defeito de voltar.

## Plano de Ação 5W2H
Toda causa raiz deve gerar pelo menos 1 ação concreta com os 7 campos preenchidos:
- **What (O quê):** ação específica e verificável.
- **Why (Por quê):** impacto esperado na qualidade/produtividade.
- **Where (Onde):** máquina, molde ou setor (Injeção, Ferramentaria, Qualidade, Estufa).
- **Who (Quem):** responsável claro.
- **When (Quando):** prazo real (data).
- **How (Como):** método prático de execução.
- **How Much (Quanto):** custo estimado (ou "Sem custo adicional").

## CEP (Controle Estatístico de Processo) — Cp e Cpk
- **Cp:** mede a capacidade potencial do processo (largura da tolerância vs. variação natural `6σ`).
- **Cpk:** mede a capacidade real considerando se o processo está centralizado no alvo.
- `Cpk >= 1,33`: processo capaz e estável.
- `1,00 <= Cpk < 1,33`: processo no limite — monitorar de perto e centralizar média.
- `Cpk < 1,00`: processo incapaz — há risco alto de produzir peças fora de especificação.

## Setup Rápido (SMED) em Injetoras
- **Setup Interno:** só pode ser feito com a injetora parada (retirar molde antigo, montar novo, ligar água/hidráulico, primeiras injeções).
- **Setup Externo:** deve ser feito ANTES de parar a máquina (secar matéria-prima na estufa, separar molde na prateleira, conferir presilhas/engates, puxar ficha técnica/receita do CLP).
- Meta prática: converter o máximo de tarefas internas em externas para derrubar paradas de setup.
