const state = {
  dashboard: null,
  opportunities: [],
  trades: [],
  scenarios: [],
  sortKey: "net_return_pct",
  sortDirection: -1,
  activeView: "screener",
  refreshTimer: null,
};

const viewMeta = {
  screener: ["Screener CI / T+1", "Vender CI al BID · Comprar T+1 al OFFER"],
  opportunities: ["Oportunidades", "Episodios únicos, sin duplicar cada actualización"],
  paper: ["Paper trading", "Ejecución conservadora por escenario"],
  statistics: ["Estadísticas", "Evidencia acumulada y sensibilidad"],
  watchlists: ["Watchlists", "Instrumentos, factores y tenencias iniciales"],
  settings: ["Configuración", "Costos, capital, frescura y ejecución"],
  connection: ["Conexión IOL", "Autenticación y market data en tiempo real"],
};

const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function number(value, digits = 2) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  return new Intl.NumberFormat("es-AR", { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(parsed);
}

function money(value, digits = 2) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return "—";
  return new Intl.NumberFormat("es-AR", { style: "currency", currency: "ARS", minimumFractionDigits: digits, maximumFractionDigits: digits }).format(parsed);
}

function percent(value) { return `${number(value)}%`; }
function localTime(value, withDate = false) {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("es-AR", {
    timeZone: "America/Argentina/Buenos_Aires",
    year: withDate ? "2-digit" : undefined,
    month: withDate ? "2-digit" : undefined,
    day: withDate ? "2-digit" : undefined,
    hour: "2-digit", minute: "2-digit", second: "2-digit",
  }).format(date);
}

function reasonLabel(reason) {
  const labels = {
    ELIGIBLE: "Rentable", BELOW_THRESHOLD: "Bajo umbral", STALE_QUOTES: "Desactualizada",
    TIMESTAMP_GAP: "Desfase temporal", MISSING_EXECUTABLE_PRICE: "Sin punta ejecutable",
    WAITING_FOR_BOTH_TERMS: "Esperando puntas", NO_OPERABLE_QUANTITY: "Sin cantidad",
    CURRENCY_MISMATCH: "Moneda distinta", PRICE_FACTOR_MISMATCH: "Factor distinto",
    VISIBLE_LIQUIDITY_CONSUMED: "Liquidez consumida", INSUFFICIENT_HOLDINGS: "Sin tenencia",
    INSUFFICIENT_CAPITAL: "Sin capital", ENGINE_STOPPED: "Motor detenido",
  };
  return labels[reason] || String(reason || "—").replaceAll("_", " ");
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  if (!response.ok) {
    let detail = `${response.status} ${response.statusText}`;
    try { detail = (await response.json()).detail || detail; } catch (_) { /* noop */ }
    throw new Error(detail);
  }
  if (response.status === 204) return null;
  return response.json();
}

function setNotice(message = "", tone = "warn") {
  const node = $("#notice");
  node.textContent = message || "Estado operativo disponible";
  node.dataset.tone = tone;
}

function setView(name) {
  state.activeView = name;
  $$(".nav-item").forEach(button => button.classList.toggle("is-active", button.dataset.view === name));
  $$(".view").forEach(view => view.classList.toggle("is-active", view.id === `view-${name}`));
  const [title, subtitle] = viewMeta[name];
  $("#viewTitle").textContent = title;
  $("#viewSubtitle").textContent = subtitle;
  location.hash = name;
  setNavigation(false);
  if (["opportunities", "paper", "statistics"].includes(name)) loadHistory();
}

