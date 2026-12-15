"use strict";

const $ = (sel) => document.querySelector(sel);
const STATUS_LABEL = {
  VALID: "Em dia",
  EXPIRING_SOON: "Vencendo em breve",
  EXPIRED: "Vencido",
  INVALID: "Inválido",
  NO_CERTIFICATE: "Sem certificado",
};
const ACTION_LABEL = {
  EMIT_INVOICE: "Emitir NF-e",
  CONSULT_FISCAL: "Consulta fiscal",
  BASIC_REPORT: "Relatório básico",
  UPLOAD_CERTIFICATE: "Upload de certificado",
  CREATE_CLIENT: "Cadastro de cliente",
};

let clients = [];
let uploadClientId = null;

// ------------------------------------------------------------------ utilitários
function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
}

function fmtDate(iso, withTime = false) {
  if (!iso) return "—";
  const d = new Date(iso);
  return withTime
    ? d.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "short" })
    : d.toLocaleDateString("pt-BR");
}

function daysText(days, status) {
  if (days === null || days === undefined) return "";
  if (status === "EXPIRED") return days === 0 ? "venceu hoje" : `venceu há ${Math.abs(days)} dia(s)`;
  if (days === 1) return "vence amanhã";
  return `vence em ${days} dias`;
}

function toast(message, isError = false) {
  const el = $("#toast");
  el.textContent = message;
  el.classList.toggle("error", isError);
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => el.classList.remove("show"), 3800);
}

async function api(path, options = {}) {
  const res = await fetch(path, options);
  let body = null;
  try { body = await res.json(); } catch (_) { body = null; }
  return { ok: res.ok, status: res.status, body };
}

function errorMessage(body) {
  if (!body) return "Erro inesperado.";
  const d = body.detail ?? body;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((e) => (e.msg || "").replace(/^Value error, /, "")).join(" ");
  return d.message || JSON.stringify(d);
}

// ------------------------------------------------------------------ carregamento
async function loadAll() {
  await Promise.all([loadSummary(), loadClients(), loadAlerts(), loadAudit(), loadInfo()]);
}

async function loadSummary() {
  const { body } = await api("/api/summary");
  if (!body) return;
  $("#sumValid").textContent = body.VALID;
  $("#sumSoon").textContent = body.EXPIRING_SOON;
  $("#sumExpired").textContent = body.EXPIRED + (body.INVALID || 0);
  $("#sumNone").textContent = body.NO_CERTIFICATE;
}

async function loadClients() {
  const { body } = await api("/api/clients");
  clients = body || [];
  const tbody = $("#clientsBody");
  if (!clients.length) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted">Nenhum cliente cadastrado.</td></tr>`;
    return;
  }
  tbody.innerHTML = clients.map((c) => {
    const cert = c.certificate;
    const validity = cert
      ? `${fmtDate(cert.valid_to)}<span class="days">${daysText(c.days_remaining, c.status)}</span>`
      : `<span class="muted">—</span>`;
    const lock = c.fiscal_operations_blocked
      ? `<span class="lock-on">🔒 Bloqueadas</span>`
      : `<span class="lock-off">✅ Liberadas</span>`;
    return `
      <tr>
        <td><span class="client-name">${esc(c.name)}</span><span class="days">${esc(c.email || "")}</span></td>
        <td><code>${esc(c.cnpj_formatted)}</code></td>
        <td><span class="badge b-${c.status}">${STATUS_LABEL[c.status] || c.status}</span></td>
        <td>${validity}</td>
        <td>${lock}</td>
        <td>
          <div class="actions">
            <button class="btn btn-sm btn-primary" data-op="emit-invoice" data-id="${c.id}">Testar Emitir NF-e</button>
            <button class="btn btn-sm btn-ghost" data-op="consult-fiscal" data-id="${c.id}" title="Também exige certificado">Consulta fiscal</button>
            <button class="btn btn-sm btn-ghost" data-op="basic-report" data-id="${c.id}" title="Função básica: sempre liberada">Relatório</button>
            <button class="btn btn-sm ${c.fiscal_operations_blocked ? "btn-danger-outline" : "btn-ghost"}" data-renew="${c.id}">Renovar Certificado</button>
          </div>
        </td>
      </tr>`;
  }).join("");
}

async function loadAlerts() {
  const { body } = await api("/api/alerts?limit=50");
  const list = body || [];
  $("#alertsCount").textContent = list.length ? `${list.length} recente(s)` : "";
  $("#alertsList").innerHTML = list.length
    ? list.map((a) => `
      <li>
        <div class="meta">
          <span class="tag tag-${a.alert_type}">${a.alert_type}</span>
          <span class="small muted">${fmtDate(a.sent_at, true)} · ${esc(a.channel)}</span>
        </div>
        ${esc(a.message)}
      </li>`).join("")
    : `<li class="muted">Nenhum alerta ainda.</li>`;
}

async function loadAudit() {
  const { body } = await api("/api/audit?limit=50");
  const list = body || [];
  $("#auditList").innerHTML = list.length
    ? list.map((e) => `
      <li>
        <div class="meta">
          <span class="tag ${e.allowed ? "tag-allow" : "tag-deny"}">${e.allowed ? "LIBERADO" : "BLOQUEADO"}</span>
          <strong>${esc(ACTION_LABEL[e.action] || e.action)}</strong>
          <span class="small muted">${esc(e.client_name || "")} · ${fmtDate(e.created_at, true)}</span>
        </div>
        ${esc(e.reason)}
      </li>`).join("")
    : `<li class="muted">Nenhum evento ainda.</li>`;
}

