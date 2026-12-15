# Deploy 24h na Nuvem (Grátis) — Render.com + Bot do Telegram

Com este passo a passo, tanto o **Bot do Telegram (`@Eulersqc_bot`)** quanto a **Interface Web** (protegida por senha) passam a rodar **24 horas por dia na nuvem**, mesmo com o seu computador de casa desligado.

> **Importante:** Assim que o servidor da nuvem ficar online, **feche o agente rodando no seu PC** (o Telegram só permite 1 servidor escutando o mesmo token de bot por vez).

---

## Passo 1 — Subir a pasta para um repositório PRIVADO no GitHub
1. Acesse [github.com/new](https://github.com/new).
2. Nome do repositório: `agente-sgq-plasmoto`
3. Marque **Private** (Privado — para proteger o catálogo da Plasmoto!).
4. Clique em **Create repository**.
5. Envie os arquivos da pasta `D:\Google Antigravity\agente-sgq-plasmoto` (o `.gitignore` já impede de subir `.env` e chaves secretas!).

---

## Passo 2 — Criar o serviço grátis no Render.com
1. Acesse [dashboard.render.com](https://dashboard.render.com) e entre com sua conta do **GitHub**.
2. Clique em **New + → Blueprint** (ou **Web Service**).
3. Conecte o repositório privado **`agente-sgq-plasmoto`**.
4. O Render vai detectar automaticamente o arquivo **`render.yaml`** (plano **Free**, build `pip install -r requirements.txt`, start `python -u run_all.py --no-browser`).
5. Preencha as **Environment Variables** (variáveis de ambiente) pedidas pelo Render:
   - `GEMINI_API_KEY` → sua chave da API do Gemini
   - `TELEGRAM_BOT_TOKEN` → o token do `@Eulersqc_bot` (gerado no `@BotFather`)
   - `TELEGRAM_ALLOWED_USERS` → seu ID numérico do Telegram *(apareceu no `/start`)* para travar o bot só para você
   - `WEB_ACCESS_PASSWORD` → crie uma senha forte para proteger a Interface Web na internet
   - `GEMINI_MODEL` → `gemini-3.8-flash` (já preenchido)
   - `PORTAL_SHEET_ID` → `10DThjOm7E27Wts6kgSdUhC9qyJdHrfy1c2OQGWU8SsA` (já preenchido)
6. Clique em **Deploy / Apply**. Em cerca de 2 minutos você verá nos logs do Render:
   `[Telegram] Bot online como @Eulersqc_bot!`

---

## Passo 3 — Manter acordado 24 horas (plano Free sem dormir)
No plano gratuito do Render, o servidor hiberna após 15 minutos sem acesso HTTP. Para mantê-lo acordado 24/7 **de graça**:
1. Crie uma conta gratuita em [uptimerobot.com](https://uptimerobot.com) (ou [cron-job.org](https://cron-job.org)).
2. Clique em **Add New Monitor** → tipo **HTTP(s)**.
3. Coloque a URL do seu Render terminando em `/health`:
   `https://agente-sgq-plasmoto.onrender.com/health` *(substitua pelo link real que o Render gerar)*
4. Intervalo: **5 minutes**.
5. Salve! Pronto — o monitor mantém o servidor ativo 24h por dia e o seu `@Eulersqc_bot` responde do celular a qualquer hora com o PC desligado!