function renderStatus(data) {
  const engine = data.engine || {};
  const settings = data.settings || {};
  const stats = data.stats || {};
  const source = settings.data_source || "synthetic";
  const live = source === "iol";
  const badge = $("#sourceBadge");
  badge.textContent = live ? "IOL EN VIVO" : "SINTÉTICO";
  badge.className = `source-badge ${live ? "live" : "synthetic"}`;
  const warningStates = ["STARTING", "CONNECTING", "RECONNECTING", "IDLE"];
  $("#connectionDot").className = `connection-dot ${live && engine.state === "CONNECTED" ? "ok" : !live || warningStates.includes(engine.state) ? "warn" : "bad"}`;
  $("#connectionLabel").textContent = live && engine.state === "CONNECTED" ? "IOL conectado" : !live ? "Motor activo · IOL desconectado" : engine.detail || engine.state || "Iniciando";
  $("#lastUpdate").textContent = engine.last_update ? `Último dato ${localTime(engine.last_update)}` : "Sin datos";
  $("#metricInstruments").textContent = engine.monitored_count ?? data.screener?.length ?? 0;
  $("#metricActive").textContent = stats.active_opportunities ?? 0;
  $("#metricTrades").textContent = stats.trades ?? 0;
  $("#metricPnl").textContent = money(stats.net_pnl ?? 0);
  $("#metricPnl").className = Number(stats.net_pnl) >= 0 ? "positive" : "negative";
  $("#metricWinRate").textContent = percent(stats.win_rate ?? 0);
  $("#metricFee").textContent = percent(Number(settings.sell_commission_rate || 0) * 100);
  $("#iolStateDot").className = `connection-dot ${engine.state === "CONNECTED" ? "ok" : engine.state === "SYNTHETIC" ? "warn" : "bad"}`;
  $("#iolStateText").textContent = engine.state === "CONNECTED" ? "IOL conectado" : engine.state === "SYNTHETIC" ? "Modo sintético" : engine.detail || "Desconectado";
  if (!live) setNotice("Modo sintético activo: los precios y resultados mostrados son de prueba y nunca se mezclan silenciosamente con datos reales.");
  else if (engine.state !== "CONNECTED") setNotice(engine.detail || "Conectando con IOL…");
  else setNotice("IOL en vivo: cotizaciones y puntas recibidas desde la conexión autenticada.", "live");
}

function filteredScreener() {
  const search = $("#screenerFilter").value.trim().toLowerCase();
  const filter = $("#profitFilter").value;
  const rows = [...(state.dashboard?.screener || [])];
  return rows
    .filter(row => !search || `${row.ticker} ${reasonLabel(row.reason)}`.toLowerCase().includes(search))
    .filter(row => filter === "all" || (filter === "profitable" && row.profitable) || (filter === "stale" && row.reason === "STALE_QUOTES"))
    .sort((a, b) => {
      const av = a[state.sortKey] ?? "";
      const bv = b[state.sortKey] ?? "";
      const numeric = Number(av) - Number(bv);
      return (Number.isFinite(numeric) && av !== "" && bv !== "" ? numeric : String(av).localeCompare(String(bv))) * state.sortDirection;
    });
}

function renderScreener() {
  const rows = filteredScreener();
  const maxAge = Number(state.dashboard?.settings?.max_quote_age_seconds || 20);
  $("#screenerTable tbody").innerHTML = rows.map(row => {
    const age = Number(row.quote_age_seconds || 0);
    const freshness = Math.max(0, Math.min(1, 1 - age / maxAge));
    const stale = row.reason === "STALE_QUOTES" || row.reason === "TIMESTAMP_GAP";
    const rowClass = row.profitable ? "profitable" : stale ? "stale" : "";
    const statusClass = row.profitable ? "ok" : stale ? "bad" : "";
    return `<tr class="${rowClass}">
      <td class="ticker">${escapeHtml(row.ticker)}<span class="mobile-row-summary"><span class="${Number(row.net_return_pct) > 0 ? "positive" : "negative"}">${percent(row.net_return_pct)}</span><span class="age">${number(age, 1)}s</span><span class="status-tag ${statusClass}">${escapeHtml(reasonLabel(row.reason))}</span></span></td>
      <td>${number(row.bid_ci)}</td><td>${number(row.bid_ci_size, 0)}</td>
      <td>${number(row.offer_t1)}</td><td>${number(row.offer_t1_size, 0)}</td>
      <td class="${Number(row.gross_spread_pct) > 0 ? "positive" : "negative"}">${percent(row.gross_spread_pct)}</td>
      <td>${money(row.total_costs)}</td>
      <td class="${Number(row.net_return_pct) > 0 ? "positive" : "negative"}">${percent(row.net_return_pct)}</td>
      <td>${number(row.quantity, 0)}</td><td>${money(row.operable_amount)}</td>
      <td class="${Number(row.net_profit) > 0 ? "positive" : "negative"}">${money(row.net_profit)}</td>
      <td><span class="freshness ${stale ? "stale" : ""}"><span class="freshness-track"><span style="transform:scaleX(${freshness})"></span></span><span>${number(age, 1)}s</span></span></td>
      <td><span class="status-tag ${statusClass}">${escapeHtml(reasonLabel(row.reason))}</span></td>
    </tr>`;
  }).join("");
  $("#screenerEmpty").hidden = rows.length > 0;
  updateSortIndicators();
}