async function loadInfo() {
  const { body } = await api("/api/info");
  if (!body) return;
  $("#samplePwd").textContent = body.sample_password;
  $("#sampleDir").textContent = body.sample_certs_dir;
  $("#samplesList").innerHTML = body.sample_certs.map((s) => `
    <li><a href="/api/sample-certs/${encodeURIComponent(s.file)}" download>${esc(s.file)}</a>
    <span class="muted">${esc(s.use)}</span></li>`).join("");
  const lc = body.last_check;
  const every = Math.round(body.check_interval_seconds / 60);
  $("#lastCheck").textContent = lc.ran_at
    ? `Última verificação: ${fmtDate(lc.ran_at, true)} (${lc.trigger}) · automática a cada ${every} min`
    : "Última verificação: —";
}

// ------------------------------------------------------------------ ações
async function runOperation(op, clientId, button) {
  button.disabled = true;
  const res = await api(`/api/operations/${op}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ client_id: Number(clientId), amount: 1500.0, description: "Teste pela interface" }),
  });
  button.disabled = false;
  showResult(res, clientId);
  loadAudit();
}

function showResult(res, clientId) {
  const banner = $("#resultBanner");
  const body = res.body || {};
  const renewBtn = $("#resultRenew");
  renewBtn.hidden = true;
  if (res.ok) {
    banner.className = body.warning ? "banner warn" : "banner ok";
    banner.textContent = body.warning ? "✅ Liberado (com aviso)" : "✅ Operação liberada";
    $("#resultText").textContent = [body.message, body.warning].filter(Boolean).join(" ");
  } else if (res.status === 423) {
    banner.className = "banner bad";
    banner.textContent = `🔒 Bloqueio cirúrgico — ${body.code}`;
    $("#resultText").textContent = `${body.message} ${body.how_to_fix || ""}`;
    renewBtn.hidden = false;
    renewBtn.onclick = () => { $("#resultDialog").close(); openUpload(clientId); };
  } else {
    banner.className = "banner bad";
    banner.textContent = `Erro ${res.status}`;
    $("#resultText").textContent = errorMessage(body);
  }
  $("#resultHttp").textContent = `HTTP ${res.status}`;
  $("#resultJson").textContent = JSON.stringify(body, null, 2);
  $("#resultDialog").showModal();
}

function openUpload(clientId) {
  const c = clients.find((x) => x.id === Number(clientId));
  uploadClientId = Number(clientId);
  $("#uploadClientInfo").textContent = c ? `${c.name} — CNPJ ${c.cnpj_formatted}` : "";
  $("#uploadFile").value = "";
  $("#uploadDialog").showModal();
}

async function submitUpload(ev) {
  ev.preventDefault();
  const file = $("#uploadFile").files[0];
  if (!file) { toast("Selecione o arquivo .pfx/.p12.", true); return; }
  const fd = new FormData();
  fd.append("client_id", uploadClientId);
  fd.append("password", $("#uploadPassword").value);
  fd.append("file", file);
  const btn = $("#uploadSubmit");
  btn.disabled = true;
  const res = await api("/api/certificates/upload", { method: "POST", body: fd });
  btn.disabled = false;
  if (res.ok) {
    $("#uploadDialog").close();
    const c = res.body.client;
    toast(`Certificado aceito: ${STATUS_LABEL[c.status]} · ${daysText(c.days_remaining, c.status)}`);
  } else {
    toast(errorMessage(res.body), true);
  }
  loadAll();
}

async function submitClient(ev) {
  ev.preventDefault();
  const payload = {
    name: $("#cName").value,
    cnpj: $("#cCnpj").value,
    email: $("#cEmail").value || null,
    phone: $("#cPhone").value || null,
  };
  const res = await api("/api/clients", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (res.ok) {
    $("#clientDialog").close();
    $("#clientForm").reset();
    toast("Cliente cadastrado.");
    loadAll();
  } else {
    toast(errorMessage(res.body), true);
  }
}

async function forceCheck() {
  const btn = $("#btnForceCheck");
  btn.disabled = true;
  const res = await api("/api/jobs/run-daily-check", { method: "POST" });
  btn.disabled = false;
  if (res.ok) {
    const n = res.body.alerts_created;
    toast(n ? `${n} alerta(s) novo(s) disparado(s).` : "Verificação concluída: nenhum alerta novo (sem duplicidade no dia).");
  } else {
    toast("Falha ao executar a verificação.", true);
  }
  loadAll();
}

// ------------------------------------------------------------------ eventos
document.addEventListener("click", (ev) => {
  const t = ev.target;
  if (t.matches("[data-op]")) runOperation(t.dataset.op, t.dataset.id, t);
  else if (t.matches("[data-renew]")) openUpload(t.dataset.renew);
  else if (t.matches("[data-close]")) t.closest("dialog").close();
});
$("#btnForceCheck").addEventListener("click", forceCheck);
$("#btnNewClient").addEventListener("click", () => $("#clientDialog").showModal());
$("#uploadForm").addEventListener("submit", submitUpload);
$("#clientForm").addEventListener("submit", submitClient);

loadAll();
setInterval(loadAll, 30000);
