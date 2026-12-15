(() => {
  "use strict";

  const SESSION_ID = "web-principal";
  const $ = (id) => document.getElementById(id);

  let pendingImageBase64 = "";
  let pendingImageMime = "";
  let pendingAudioBase64 = "";
  let pendingAudioMime = "";
  let mediaRecorder = null;
  let audioChunks = [];
  let isSending = false;

  function showToast(text) {
    const el = $("toast");
    el.textContent = text;
    el.classList.remove("hidden");
    setTimeout(() => el.classList.add("hidden"), 3200);
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatMarkdownSimple(md) {
    let html = escapeHtml(md);
    html = html.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
    html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
    const lines = html.split("\n");
    let out = [];
    let inList = false;
    for (const line of lines) {
      const m = line.match(/^\s*[-*]\s+(.+)/);
      if (m) {
        if (!inList) { out.push("<ul>"); inList = true; }
        out.push(`<li>${m[1]}</li>`);
      } else {
        if (inList) { out.push("</ul>"); inList = false; }
        if (line.trim()) out.push(`<p>${line}</p>`);
      }
    }
    if (inList) out.push("</ul>");
    return out.join("");
  }

  // ---------------- NAVEGAÇÃO ENTRE ABAS ----------------
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      const tab = btn.dataset.tab;
      $(`tab-${tab}`).classList.add("active");
      if (tab === "machines") loadMachines();
      if (tab === "records") loadRecords();
    });
  });

  // ---------------- STATUS GERAL ----------------
  async function loadStatus() {
    try {
      const res = await fetch("/api/status");
      const st = await res.json();
      $("statusSubtitle").textContent = st.gemini_configurado
        ? "Agente Online • SGQ + Moldes"
        : "Configure a chave Gemini";
      $("modelChip").textContent = `Modelo: ${st.modelo_ativo || st.modelo_configurado}`;
      $("stMoldes").textContent = st.total_moldes_catalogo;
      $("stMachines").textContent = st.total_maquinas_catalogo;
      $("stBom").textContent = st.total_itens_bom;
      $("stTools").textContent = st.total_ferramentas;
      $("cfgModel").value = st.modelo_configurado || "gemini-3.8-flash";
      $("toolsChips").innerHTML = (st.ferramentas_registradas || [])
        .map((t) => `<span>${escapeHtml(t)}</span>`)
        .join("");
    } catch (err) {
      $("statusSubtitle").textContent = "Erro ao conectar";
    }
  }

  // ---------------- CHAT ----------------
  function renderMessage(m) {
    const feed = $("chatFeed");
    const div = document.createElement("div");
    div.className = `msg ${m.role === "user" ? "user" : "model"}`;

    const metaLeft = m.role === "user" ? "Você" : `Copiloto SGQ${m.model_used ? ` • ${m.model_used}` : ""}`;
    const metaRight = m.created_at ? m.created_at.slice(11, 16) : "";

    let mediaHtml = "";
    const imgUrl = m.media_url || (m.media_path && !m.media_path.startsWith("audio_") ? `/uploads/${m.media_path}` : "");
    if (imgUrl && m.role === "user") {
      mediaHtml = `<img class="msg-img" src="${escapeHtml(imgUrl)}" alt="Foto enviada" />`;
    }

    let traceHtml = "";
    if (m.trace && m.trace.length > 0) {
      const items = m.trace
        .map(
          (s) =>
            `<div class="trace-item">Passo ${s.step} • ${escapeHtml(s.tool)}(${escapeHtml(JSON.stringify(s.args))}) -> ${s.ok ? "OK" : "ERRO"}</div>`
        )
        .join("");
      traceHtml = `
        <details class="trace-box">
          <summary>🔧 Rastro do Agente (${m.trace.length} ferramenta${m.trace.length > 1 ? "s" : ""} usada${m.trace.length > 1 ? "s" : ""})</summary>
          ${items}
        </details>`;
    }

    div.innerHTML = `
      <div class="msg-meta"><span>${escapeHtml(metaLeft)}</span><span>${escapeHtml(metaRight)}</span></div>
      ${mediaHtml}
      <div class="msg-body">${formatMarkdownSimple(m.content)}</div>
      ${traceHtml}
    `;
    feed.appendChild(div);
    feed.scrollTop = feed.scrollHeight;
  }

  async function loadHistory() {
    const feed = $("chatFeed");
    feed.innerHTML = "";
    const res = await fetch(`/api/history?session_id=${encodeURIComponent(SESSION_ID)}&limit=40`);
    const data = await res.json();
    if (!data.messages || data.messages.length === 0) {
      renderMessage({
        role: "model",
        content:
          "Olá, Euler! Sou o **Copiloto SGQ Plasmoto**. Já carreguei seus **302 moldes**, **11 máquinas**, **933 itens de BOM**, a base técnica de injeção plástica e 14 ferramentas.\n- Pergunte sobre qualquer molde ou máquina\n- Envie **foto de uma peça com defeito** (ou cole com Ctrl+V)\n- Peça **OEE, Ishikawa 6Ms, 5 Porquês, 5W2H ou OS de Ferramentaria**",
      });
      return;
    }
    data.messages.forEach(renderMessage);
  }

  function clearAttachment() {
    pendingImageBase64 = "";
    pendingImageMime = "";
    pendingAudioBase64 = "";
    pendingAudioMime = "";
    $("fileInput").value = "";
    $("attachPreviewImg").classList.add("hidden");
    $("attachmentBar").classList.add("hidden");
  }

  function attachImageFile(file) {
    const reader = new FileReader();
    reader.onload = () => {
      pendingImageBase64 = reader.result;
      pendingImageMime = file.type || "image/jpeg";
      pendingAudioBase64 = "";
      $("attachPreviewImg").src = reader.result;
      $("attachPreviewImg").classList.remove("hidden");
      $("attachLabel").textContent = `Foto anexada: ${file.name || "imagem colada"}`;
      $("attachmentBar").classList.remove("hidden");
    };
    reader.readAsDataURL(file);
  }

  $("btnAttachPhoto").addEventListener("click", () => $("fileInput").click());
  $("fileInput").addEventListener("change", (e) => {
    if (e.target.files && e.target.files[0]) attachImageFile(e.target.files[0]);
  });
  $("btnRemoveAttach").addEventListener("click", clearAttachment);

  // Colar foto com Ctrl+V direto no campo de texto
  $("chatInput").addEventListener("paste", (e) => {
    const items = e.clipboardData?.items || [];
    for (const item of items) {
      if (item.type.startsWith("image/")) {
        const f = item.getAsFile();
        if (f) attachImageFile(f);
      }
    }
  });

  // Gravar áudio pelo microfone
  $("btnRecordAudio").addEventListener("click", async () => {
    const btn = $("btnRecordAudio");
    if (mediaRecorder && mediaRecorder.state === "recording") {
      mediaRecorder.stop();
      btn.classList.remove("recording");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      audioChunks = [];
      mediaRecorder = new MediaRecorder(stream);
      mediaRecorder.ondataavailable = (ev) => { if (ev.data.size > 0) audioChunks.push(ev.data); };
      mediaRecorder.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(audioChunks, { type: mediaRecorder.mimeType || "audio/webm" });
        const reader = new FileReader();
        reader.onload = () => {
          pendingAudioBase64 = reader.result;
          pendingAudioMime = blob.type || "audio/webm";
          $("attachPreviewImg").classList.add("hidden");
          $("attachLabel").textContent = "Áudio gravado pronto para enviar";
          $("attachmentBar").classList.remove("hidden");
        };
        reader.readAsDataURL(blob);
      };
      mediaRecorder.start();
      btn.classList.add("recording");
      showToast("Gravando áudio... clique no microfone novamente para parar.");
    } catch (err) {
      showToast("Não foi possível acessar o microfone.");
    }
  });

  // Sugestões rápidas
  document.querySelectorAll(".chip-prompt").forEach((chip) => {
    chip.addEventListener("click", () => {
      $("chatInput").value = chip.dataset.prompt;
      $("chatInput").focus();
    });
  });

  $("chatInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      $("chatForm").requestSubmit();
    }
  });

  $("chatForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (isSending) return;
    const message = $("chatInput").value.trim();
    if (!message && !pendingImageBase64 && !pendingAudioBase64) return;

    isSending = true;
    $("btnSend").disabled = true;
    $("btnSend").textContent = "Pensando...";

    const imgPreview = pendingImageBase64;
    renderMessage({
      role: "user",
      content: message || (pendingImageBase64 ? "[Foto enviada]" : "[Áudio enviado]"),
      media_url: imgPreview,
    });

    const payload = {
      session_id: SESSION_ID,
      message,
      image_base64: pendingImageBase64,
      image_mime: pendingImageMime,
      audio_base64: pendingAudioBase64,
      audio_mime: pendingAudioMime,
    };

    $("chatInput").value = "";
    clearAttachment();

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!data.ok) {
        renderMessage({ role: "model", content: `**Erro:** ${data.erro || "Falha ao processar."}` });
      } else {
        renderMessage({
          role: "model",
          content: data.answer,
          trace: data.trace || [],
          model_used: data.model_used,
        });
        if (data.model_used) $("modelChip").textContent = `Modelo: ${data.model_used}`;
      }
    } catch (err) {
      renderMessage({ role: "model", content: `**Erro de conexão:** ${err.message}` });
    } finally {
      isSending = false;
      $("btnSend").disabled = false;
      $("btnSend").textContent = "Enviar";
    }
  });

  $("btnClearChat").addEventListener("click", async () => {
    await fetch("/api/history/clear", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: SESSION_ID }),
    });
    loadHistory();
    showToast("Histórico do chat limpo.");
  });

  // ---------------- MÁQUINAS ----------------
  function badgeClass(status) {
    const s = String(status || "").toUpperCase();
    if (s === "EM_PRODUCAO" || s === "LIBERADA" || s === "CONFORME") return "st-prod";
    if (s.includes("SETUP") || s.includes("AGUARDANDO") || s.includes("REGULAGEM")) return "st-setup";
    if (s.includes("PARADA") || s.includes("BLOQUE")) return "st-stop";
    return "st-idle";
  }

  async function loadMachines() {
    const grid = $("machinesGrid");
    grid.innerHTML = "<p class='muted'>Carregando máquinas e sincronizando com o Portal SGQ...</p>";
    try {
      const res = await fetch("/api/machines");
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (data.portal_sync && data.portal_sync.ok) {
        $("machinesSyncSubtitle").textContent = `Nuvem Portal SGQ conectada (${data.portal_sync.source} • ${data.portal_sync.synced_at || "agora"})`;
      }
      grid.innerHTML = "";
      (data.machines || []).forEach((m) => {
        const card = document.createElement("div");
        card.className = "machine-card";
        const prodVal = m.prod_portal || m.hoje.pecas_boas || 0;
        const refVal = m.refugo_portal || m.hoje.refugo_qty || 0;
        const parVal = m.paradas_portal_min || m.hoje.parada_min || 0;
        const pecaLabel = m.codigo_peca
          ? `${escapeHtml(m.codigo_peca)}${m.peca ? ` — ${escapeHtml(m.peca)}` : ""}`
          : escapeHtml(m.peca || "Sem peça apontada");

        card.innerHTML = `
          <div class="machine-top">
            <strong>Máquina ${String(m.machine_num).padStart(2, "0")} • ${escapeHtml(m.shortName)}</strong>
            <span class="status-badge ${badgeClass(m.status)}">${escapeHtml(m.portal_status_label || m.status)}</span>
          </div>
          <div class="machine-meta">
            ${m.op ? `<div><strong>OP:</strong> ${escapeHtml(m.op)} ${m.molde ? `• <strong>Molde:</strong> ${escapeHtml(m.molde)}` : ""}</div>` : `<div><strong>Molde:</strong> ${escapeHtml(m.molde || "Nenhum")}</div>`}
            <div><strong>Peça:</strong> ${pecaLabel}</div>
            <div><strong>Produção:</strong> ${prodVal}${m.meta ? ` / ${m.meta}` : ""} pçs | <strong>Refugo:</strong> ${refVal} | <strong>Paradas:</strong> ${parVal} min</div>
            ${m.operador ? `<div><strong>Operador:</strong> ${escapeHtml(m.operador)} ${m.updated_at ? `(${escapeHtml(m.updated_at)})` : ""}</div>` : ""}
            ${m.materia_prima ? `<div><strong>MP:</strong> ${escapeHtml(m.materia_prima)}</div>` : ""}
          </div>
          <button class="btn-outline small">✏️ Atualizar / Apontar</button>
        `;
        card.querySelector("button").addEventListener("click", () => openMachineModal(m));
        grid.appendChild(card);
      });
    } catch (err) {
      grid.innerHTML = `<p class='muted'>Erro ao carregar máquinas (${escapeHtml(err.message)}). Clique em <strong>↻ Atualizar</strong> ou recarregue a página (F5).</p>`;
    }
  }

  $("btnCloudSyncMachines").addEventListener("click", async () => {
    showToast("Sincronizando dados ao vivo do Portal SGQ...");
    try {
      const res = await fetch("/api/portal/cloud-sync", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const data = await res.json();
      if (data.ok) {
        showToast(`Portal SGQ sincronizado! (${data.machines_count} máquinas via ${data.source})`);
        loadMachines();
      } else {
        showToast(`Aviso: ${data.erro || "não foi possível conectar ao Portal agora."}`);
      }
    } catch (err) {
      showToast(`Erro ao sincronizar: ${err.message}`);
    }
  });

  function openMachineModal(m) {
    $("modalMachineTitle").textContent = `Máquina ${String(m.machine_num).padStart(2, "0")} • ${m.shortName}`;
    $("mNum").value = m.machine_num;
    $("mMolde").value = m.molde || "";
    $("mStatus").value = m.status === "AGUARDANDO_REGISTRO" ? "EM_PRODUCAO" : m.status;
    $("mCiclo").value = m.ciclo_real || "";
    $("mOperador").value = m.operador || "";
    $("mBoas").value = 0;
    $("mRefugo").value = 0;
    $("mParada").value = 0;
    $("mDefeito").value = "";
    $("machineModal").classList.remove("hidden");
  }

  $("btnCloseMachineModal").addEventListener("click", () => $("machineModal").classList.add("hidden"));
  $("btnRefreshMachines").addEventListener("click", loadMachines);

  $("machineForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const body = {
      machine_num: Number($("mNum").value),
      molde: $("mMolde").value.trim(),
      status: $("mStatus").value,
      ciclo_real: Number($("mCiclo").value || 0),
      operador: $("mOperador").value.trim(),
      pecas_boas: Number($("mBoas").value || 0),
      refugo_qty: Number($("mRefugo").value || 0),
      parada_min: Number($("mParada").value || 0),
      defeito: $("mDefeito").value.trim(),
      observacao: $("mDefeito").value.trim(),
    };
    const res = await fetch("/api/machines/update", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await res.json();
    if (data.ok) {
      $("machineModal").classList.add("hidden");
      showToast("Máquina atualizada na memória do agente!");
      loadMachines();
    } else {
      showToast(`Erro: ${data.erro}`);
    }
  });

  // ---------------- RELATÓRIOS SGQ ----------------
  async function loadRecords() {
    const type = $("recordTypeFilter").value;
    const url = type ? `/api/records?type=${encodeURIComponent(type)}` : "/api/records";
    const res = await fetch(url);
    const data = await res.json();
    const list = $("recordsList");
    list.innerHTML = "";
    if (!data.records || data.records.length === 0) {
      list.innerHTML = "<p class='muted'>Nenhum relatório gerado ainda. Peça no chat para o agente calcular um OEE ou montar um Ishikawa / 5W2H!</p>";
      return;
    }
    data.records.forEach((r) => {
      const card = document.createElement("div");
      card.className = "record-card";
      card.innerHTML = `
        <div class="record-head">
          <div>
            <span class="record-tag">${escapeHtml(r.record_type)}</span>
            <strong style="margin-left:8px">${escapeHtml(r.title)}</strong>
          </div>
          <span class="muted small-txt">${escapeHtml(r.created_at)}</span>
        </div>
        <pre class="record-pre">${escapeHtml(JSON.stringify(r.payload, null, 2))}</pre>
      `;
      list.appendChild(card);
    });
  }
  $("recordTypeFilter").addEventListener("change", loadRecords);

  // ---------------- CONFIGURAÇÕES & SYNC ----------------
  $("settingsForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = {
      gemini_model: $("cfgModel").value.trim(),
      gemini_api_key: $("cfgGeminiKey").value.trim(),
      telegram_bot_token: $("cfgTelegramToken").value.trim(),
      telegram_allowed_users: $("cfgTelegramUsers").value.trim(),
    };
    const res = await fetch("/api/settings", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.ok) {
      $("cfgGeminiKey").value = "";
      $("cfgTelegramToken").value = "";
      showToast("Configurações salvas no .env!");
      loadStatus();
    } else {
      showToast(`Erro: ${data.erro}`);
    }
  });

  $("btnSyncPortal").addEventListener("click", async () => {
    const file = $("portalSyncFile").files[0];
    if (!file) { showToast("Selecione o arquivo .json exportado do Portal SGQ primeiro."); return; }
    try {
      const text = await file.text();
      const json = JSON.parse(text);
      const res = await fetch("/api/portal/sync", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(json),
      });
      const data = await res.json();
      if (data.ok) {
        showToast(`Sincronizado! ${data.maquinas_sincronizadas} máquinas atualizadas.`);
        loadStatus();
      } else {
        showToast(`Erro: ${data.erro}`);
      }
    } catch (err) {
      showToast(`Arquivo JSON inválido: ${err.message}`);
    }
  });

  $("btnReloadSources").addEventListener("click", async () => {
    const res = await fetch("/api/reload", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
    const data = await res.json();
    if (data.ok) {
      showToast("Catálogo de moldes, base técnica e aulas do AulaIA recarregados!");
      loadStatus();
    }
  });

  // Inicialização
  loadStatus();
  loadHistory();
})();