function updateSortIndicators() {
  $$("#screenerTable th[data-key]").forEach(header => {
    const active = header.dataset.key === state.sortKey;
    header.setAttribute("aria-sort", active ? (state.sortDirection === 1 ? "ascending" : "descending") : "none");
  });
  const active = $(`#screenerTable th[data-key="${state.sortKey}"]`);
  if (active) $("#sortSummary").textContent = `Orden: ${active.textContent.trim()}, ${state.sortDirection === 1 ? "menor a mayor" : "mayor a menor"}`;
}

function setNavigation(open) {
  const rail = $(".rail");
  const menu = $("#mobileMenu");
  const backdrop = $("#navBackdrop");
  const mobile = window.matchMedia("(max-width: 760px)").matches;
  rail.classList.toggle("is-open", open);
  rail.toggleAttribute("inert", mobile && !open);
  menu.setAttribute("aria-expanded", String(open));
  menu.setAttribute("aria-label", open ? "Cerrar navegación" : "Abrir navegación");
  backdrop.hidden = !open;
  if (open) $(".nav-item.is-active")?.focus();
}

function renderOpportunities() {
  $("#opportunitiesTable tbody").innerHTML = state.opportunities.map(row => `<tr>
    <td class="ticker">${escapeHtml(row.ticker)}</td><td><span class="status-tag ${row.status === "ACTIVE" ? "ok" : ""}">${escapeHtml(row.status)}</span></td>
    <td>${localTime(row.appeared_at, true)}</td><td>${localTime(row.ended_at, true)}</td>
    <td>${percent(row.initial_net_return_pct)}</td><td class="positive">${percent(row.max_net_return_pct)}</td>
    <td class="positive">${money(row.max_profit)}</td><td>${number(row.duration_seconds, 1)}s</td>
    <td>${escapeHtml(reasonLabel(row.end_reason))}</td><td>${row.synthetic ? "Sintético" : "IOL"}</td>
  </tr>`).join("");
}

function renderTrades() {
  $("#scenarioStrip").innerHTML = state.scenarios.map(row => `<div class="scenario-chip"><strong>${escapeHtml(row.name)}</strong><span>${row.enabled ? "Activo" : "Pausado"}</span></div>`).join("");
  $("#tradesTable tbody").innerHTML = state.trades.map(row => `<tr>
    <td>${localTime(row.executed_at)}</td><td>${escapeHtml(row.scenario_id)}</td><td>${escapeHtml(row.mode)}</td><td class="ticker">${escapeHtml(row.ticker)}</td>
    <td><span class="status-tag ${row.status === "EXECUTED" ? "ok" : row.status === "REJECTED" ? "bad" : ""}">${escapeHtml(row.status)}</span></td>
    <td>${number(row.quantity, 0)}</td><td>${number(row.sell_price)}</td><td>${number(row.buy_price)}</td><td>${money(row.total_costs)}</td>
    <td class="${Number(row.net_pnl) >= 0 ? "positive" : "negative"}">${money(row.net_pnl)}</td><td>${percent(row.net_return_pct)}</td><td>${escapeHtml(reasonLabel(row.rejection_reason))}</td>
  </tr>`).join("");
}

function renderStats() {
  const stats = state.dashboard?.stats || {};
  $("#statOpportunities").textContent = stats.opportunities ?? 0;
  $("#statExecution").textContent = percent(stats.execution_rate ?? 0);
  $("#statCosts").textContent = money(stats.costs ?? 0);
  $("#statWin").textContent = percent(stats.win_rate ?? 0);
  const ranking = stats.by_ticker || [];
  const max = Math.max(...ranking.map(row => Math.abs(Number(row.pnl))), 1);
  $("#tickerRanking").innerHTML = ranking.length ? ranking.map(row => `<div class="rank-row"><strong>${escapeHtml(row.ticker)}</strong><span class="rank-bar"><span style="width:${Math.abs(Number(row.pnl)) / max * 100}%"></span></span><span class="${Number(row.pnl) >= 0 ? "positive" : "negative"}">${money(row.pnl, 0)}</span></div>`).join("") : '<div class="empty-state"><span>Sin operaciones todavía</span></div>';
  drawPnlChart(stats.daily || []);
}

function drawPnlChart(daily) {
  const svg = $("#pnlChart");
  if (!daily.length) {
    svg.innerHTML = '<text x="400" y="130" text-anchor="middle" fill="#8ba0aa" font-size="14">Sin operaciones para graficar</text>';
    $("#pnlCaption").textContent = "Sin operaciones";
    return;
  }
  let cumulative = 0;
  const values = daily.map(row => (cumulative += Number(row.pnl || 0)));
  const min = Math.min(0, ...values), max = Math.max(0, ...values), range = max - min || 1;
  const points = values.map((value, index) => {
    const x = 35 + index * (730 / Math.max(1, values.length - 1));
    const y = 225 - ((value - min) / range) * 185;
    return `${x},${y}`;
  }).join(" ");
  const zeroY = 225 - ((0 - min) / range) * 185;
  svg.innerHTML = `<line x1="35" y1="${zeroY}" x2="765" y2="${zeroY}" stroke="#32505c" stroke-width="1"/><polyline points="${points}" fill="none" stroke="#21c7d9" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/><circle cx="${points.split(" ").at(-1).split(",")[0]}" cy="${points.split(" ").at(-1).split(",")[1]}" r="5" fill="#4bd28a"/>`;
  $("#pnlCaption").textContent = `${money(values.at(-1))} acumulado`;
}

function renderWatchlists() {
  const lists = state.dashboard?.watchlists || [];
  $("#watchlistList").innerHTML = lists.map(row => `<button class="watchlist-row" data-id="${row.id}"><span><strong>${escapeHtml(row.name)}</strong><small>${row.items.length} instrumentos · ${row.enabled ? "monitoreando" : "pausada"}</small></span><span>${row.enabled ? "ACTIVA" : "PAUSA"}</span></button>`).join("");
  $$(".watchlist-row").forEach(button => button.addEventListener("click", () => selectWatchlist(button.dataset.id)));
  if (lists.length && !$("#watchlistId").value) selectWatchlist(lists[0].id);
}

function selectWatchlist(id) {
  const list = state.dashboard.watchlists.find(row => row.id === id);
  if (!list) return;
  $("#watchlistId").value = list.id;
  $("#watchlistName").value = list.name;
  $("#watchlistEnabled").checked = list.enabled;
  $("#watchlistTickers").value = list.items.map(item => item.ticker).join("\n");
  if (list.items[0]) {
    $("#watchlistType").value = list.items[0].instrument_type;
    $("#watchlistFactor").value = list.items[0].price_factor;
    $("#watchlistHoldings").value = list.items[0].initial_holdings;
  }
  $("#watchlistFormTitle").textContent = list.name;
  $$(".watchlist-row").forEach(row => row.classList.toggle("is-active", row.dataset.id === id));
}

function newWatchlist() {
  $("#watchlistForm").reset();
  $("#watchlistId").value = "";
  $("#watchlistEnabled").checked = true;
  $("#watchlistFactor").value = "1";
  $("#watchlistHoldings").value = "0";
  $("#watchlistFormTitle").textContent = "Nueva lista";
  $$(".watchlist-row").forEach(row => row.classList.remove("is-active"));
}

function fillSettings() {
  const settings = state.dashboard?.settings;
  if (!settings) return;
  const form = $("#settingsForm");
  form.elements.buy_commission_pct.value = Number(settings.buy_commission_rate) * 100;
  form.elements.sell_commission_pct.value = Number(settings.sell_commission_rate) * 100;
  form.elements.effective_fee_mode.checked = settings.effective_fee_mode;
  form.elements.vat_pct.value = Number(settings.vat_rate) * 100;
  form.elements.market_rights_pct.value = Number(settings.market_rights_rate) * 100;
  for (const name of ["minimum_commission", "capital", "max_trade_amount", "min_net_return_pct", "min_profit_ars", "visible_liquidity_pct", "max_quote_age_seconds", "max_timestamp_gap_seconds", "latency_ms", "slippage_bps", "monitor_start", "monitor_end"]) {
    form.elements[name].value = settings[name];
  }
}

async function loadDashboard({ quiet = false } = {}) {
  try {
    const data = await api("/api/dashboard");
    state.dashboard = data;
    renderStatus(data);
    renderScreener();
    renderStats();
    renderWatchlists();
    fillSettings();
  } catch (error) {
    if (!quiet) setNotice(`No se pudo actualizar el panel: ${error.message}`);
  }
}

async function loadHistory() {
  try {
    [state.opportunities, state.trades, state.scenarios] = await Promise.all([
      api("/api/opportunities"), api("/api/trades"), api("/api/scenarios"),
    ]);
    renderOpportunities(); renderTrades(); renderStats();
  } catch (error) { setNotice(`No se pudo cargar el historial: ${error.message}`); }
}

function connectUpdates() {
  const protocol = location.protocol === "https:" ? "wss:" : "ws:";
  const socket = new WebSocket(`${protocol}//${location.host}/ws`);
  socket.onmessage = event => {
    const message = JSON.parse(event.data);
    if (["quote", "trade", "status"].includes(message.type)) scheduleRefresh();
  };
  socket.onclose = () => setTimeout(connectUpdates, 3000);
  socket.onerror = () => socket.close();
}

function scheduleRefresh() {
  clearTimeout(state.refreshTimer);
  state.refreshTimer = setTimeout(() => loadDashboard({ quiet: true }), 350);
}

function bindEvents() {
  $$(".nav-item").forEach(button => button.addEventListener("click", () => setView(button.dataset.view)));
  $("#mobileMenu").addEventListener("click", () => setNavigation(!$(".rail").classList.contains("is-open")));
  $("#navBackdrop").addEventListener("click", () => { setNavigation(false); $("#mobileMenu").focus(); });
  document.addEventListener("keydown", event => {
    if (event.key === "Escape" && $(".rail").classList.contains("is-open")) { setNavigation(false); $("#mobileMenu").focus(); }
  });
  $("#screenerFilter").addEventListener("input", renderScreener);
  $("#profitFilter").addEventListener("change", renderScreener);
  $("#refreshButton").addEventListener("click", () => loadDashboard());
  const sortByHeader = header => {
    const key = header.dataset.key;
    state.sortDirection = state.sortKey === key ? state.sortDirection * -1 : -1;
    state.sortKey = key;
    renderScreener();
  };
  $$("#screenerTable th[data-key]").forEach(header => {
    header.addEventListener("click", () => sortByHeader(header));
    header.addEventListener("keydown", event => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); sortByHeader(header); }
    });
  });
  $("#newWatchlist").addEventListener("click", newWatchlist);
  $("#watchlistForm").addEventListener("submit", saveWatchlist);
  $("#deleteWatchlist").addEventListener("click", deleteWatchlist);
  $("#settingsForm").addEventListener("submit", saveSettings);
  $("#iolForm").addEventListener("submit", connectIol);
  $("#disconnectIol").addEventListener("click", disconnectIol);
}

async function saveWatchlist(event) {
  event.preventDefault();
  const id = $("#watchlistId").value;
  const tickers = [...new Set($("#watchlistTickers").value.split(/[\s,;]+/).map(value => value.trim().toUpperCase()).filter(Boolean))];
  const payload = {
    name: $("#watchlistName").value.trim(),
    enabled: $("#watchlistEnabled").checked,
    items: tickers.map(ticker => ({ ticker, instrument_type: $("#watchlistType").value, currency: "ARS", price_factor: $("#watchlistFactor").value, lot_size: "1", initial_holdings: $("#watchlistHoldings").value })),
  };
  try {
    await api(id ? `/api/watchlists/${id}` : "/api/watchlists", { method: id ? "PUT" : "POST", body: JSON.stringify(payload) });
    await loadDashboard();
    if (!id) selectWatchlist(state.dashboard.watchlists.find(row => row.name === payload.name)?.id);
  } catch (error) { setNotice(`No se pudo guardar la lista: ${error.message}`); }
}

async function deleteWatchlist() {
  const id = $("#watchlistId").value;
  if (!id || !confirm("¿Eliminar esta watchlist? El historial no se borra.")) return;
  try { await api(`/api/watchlists/${id}`, { method: "DELETE" }); newWatchlist(); await loadDashboard(); }
  catch (error) { setNotice(`No se pudo eliminar: ${error.message}`); }
}

async function saveSettings(event) {
  event.preventDefault();
  const form = event.currentTarget.elements;
  const payload = {
    buy_commission_rate: String(Number(form.buy_commission_pct.value) / 100), sell_commission_rate: String(Number(form.sell_commission_pct.value) / 100),
    effective_fee_mode: form.effective_fee_mode.checked, vat_rate: String(Number(form.vat_pct.value) / 100), market_rights_rate: String(Number(form.market_rights_pct.value) / 100),
  };
  for (const name of ["minimum_commission", "capital", "max_trade_amount", "min_net_return_pct", "min_profit_ars", "visible_liquidity_pct", "max_quote_age_seconds", "max_timestamp_gap_seconds", "latency_ms", "slippage_bps", "monitor_start", "monitor_end"]) payload[name] = form[name].value;
  try {
    await api("/api/settings", { method: "PUT", body: JSON.stringify(payload) });
    $("#settingsStatus").textContent = "Configuración aplicada";
    setTimeout(() => $("#settingsStatus").textContent = "", 2500);
    await loadDashboard({ quiet: true });
  } catch (error) { setNotice(`No se pudo guardar la configuración: ${error.message}`); }
}

async function connectIol(event) {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button[type=submit]");
  button.disabled = true; button.textContent = "Conectando…";
  try {
    const result = await api("/api/session/iol", { method: "POST", body: JSON.stringify({ username: $("#iolUsername").value, password: $("#iolPassword").value }) });
    $("#iolPassword").value = "";
    $("#iolMessage").textContent = result.message;
    setTimeout(() => loadDashboard(), 1000);
  } catch (error) { $("#iolMessage").textContent = error.message; }
  finally { button.disabled = false; button.textContent = "Conectar en vivo"; }
}

async function disconnectIol() {
  try { const result = await api("/api/session/iol", { method: "DELETE" }); $("#iolMessage").textContent = result.message; await loadDashboard(); }
  catch (error) { $("#iolMessage").textContent = error.message; }
}

async function boot() {
  bindEvents();
  setNavigation(false);
  const initial = location.hash.slice(1);
  if (viewMeta[initial]) setView(initial);
  await loadDashboard();
  await loadHistory();
  connectUpdates();
  setInterval(() => loadDashboard({ quiet: true }), 10000);
}

document.addEventListener("DOMContentLoaded", boot);
