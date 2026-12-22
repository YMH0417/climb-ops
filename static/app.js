(() => {
  "use strict";

  const bootUser = JSON.parse(document.getElementById("bootUser").textContent || "{}");
  const bootSite = JSON.parse(document.getElementById("bootSite").textContent || "{}");

  const state = {
    user: bootUser,
    site: bootSite,
    view: "overview",
    adminTab: "nodes",
    layoutMode: localStorage.getItem("ops_layout_mode") || "cards",
    groupBy: localStorage.getItem("ops_group_by") || "none",
    searchQuery: "",
    historyFilters: { action: "all", status: "all", nodeId: "", q: "", limit: 30 },
    historyTotal: 0,
    nodes: [],
    pingResults: {},
    history: [],
    activeJobs: {},
    pollTimers: {},
    sheetMode: null,
    sheetNodeId: null,
    adminData: { nodes: [], keys: [], panels: [], users: [], system: null },
    fetchedPanelNodes: [],
    modalBindings: []
  };

  const els = {
    docTitle: document.getElementById("docTitle"),
    brandTitle: document.getElementById("brandTitle"),
    primaryTabs: document.getElementById("primaryTabs"),
    mobilePrimaryTabs: document.getElementById("mobilePrimaryTabs"),
    accountBtn: document.getElementById("accountBtn"),
    navUserName: document.getElementById("navUserName"),
    navRoleBadge: document.getElementById("navRoleBadge"),
    refreshBtn: document.getElementById("refreshBtn"),
    refreshIcon: document.getElementById("refreshIcon"),
    logoutBtn: document.getElementById("logoutBtn"),
    toast: document.getElementById("toast"),
    toastText: document.getElementById("toastText"),
    overviewView: document.getElementById("overviewView"),
    adminView: document.getElementById("adminView"),
    adminSubtabs: document.getElementById("adminSubtabs"),
    adminContent: document.getElementById("adminContent"),
    syncSummary: document.getElementById("syncSummary"),
    lastUpdated: document.getElementById("lastUpdated"),
    nodeSearch: document.getElementById("nodeSearch"),
    groupSelect: document.getElementById("groupSelect"),
    viewSwitch: document.getElementById("viewSwitch"),
    nodesContainer: document.getElementById("nodesContainer"),
    historyCount: document.getElementById("historyCount"),
    historySearch: document.getElementById("historySearch"),
    historyActionFilter: document.getElementById("historyActionFilter"),
    historyAdminOpt: document.getElementById("historyAdminOpt"),
    historyStatusFilter: document.getElementById("historyStatusFilter"),
    historyNodeFilter: document.getElementById("historyNodeFilter"),
    historyResetBtn: document.getElementById("historyResetBtn"),
    historyMoreWrap: document.getElementById("historyMoreWrap"),
    historyMoreBtn: document.getElementById("historyMoreBtn"),
    historyDesktop: document.getElementById("historyBodyDesktop"),
    historyMobile: document.getElementById("historyBodyMobile"),
    sheetBackdrop: document.getElementById("sheetBackdrop"),
    sheetModal: document.getElementById("sheetModal")
  };

  let toastTimer = null;

  const ICONS = {
    copy: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="13" height="13" rx="2.5"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/></svg>`,
    check: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>`,
    spin: `<svg class="spin-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"><path d="M21 12a9 9 0 1 1-6.22-8.56"/></svg>`,
    warn: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round"><line x1="12" y1="8" x2="12" y2="13"/><circle cx="12" cy="17" r="0.8" fill="currentColor"/></svg>`,
    err: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.3" stroke-linecap="round"><line x1="16" y1="8" x2="8" y2="16"/><line x1="8" y1="8" x2="16" y2="16"/></svg>`,
    dot: `<svg viewBox="0 0 24 24" fill="currentColor"><circle cx="12" cy="12" r="3"/></svg>`,
    swap: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 2l4 4-4 4"/><path d="M3 11v-1a4 4 0 0 1 4-4h14"/><path d="M7 22l-4-4 4-4"/><path d="M21 13v1a4 4 0 0 1-4 4H3"/></svg>`,
    sync: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"/><path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/></svg>`,
    ping: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12h4l3-7 5 14 3-7h5"/></svg>`,
    plus: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>`
  };

  function esc(s) {
    return String(s ?? "").replace(/[&<>"']/g, (c) => ({
      "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
    }[c]));
  }

  function showToast(msg, type = "success") {
    clearTimeout(toastTimer);
    els.toastText.textContent = msg;
    els.toast.className = `toast show ${type}`;
    toastTimer = setTimeout(() => els.toast.classList.remove("show"), 3600);
  }

  async function copyText(text, label) {
    try {
      await navigator.clipboard.writeText(text);
      showToast(label || `Copied ${text}`, "success");
      return true;
    } catch {
      showToast("Copy failed — please copy manually", "error");
      return false;
    }
  }

  function fmtTime(ts) {
    if (!ts) return "-";
    const d = new Date(ts * 1000);
    const pad = (n) => String(n).padStart(2, "0");
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }

  function fmtCompactTime(ts) {
    if (!ts) return "-";
    const d = new Date(ts * 1000);
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
  }

  function fmtShortTime(ts) {
    if (!ts) return "-";
    const d = new Date(ts * 1000);
    const pad = (n) => String(n).padStart(2, "0");
    return `${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
  }

  function fmtTraffic(gb) {
    if (gb == null || Number.isNaN(Number(gb))) return "--";
    const val = Number(gb);
    if (val >= 1000) return `${(val / 1000).toFixed(2)} TB`;
    if (val === 0) return "0 GB";
    if (val < 1) return `${val.toFixed(2)} GB`;
    return `${val.toFixed(1)} GB`;
  }

  function fmtLimit(gb) {
    const val = Number(gb || 10000);
    return val % 1000 === 0 ? `${val / 1000} TB` : fmtTraffic(val);
  }

  function fmtMonthLabel(ym) {
    const MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"];
    if (!ym || !String(ym).includes("-")) return "MONTH";
    const m = parseInt(String(ym).split("-")[1], 10);
    return Number.isNaN(m) || m < 1 || m > 12 ? "MONTH" : MONTHS[m - 1];
  }

  function roleBadgeHtml(role) {
    const r = String(role || "viewer").toLowerCase();
    return `<span class="role-badge role-${esc(r)}">${esc(r)}</span>`;
  }

  function applyBrandTitle(title) {
    const t = title || "Climb Ops · OCI IP Console";
    els.docTitle.textContent = t;
    const parts = t.split("·");
    if (parts.length >= 2) {
      els.brandTitle.innerHTML = `${esc(parts[0].trim())}<span class="brand-sub"> · ${esc(parts.slice(1).join("·").trim())}</span>`;
    } else {
      els.brandTitle.textContent = t;
    }
  }

  async function apiFetch(url, options = {}) {
    const headers = Object.assign({ "X-Requested-With": "XMLHttpRequest" }, options.headers || {});
    if (options.body && typeof options.body === "object" && !(options.body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
      options = Object.assign({}, options, { body: JSON.stringify(options.body) });
    }
    const res = await fetch(url, Object.assign({}, options, { headers }));
    if (res.status === 401) {
      window.location.href = "/login";
      throw new Error("Session expired");
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.detail || `Request failed (HTTP ${res.status})`);
    }
    return data;
  }

  function openModal(html, mode = false, preserveScroll = false) {
    const wasOpen = els.sheetBackdrop.classList.contains("show");
    const prevModalTop = (preserveScroll && wasOpen) ? els.sheetModal.scrollTop : 0;
    const prevBody = (preserveScroll && wasOpen) ? els.sheetModal.querySelector(".ping-modal-body") : null;
    const prevBodyTop = prevBody ? prevBody.scrollTop : 0;

    if (mode === "ping") {
      els.sheetModal.className = "modal modal-ping";
      els.sheetBackdrop.classList.add("backdrop-center");
    } else {
      els.sheetModal.className = mode ? "modal modal-wide" : "modal";
      els.sheetBackdrop.classList.remove("backdrop-center");
    }
    els.sheetModal.innerHTML = html;
    els.sheetBackdrop.classList.add("show");

    if (preserveScroll && wasOpen) {
      els.sheetModal.scrollTop = prevModalTop;
      const newBody = els.sheetModal.querySelector(".ping-modal-body");
      if (newBody) newBody.scrollTop = prevBodyTop;
    } else {
      els.sheetModal.scrollTop = 0;
    }
  }

  function closeSheet() {
    state.sheetMode = null;
    state.sheetNodeId = null;
    els.sheetBackdrop.classList.remove("show");
  }

  function stepSvg(status) {
    if (status === "done") return ICONS.check;
    if (status === "running") return ICONS.spin;
    if (status === "warning") return ICONS.warn;
    if (status === "error") return ICONS.err;
    return ICONS.dot;
  }

  function calcJobProgress(job) {
    const steps = job.steps || [];
    if (!steps.length) return { pct: 10, label: "Preparing..." };
    const doneCount = steps.filter((s) => ["done", "skipped", "warning"].includes(s.status)).length;
    const runningStep = steps.find((s) => s.status === "running");
    if (job.status === "success") return { pct: 100, label: "Completed" };
    if (job.status === "error") {
      return { pct: Math.max(15, Math.round(((doneCount + 0.5) / steps.length) * 100)), label: "Failed" };
    }
    const pct = Math.max(10, Math.round(((doneCount + (runningStep ? 0.45 : 0)) / steps.length) * 100));
    const idx = Math.min(steps.length, doneCount + 1);
    return {
      pct,
      label: runningStep ? `${idx}/${steps.length} · ${runningStep.label}` : `${doneCount}/${steps.length} In progress`
    };
  }

  /* ==================== CUSTOM ALWAYS-VISIBLE MOBILE SCROLL RAILS ==================== */

  function syncVScrollShell(shell) {
    if (!shell) return;
    const scroller = shell.querySelector(".history-scroll-mobile, .nodes-list-scroll-mobile");
    const rail = shell.querySelector(".v-rail");
    const thumb = shell.querySelector(".v-thumb");
    if (!scroller || !rail || !thumb) return;
    const ch = scroller.clientHeight;
    const sh = scroller.scrollHeight;
    const overflow = sh > ch + 2;
    shell.classList.toggle("has-vscroll", overflow);
    if (!overflow) {
      shell.classList.add("at-bottom");
      return;
    }
    const maxScroll = Math.max(1, sh - ch);
    const ratio = Math.min(1, Math.max(0, scroller.scrollTop / maxScroll));
    shell.classList.toggle("at-bottom", scroller.scrollTop >= maxScroll - 4);
    const railH = rail.clientHeight || Math.max(40, ch - 28);
    const thumbH = Math.max(28, Math.round((ch / sh) * railH));
    const maxY = Math.max(0, railH - thumbH);
    thumb.style.height = `${thumbH}px`;
    thumb.style.transform = `translateY(${Math.round(ratio * maxY)}px)`;
  }

  function syncHScrollBlock(block) {
    if (!block) return;
    const scroller = block.querySelector(".grid.grid-scroll, .grid.grid-scroll-mobile");
    const wrap = block.querySelector(".h-rail-wrap");
    const rail = block.querySelector(".h-rail");
    const thumb = block.querySelector(".h-thumb");
    if (!scroller || !wrap || !rail || !thumb) return;
    const cw = scroller.clientWidth;
    const sw = scroller.scrollWidth;
    const overflow = sw > cw + 2;
    wrap.classList.toggle("has-hscroll", overflow);
    if (!overflow) return;
    const maxScroll = Math.max(1, sw - cw);
    const ratio = Math.min(1, Math.max(0, scroller.scrollLeft / maxScroll));
    const railW = rail.clientWidth || 120;
    const thumbW = Math.max(28, Math.round((cw / sw) * railW));
    const maxX = Math.max(0, railW - thumbW);
    thumb.style.width = `${thumbW}px`;
    thumb.style.transform = `translateX(${Math.round(ratio * maxX)}px)`;
  }

  function bindAllCustomScrollRails() {
    document.querySelectorAll("[data-vscroll-shell]").forEach((shell) => {
      const scroller = shell.querySelector(".history-scroll-mobile, .nodes-list-scroll-mobile");
      if (scroller && !scroller.dataset.railBound) {
        scroller.dataset.railBound = "1";
        scroller.addEventListener("scroll", () => syncVScrollShell(shell), { passive: true });
      }
      requestAnimationFrame(() => syncVScrollShell(shell));
    });
    document.querySelectorAll("[data-hscroll-block]").forEach((block) => {
      const scroller = block.querySelector(".grid.grid-scroll, .grid.grid-scroll-mobile");
      if (scroller && !scroller.dataset.railBound) {
        scroller.dataset.railBound = "1";
        scroller.addEventListener("scroll", () => syncHScrollBlock(block), { passive: true });
      }
      requestAnimationFrame(() => syncHScrollBlock(block));
    });
  }

  window.addEventListener("resize", () => {
    document.querySelectorAll("[data-vscroll-shell]").forEach(syncVScrollShell);
    document.querySelectorAll("[data-hscroll-block]").forEach(syncHScrollBlock);
  }, { passive: true });

  /* ==================== DUAL DEVICE + CHINA PROBE ==================== */

  async function probeFromThisDevice(ip, port, timeoutMs = 4000) {
    const targetPort = port || 443;
    const url = `https://${ip}:${targetPort}/?_ping=${Date.now()}`;
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    const t0 = performance.now();
    try {
      await fetch(url, { mode: "no-cors", cache: "no-store", signal: ctrl.signal });
      clearTimeout(timer);
      return { ok: true, ms: Math.round(performance.now() - t0), note: "TLS/HTTP responded" };
    } catch (err) {
      clearTimeout(timer);
      const elapsed = Math.round(performance.now() - t0);
      if (ctrl.signal.aborted || err.name === "AbortError") {
        return { ok: false, ms: null, note: `Timed out (${(timeoutMs / 1000).toFixed(0)}s)` };
      }
      // On VLESS Reality/proxy ports, a non-aborted quick TLS/cert error proves TCP+TLS reached the node
      if (elapsed < timeoutMs - 250) {
        return { ok: true, ms: elapsed, note: "TCP/TLS reached" };
      }
      return { ok: false, ms: null, note: "Connection dropped" };
    }
  }

  function formatPingInlineText(pr) {
    if (!pr) return "";
    if (pr.loading) {
      if (pr.device && pr.device.ok) return `You ${pr.device.ms}ms · Probing CN...`;
      if (pr.device && pr.device.ok === false) return `You timeout · Probing CN...`;
      return "Probing phone & CN...";
    }
    const devPart = pr.device
      ? (pr.device.ok ? `You ${pr.device.ms}ms` : "You timeout")
      : "";
    let cnPart = "";
    const tcp = pr.cn_tcp;
    const icmp = pr.cn_icmp;
    if (pr.verdict === "port_closed") {
      cnPart = `Port :${pr.port || ""} closed`;
    } else if (tcp && tcp.total > 0) {
      const msTxt = tcp.avg_ms != null ? ` (${tcp.avg_ms}ms)` : "";
      if (pr.verdict === "blocked") cnPart = `CN 0/${tcp.total} Blocked`;
      else cnPart = `CN ${tcp.reachable}/${tcp.total}${msTxt}`;
    } else if (icmp && icmp.total > 0) {
      const msTxt = icmp.avg_ms != null ? ` (${icmp.avg_ms}ms)` : "";
      if (pr.verdict === "blocked") cnPart = `CN 0/${icmp.total} Blocked`;
      else cnPart = `CN ${icmp.reachable}/${icmp.total}${msTxt}`;
    } else if (pr.summary) {
      cnPart = pr.summary;
    }
    if (devPart && cnPart) return `${devPart} · ${cnPart}`;
    return cnPart || devPart || "Probe finished";
  }

  function pingEffectiveStatus(pr) {
    if (!pr) return "";
    if (pr.loading) return "loading";
    if (pr.verdict && pr.verdict !== "error") {
      if (pr.verdict === "clean" && pr.device && pr.device.ok === false) return "partial";
      return pr.verdict;
    }
    if (pr.device) return pr.device.ok ? "clean" : "blocked";
    return "error";
  }

  function pingButtonClass(pr) {
    if (!pr) return "";
    const st = pingEffectiveStatus(pr);
    if (st === "loading") return "ping-active";
    if (st === "clean") return "ping-ok";
    if (st === "partial") return "ping-warn";
    if (st === "blocked" || st === "port_closed") return "ping-err";
    return "";
  }

  function buildPingStripHtml(nodeId, validPing) {
    if (!validPing) return "";
    const pingSt = pingEffectiveStatus(validPing);
    return `<button class="ping-strip st-${esc(pingSt)}" type="button" data-action="view-ping" data-id="${nodeId}">
      <span class="ping-strip-left">${validPing.loading ? ICONS.spin : `<span class="pill-dot"></span>`}<span class="ping-strip-text">${esc(formatPingInlineText(validPing))}</span></span>
      <span class="ping-strip-link">${validPing.loading ? "" : "Details ›"}</span>
    </button>`;
  }

  function buildCompactPingTagHtml(nodeId, validPing) {
    if (!validPing) return "";
    const pingSt = pingEffectiveStatus(validPing);
    return `<button class="compact-ping-tag st-${esc(pingSt)}" type="button" data-action="view-ping" data-id="${nodeId}">${validPing.loading ? ICONS.spin : `<span class="pill-dot"></span>`}<span>${esc(formatPingInlineText(validPing))}</span></button>`;
  }

  function patchNodePingInDom(nodeId) {
    const node = state.nodes.find((n) => n.id === nodeId);
    if (!node) return;
    const pr = state.pingResults[nodeId];
    const validPing = pr && pr.ip === node.oci.ip ? pr : null;
    const pingBtnCls = pingButtonClass(validPing);
    const isLoading = Boolean(validPing && validPing.loading);

    const btns = els.nodesContainer.querySelectorAll(`[data-action="ping"][data-id="${nodeId}"]`);
    if (!btns.length) {
      renderNodes(true);
      return;
    }
    btns.forEach((btn) => {
      const isSm = btn.classList.contains("icon-copy-sm");
      btn.className = `icon-copy${isSm ? " icon-copy-sm" : ""}${pingBtnCls ? ` ${pingBtnCls}` : ""}`;
      btn.disabled = isLoading;
      btn.innerHTML = isLoading ? ICONS.spin : ICONS.ping;
    });

    els.nodesContainer.querySelectorAll(`[data-ping-slot][data-id="${nodeId}"]`).forEach((slot) => {
      const kind = slot.dataset.pingSlot;
      slot.innerHTML = kind === "desktop"
        ? buildCompactPingTagHtml(nodeId, validPing)
        : buildPingStripHtml(nodeId, validPing);
      const vShell = slot.closest("[data-vscroll-shell]");
      if (vShell) syncVScrollShell(vShell);
    });
  }

  async function runNodePing(nodeId) {
    const node = state.nodes.find((n) => n.id === nodeId);
    if (!node || !node.oci.ip) return;
    const ip = node.oci.ip;
    const port = (node.xboard_nodes && node.xboard_nodes[0] && node.xboard_nodes[0].port) ? Number(node.xboard_nodes[0].port) : null;

    state.pingResults[nodeId] = {
      ip,
      port,
      node_name: node.name,
      loading: true,
      device: null,
      verdict: null,
      summary: null
    };
    patchNodePingInDom(nodeId);
    if (state.sheetMode === "ping" && state.sheetNodeId === nodeId) openPingModal(nodeId, true);

    const devicePromise = probeFromThisDevice(ip, port).then((devRes) => {
      if (state.pingResults[nodeId] && state.pingResults[nodeId].ip === ip) {
        state.pingResults[nodeId].device = devRes;
        patchNodePingInDom(nodeId);
        if (state.sheetMode === "ping" && state.sheetNodeId === nodeId) openPingModal(nodeId, true);
      }
      return devRes;
    });

    const cnPromise = apiFetch(`/api/nodes/${nodeId}/ping`, { method: "POST" }).catch((err) => ({
      ok: false,
      verdict: "error",
      summary: err.message || "CN probe failed",
      global_tcp: null,
      cn_tcp: { ok: false, probes: [], error: err.message },
      cn_icmp: { ok: false, probes: [], error: err.message }
    }));

    const [devRes, cnRes] = await Promise.all([devicePromise, cnPromise]);
    state.pingResults[nodeId] = Object.assign({}, cnRes, {
      ip,
      port: cnRes.port ?? port,
      node_id: nodeId,
      node_name: node.name,
      loading: false,
      device: devRes
    });
    patchNodePingInDom(nodeId);
    if (state.sheetMode === "ping" && state.sheetNodeId === nodeId) openPingModal(nodeId, true);

    const st = pingEffectiveStatus(state.pingResults[nodeId]);
    if (st === "blocked") {
      showToast(`${node.name} (${ip}) appears blocked in CN`, "error");
    } else if (st === "clean") {
      showToast(`${node.name}: ${formatPingInlineText(state.pingResults[nodeId])}`, "success");
    }
  }

  function openPingModal(nodeId, preserveScroll = false) {
    const pr = state.pingResults[nodeId];
    const node = state.nodes.find((n) => n.id === nodeId);
    if (!pr || !node) return;
    state.sheetMode = "ping";
    state.sheetNodeId = nodeId;
    const st = pingEffectiveStatus(pr);
    const pillMap = {
      clean: `<span class="pill pill-ok"><span class="pill-dot"></span>Reachable</span>`,
      partial: `<span class="pill pill-warn"><span class="pill-dot"></span>Partial</span>`,
      blocked: `<span class="pill pill-err"><span class="pill-dot"></span>GFW Blocked</span>`,
      port_closed: `<span class="pill pill-err"><span class="pill-dot"></span>Port Closed</span>`,
      loading: `<span class="pill pill-busy"><span class="pill-dot"></span>Probing</span>`,
      error: `<span class="pill pill-muted"><span class="pill-dot"></span>Error</span>`
    };

    const devTile = pr.device
      ? `<div class="probe-kpi">
          <div class="probe-kpi-top"><span class="probe-kpi-label">Local</span><span class="probe-badge ${pr.device.ok ? "ok" : "err"}">${pr.device.ok ? `${pr.device.ms}ms` : "Timeout"}</span></div>
          <div class="probe-kpi-sub">Your device · :${esc(pr.port || 443)}</div>
        </div>`
      : `<div class="probe-kpi">
          <div class="probe-kpi-top"><span class="probe-kpi-label">Local</span><span class="probe-badge busy">Testing</span></div>
          <div class="probe-kpi-sub">Your device · :${esc(pr.port || 443)}</div>
        </div>`;

    const hasGlobal = Boolean((pr.global_tcp && pr.global_tcp.port) || (pr.loading && pr.port));
    const globalTile = (pr.global_tcp && pr.global_tcp.port)
      ? `<div class="probe-kpi">
          <div class="probe-kpi-top"><span class="probe-kpi-label">Global</span><span class="probe-badge ${pr.global_tcp.ok ? "ok" : "err"}">${pr.global_tcp.ok ? `${pr.global_tcp.latency_ms}ms` : "Closed"}</span></div>
          <div class="probe-kpi-sub">Origin TCP · :${pr.global_tcp.port}</div>
        </div>`
      : (pr.loading && pr.port)
        ? `<div class="probe-kpi">
            <div class="probe-kpi-top"><span class="probe-kpi-label">Global</span><span class="probe-badge busy">Testing</span></div>
            <div class="probe-kpi-sub">Origin TCP · :${esc(pr.port)}</div>
          </div>`
        : "";

    const renderCnGrid = (block, emptyMsg) => {
      if (pr.loading) {
        return `<div class="probe-empty">Probing Mainland China ISPs...</div>`;
      }
      if (!block || !block.probes || !block.probes.length) {
        return `<div class="probe-empty">${esc((block && block.error) || emptyMsg)}</div>`;
      }
      return block.probes.map((p) => {
        const ispLine = p.ok && p.loss > 0 ? `${p.network} · ${p.loss}% loss` : p.network;
        return `
          <div class="probe-cell">
            <div class="probe-cell-top">
              <span class="probe-city">${esc(p.city)}</span>
              <span class="probe-badge ${p.ok ? "ok" : "err"}">${p.ok ? `${p.avg_ms}ms` : "Loss"}</span>
            </div>
            <div class="probe-isp">${esc(ispLine)}</div>
          </div>
        `;
      }).join("");
    };

    const fmtCnMeta = (block) => {
      if (pr.loading) return "Probing...";
      if (!block || !block.total) return "";
      const avg = block.avg_ms != null ? ` · avg ${block.avg_ms}ms` : "";
      return `${block.reachable}/${block.total}${avg}`;
    };

    const showRotateBtn = !pr.loading && node.can_operate && (st === "blocked" || st === "partial");
    openModal(`
      <div class="ping-head">
        <div class="ping-head-left">
          <h3 id="sheetTitle">Ping · ${esc(node.name)}</h3>
          <div class="ping-sub">${esc(pr.ip)}${pr.port ? `:${pr.port}` : ""}</div>
        </div>
        ${pillMap[st] || ""}
      </div>

      <div class="ping-modal-body">
        <div class="probe-kpi-grid ${hasGlobal ? "" : "single"}">${devTile}${globalTile}</div>

        <div class="probe-section-head">
          <span class="probe-section-title">China TCP (:${esc(pr.port || 443)})</span>
          <span class="probe-section-meta">${esc(fmtCnMeta(pr.cn_tcp))}</span>
        </div>
        <div class="probe-grid">${renderCnGrid(pr.cn_tcp, "No CN TCP probes")}</div>

        <div class="probe-section-head">
          <span class="probe-section-title">China ICMP Ping</span>
          <span class="probe-section-meta">${esc(fmtCnMeta(pr.cn_icmp))}</span>
        </div>
        <div class="probe-grid">${renderCnGrid(pr.cn_icmp, "No CN ICMP probes")}</div>

        <div class="field-hint" style="margin-top:10px">Tip: Turn off phone VPN for an accurate local device check. China probes always run from real Mainland ISPs.</div>
      </div>

      <div class="modal-actions">
        ${showRotateBtn
          ? `<button id="pingRotateBtn" class="btn btn-accent" type="button">Rotate IP Now</button>`
          : `<button id="pingRetestBtn" class="btn" type="button" ${pr.loading ? "disabled" : ""}>${pr.loading ? `${ICONS.spin}<span>Probing</span>` : "Re-test"}</button>`}
        <button class="btn btn-primary" type="button" data-sheet="close">Close</button>
      </div>
    `, "ping", preserveScroll);

    const retest = document.getElementById("pingRetestBtn");
    if (retest) retest.addEventListener("click", () => { runNodePing(nodeId); });
    const rot = document.getElementById("pingRotateBtn");
    if (rot) rot.addEventListener("click", () => { state.sheetMode = "confirm"; state.sheetNodeId = nodeId; renderRotateSheet(); });
  }

  /* ==================== OVERVIEW ==================== */

  function renderQuotaPanel(q) {
    if (!q) return "";
    const monthTag = fmtMonthLabel(q.month);
    if (q.error) {
      const tag = q.error_code === "unauthorized" ? "Unauthorized" : "Unavailable";
      return `
        <div class="quota-panel" title="${esc(q.error)}">
          <div class="quota-top">
            <span class="quota-label">Monthly Egress <span class="quota-month">${esc(monthTag)} UTC</span></span>
            <span class="quota-limit" style="font-size:12px;">${tag}</span>
          </div>
          <div class="quota-err-text">${esc(q.error)}</div>
        </div>
      `;
    }
    const used = Number(q.used_gb || 0);
    const limit = Number(q.limit_gb || 10000);
    const pct = Number(q.percent || 0);
    const overage = Number(q.overage_gb || 0);
    const remaining = Number(q.remaining_gb ?? Math.max(0, limit - used));
    const barPct = used > 0 ? Math.min(100, Math.max(1.8, pct)) : 0;
    const lvl = pct >= 90 ? "danger" : pct >= 75 ? "warn" : "";
    const pctText = pct > 0 && pct < 0.1 ? "<0.1%" : `${pct.toFixed(1)}%`;
    const skuSummary = (q.skus || []).map((s) => `${s.sku}: ${fmtTraffic(s.gb)}`).join(" / ");
    const tip = [
      skuSummary || "No outbound usage recorded this month",
      "OCI UTC calendar month billing (2-6h delay)",
      q.fetched_at ? `Fetched ${fmtShortTime(q.fetched_at)}` : ""
    ].filter(Boolean).join(" · ");

    const leftFoot = overage > 0 ? `Over free tier (${pctText})` : `${pctText} used`;
    const rightFoot = overage > 0 ? `${fmtTraffic(overage)} over` : `${fmtTraffic(remaining)} left`;

    return `
      <div class="quota-panel" title="${esc(tip)}">
        <div class="quota-top">
          <span class="quota-label">Monthly Egress <span class="quota-month">${esc(monthTag)} UTC</span></span>
          <span class="quota-value">${esc(fmtTraffic(used))} <span class="quota-limit">/ ${esc(fmtLimit(limit))}</span></span>
        </div>
        <div class="quota-track" role="progressbar" aria-valuenow="${Math.min(100, Math.round(pct))}" aria-valuemin="0" aria-valuemax="100">
          <div class="quota-fill ${lvl}" style="width:${barPct}%"></div>
        </div>
        <div class="quota-foot ${lvl}">
          <span>${esc(leftFoot)}</span>
          <span class="mono" style="font-size:11.5px;">${esc(rightFoot)}</span>
        </div>
      </div>
    `;
  }

  function buildNodeCardHtml(n) {
    const job = state.activeJobs[n.id];
    const isBusy = n.busy || (job && job.status === "running");

    let pill = `<span class="pill pill-warn"><span class="pill-dot"></span>Out of Sync</span>`;
    if (isBusy) {
      pill = `<span class="pill pill-busy"><span class="pill-dot"></span>Rotating</span>`;
    } else if (n.oci.error || n.xboard_error) {
      pill = `<span class="pill pill-err"><span class="pill-dot"></span>Error</span>`;
    } else if (n.in_sync) {
      pill = `<span class="pill pill-ok"><span class="pill-dot"></span>${n.has_panel ? "In Sync" : "Online"}</span>`;
    }

    const ociIp = n.oci.ip || "Unassigned";
    let bindingsBlock = "";
    if (n.has_panel) {
      const rows = (n.xboard_nodes || []).map((x) => {
        const mismatch = n.oci.ip && x.host !== n.oci.ip;
        return `
          <div class="binding-row">
            <div class="binding-left">
              <span class="proto-tag">${esc(x.type)}</span>
              <span class="binding-name">${esc(x.name)}</span>
            </div>
            <span class="binding-host ${mismatch ? "mismatch" : ""}">${esc(x.host || "Empty")}:${esc(x.port ?? "")}</span>
          </div>
        `;
      }).join("");
      bindingsBlock = `
        <div class="bindings">
          <div class="bindings-label">${esc(n.panel_name || "Panel")} Bindings</div>
          ${rows || `<div class="binding-row"><span style="color:var(--secondary)">No bound nodes</span></div>`}
        </div>
      `;
    } else {
      bindingsBlock = `
        <div class="bindings">
          <div class="bindings-label">Sync Target</div>
          <div class="binding-row">
            <div class="binding-left">
              <span class="proto-tag">OCI</span>
              <span class="binding-name" style="color:var(--secondary)">Standalone (no panel sync)</span>
            </div>
          </div>
        </div>
      `;
    }

    let errHtml = "";
    if (n.oci.error) errHtml += `<div class="alert-err">OCI Error: ${esc(n.oci.error)}</div>`;
    if (n.xboard_error) errHtml += `<div class="alert-err">Panel Error: ${esc(n.xboard_error)}</div>`;

    let miniBar = "";
    if (isBusy && job) {
      const prog = calcJobProgress(job);
      miniBar = `
        <button class="mini-progress" type="button" data-action="view-progress" data-id="${n.id}">
          <span class="mini-progress-left">${ICONS.spin}<span class="mini-progress-text">${esc(prog.label)}</span></span>
          <span class="mini-progress-link">Progress ›</span>
        </button>
      `;
    }

    let footerHtml = "";
    if (n.can_operate) {
      const rotateDisabled = isBusy || !!n.oci.error;
      const syncDisabled = isBusy || !n.oci.ip || !!n.oci.error;
      if (n.has_panel) {
        footerHtml = `
          <div class="card-actions">
            <button class="btn btn-primary" type="button" data-action="rotate" data-id="${n.id}" ${rotateDisabled ? "disabled" : ""}>
              ${isBusy ? ICONS.spin : ICONS.swap}<span>${isBusy ? "Rotating" : "Rotate IP"}</span>
            </button>
            <button class="btn" type="button" data-action="sync" data-id="${n.id}" ${syncDisabled ? "disabled" : ""}>
              ${ICONS.sync}<span>Sync Only</span>
            </button>
          </div>
        `;
      } else {
        footerHtml = `
          <div class="card-actions single">
            <button class="btn btn-primary" type="button" data-action="rotate" data-id="${n.id}" ${rotateDisabled ? "disabled" : ""}>
              ${isBusy ? ICONS.spin : ICONS.swap}<span>${isBusy ? "Rotating" : "Rotate Public IP"}</span>
            </button>
          </div>
        `;
      }
    } else {
      footerHtml = `<div class="readonly-foot">Read-only viewer access</div>`;
    }

    const pr = state.pingResults[n.id];
    const validPing = pr && pr.ip === n.oci.ip ? pr : null;
    const pingBtnCls = pingButtonClass(validPing);
    const pingStripHtml = buildPingStripHtml(n.id, validPing);

    return `
      <article class="node-card" data-node-id="${n.id}">
        <div class="node-head">
          <div>
            <h2 class="node-name">${esc(n.name)}</h2>
            <div class="node-sub">${esc(n.region)} · ${esc(n.oci.private_ip || "-")}</div>
          </div>
          ${pill}
        </div>
        <div class="ip-panel">
          <div class="ip-eyebrow">
            <span>OCI Public IP</span>
            <span class="ip-chips">${esc(n.oci.lifetime || "-")} · ${esc(n.oci.state || "-")}</span>
          </div>
          <div class="ip-main-row">
            <span class="ip-hero">${esc(ociIp)}</span>
            ${n.oci.ip ? `
              <div class="ip-btn-group">
                <button class="icon-copy" type="button" data-copy="${esc(n.oci.ip)}" aria-label="Copy public IP" title="Copy public IP">${ICONS.copy}</button>
                <button class="icon-copy ${pingBtnCls}" type="button" data-action="ping" data-id="${n.id}" aria-label="Ping reachability" title="Test reachability (Your device + China)" ${validPing && validPing.loading ? "disabled" : ""}>${validPing && validPing.loading ? ICONS.spin : ICONS.ping}</button>
              </div>
            ` : ""}
          </div>
          <div class="ping-slot" data-ping-slot="card" data-id="${n.id}">${pingStripHtml}</div>
        </div>
        ${renderQuotaPanel(n.quota)}
        ${bindingsBlock}
        ${errHtml}
        ${miniBar}
        ${footerHtml}
      </article>
    `;
  }

  function buildCompactListHtml(list, scrollKey = "__flat__") {
    const desktopRows = list.map((n) => {
      const job = state.activeJobs[n.id];
      const isBusy = n.busy || (job && job.status === "running");
      let pill = `<span class="pill pill-warn"><span class="pill-dot"></span>Out of Sync</span>`;
      if (isBusy) pill = `<span class="pill pill-busy"><span class="pill-dot"></span>Rotating</span>`;
      else if (n.oci.error || n.xboard_error) pill = `<span class="pill pill-err"><span class="pill-dot"></span>Error</span>`;
      else if (n.in_sync) pill = `<span class="pill pill-ok"><span class="pill-dot"></span>${n.has_panel ? "In Sync" : "Online"}</span>`;

      const q = n.quota || {};
      let quotaCell = `<span style="color:var(--tertiary);font-size:12px">${esc(q.error ? "Unavailable" : "-")}</span>`;
      if (q && !q.error && q.used_gb != null) {
        const pct = Number(q.percent || 0);
        const barPct = q.used_gb > 0 ? Math.min(100, Math.max(2, pct)) : 0;
        const lvl = pct >= 90 ? "danger" : pct >= 75 ? "warn" : "";
        quotaCell = `
          <div class="compact-quota">
            <div class="compact-quota-top">
              <span class="compact-quota-val">${esc(fmtTraffic(q.used_gb))} <span style="color:var(--tertiary);font-weight:400">/ ${esc(fmtLimit(q.limit_gb))}</span></span>
              <span class="compact-quota-pct">${pct > 0 && pct < 0.1 ? "<0.1%" : `${pct.toFixed(1)}%`}</span>
            </div>
            <div class="quota-track"><div class="quota-fill ${lvl}" style="width:${barPct}%"></div></div>
          </div>
        `;
      }

      const panelCell = n.has_panel
        ? `<div style="font-size:12.5px">${esc(n.panel_name || "Panel")}</div><div style="color:var(--tertiary);font-size:11.5px">${(n.xboard_nodes || []).map((x) => `${esc(x.type)}#${x.id}`).join(", ") || "-"}</div>`
        : `<span class="proto-tag">OCI-ONLY</span>`;

      let actionCell = `<span style="font-size:12px;color:var(--tertiary)">Read-only</span>`;
      if (n.can_operate) {
        if (isBusy && job) {
          actionCell = `<button class="btn btn-sm" type="button" data-action="view-progress" data-id="${n.id}">${ICONS.spin}<span>Progress</span></button>`;
        } else {
          const rotDis = isBusy || !!n.oci.error;
          const synDis = isBusy || !n.oci.ip || !!n.oci.error;
          actionCell = `
            <div class="row-actions">
              <button class="btn btn-sm btn-primary" type="button" data-action="rotate" data-id="${n.id}" ${rotDis ? "disabled" : ""}>Rotate</button>
              ${n.has_panel ? `<button class="btn btn-sm" type="button" data-action="sync" data-id="${n.id}" ${synDis ? "disabled" : ""}>Sync</button>` : ""}
            </div>
          `;
        }
      }

      const pr = state.pingResults[n.id];
      const validPing = pr && pr.ip === n.oci.ip ? pr : null;
      const pingBtnCls = pingButtonClass(validPing);
      const compactPingTag = buildCompactPingTagHtml(n.id, validPing);

      return `
        <tr data-node-id="${n.id}">
          <td class="nowrap">
            <div class="compact-node-name">${esc(n.name)}</div>
            <div style="color:var(--secondary);font-size:11.5px">${esc(n.region)} · ${esc(n.oci.private_ip || "-")}</div>
          </td>
          <td class="nowrap">
            <div class="compact-ip-stack">
              <div class="compact-ip-cell">
                <span class="compact-ip-text">${esc(n.oci.ip || "Unassigned")}</span>
                ${n.oci.ip ? `
                  <button class="icon-copy icon-copy-sm" type="button" data-copy="${esc(n.oci.ip)}" aria-label="Copy IP" title="Copy IP">${ICONS.copy}</button>
                  <button class="icon-copy icon-copy-sm ${pingBtnCls}" type="button" data-action="ping" data-id="${n.id}" aria-label="Ping reachability" title="Test reachability (Device + China)" ${validPing && validPing.loading ? "disabled" : ""}>${validPing && validPing.loading ? ICONS.spin : ICONS.ping}</button>
                ` : ""}
              </div>
              <div class="ping-slot" data-ping-slot="desktop" data-id="${n.id}">${compactPingTag}</div>
            </div>
          </td>
          <td>${quotaCell}</td>
          <td class="nowrap">${panelCell}</td>
          <td class="nowrap">${pill}</td>
          <td class="nowrap">${actionCell}</td>
        </tr>
      `;
    }).join("");

    const mobileRows = list.map((n) => {
      const job = state.activeJobs[n.id];
      const isBusy = n.busy || (job && job.status === "running");
      let pill = `<span class="pill pill-warn"><span class="pill-dot"></span>Out of Sync</span>`;
      if (isBusy) pill = `<span class="pill pill-busy"><span class="pill-dot"></span>Rotating</span>`;
      else if (n.oci.error || n.xboard_error) pill = `<span class="pill pill-err"><span class="pill-dot"></span>Error</span>`;
      else if (n.in_sync) pill = `<span class="pill pill-ok"><span class="pill-dot"></span>${n.has_panel ? "In Sync" : "Online"}</span>`;

      const q = n.quota || {};
      const qLine = (q && !q.error && q.used_gb != null)
        ? `${fmtTraffic(q.used_gb)} / ${fmtLimit(q.limit_gb)} (${Number(q.percent || 0).toFixed(1)}%)`
        : (q.error ? "Quota unavailable" : "-");

      const pr = state.pingResults[n.id];
      const validPing = pr && pr.ip === n.oci.ip ? pr : null;
      const pingBtnCls = pingButtonClass(validPing);
      const pingStrip = buildPingStripHtml(n.id, validPing);

      const rotDis = isBusy || !!n.oci.error;
      const synDis = isBusy || !n.oci.ip || !!n.oci.error;
      let actRow = `<div class="readonly-foot" style="padding:0;text-align:left">Read-only access</div>`;
      if (n.can_operate) {
        if (isBusy && job) {
          actRow = `<div class="cm-actions single"><button class="btn btn-sm" type="button" data-action="view-progress" data-id="${n.id}">${ICONS.spin}<span>View Progress</span></button></div>`;
        } else if (n.has_panel) {
          actRow = `
            <div class="cm-actions">
              <button class="btn btn-primary" type="button" data-action="rotate" data-id="${n.id}" ${rotDis ? "disabled" : ""}>${ICONS.swap}<span>Rotate IP</span></button>
              <button class="btn" type="button" data-action="sync" data-id="${n.id}" ${synDis ? "disabled" : ""}>${ICONS.sync}<span>Sync Only</span></button>
            </div>
          `;
        } else {
          actRow = `<div class="cm-actions single"><button class="btn btn-primary" type="button" data-action="rotate" data-id="${n.id}" ${rotDis ? "disabled" : ""}>${ICONS.swap}<span>Rotate Public IP</span></button></div>`;
        }
      }

      return `
        <div class="compact-mobile-item" data-node-id="${n.id}">
          <div class="hm-top">
            <div style="min-width:0">
              <div class="hm-node">${esc(n.name)}</div>
              <div class="hm-meta"><span>${esc(n.region)}</span><span>·</span><span>${esc(qLine)}</span></div>
            </div>
            ${pill}
          </div>
          <div class="cm-ip-row">
            <span class="cm-ip">${esc(n.oci.ip || "Unassigned")}</span>
            ${n.oci.ip ? `
              <div class="ip-btn-group">
                <button class="icon-copy" type="button" data-copy="${esc(n.oci.ip)}" aria-label="Copy IP">${ICONS.copy}</button>
                <button class="icon-copy ${pingBtnCls}" type="button" data-action="ping" data-id="${n.id}" aria-label="Ping reachability" ${validPing && validPing.loading ? "disabled" : ""}>${validPing && validPing.loading ? ICONS.spin : ICONS.ping}</button>
              </div>
            ` : ""}
          </div>
          <div class="ping-slot" data-ping-slot="mobile" data-id="${n.id}">${pingStrip}</div>
          ${actRow}
        </div>
      `;
    }).join("");

    const desktopScrollCls = list.length > 3 ? "v-scroll-3 nodes-vscroll" : "table-scroll-box";
    const mobileScrollCls = list.length > 3 ? "nodes-list-scroll-mobile" : "";
    const kAttr = `data-scroll-key="${esc(scrollKey)}"`;
    return `
      <section class="data-card desktop-table">
        <div class="${desktopScrollCls}" ${kAttr}>
          <table>
            <thead><tr><th>Node</th><th>Public IP</th><th>Monthly Egress</th><th>Panel</th><th>Status</th><th>Actions</th></tr></thead>
            <tbody>${desktopRows}</tbody>
          </table>
        </div>
      </section>
      <div class="scroll-shell mobile-list-shell" data-vscroll-shell="nodes" ${kAttr}>
        <section class="mobile-list ${mobileScrollCls}">${mobileRows}</section>
        <div class="v-rail" aria-hidden="true"><div class="v-thumb"></div></div>
        <div class="scroll-fade-bottom" aria-hidden="true"></div>
      </div>
    `;
  }

  function captureNodesScrollState() {
    const saved = { h: {}, vd: {}, vm: {} };
    els.nodesContainer.querySelectorAll("[data-hscroll-block]").forEach((block) => {
      const key = block.dataset.scrollKey || "__flat__";
      const scroller = block.querySelector(".grid.grid-scroll, .grid.grid-scroll-mobile");
      if (scroller) saved.h[key] = scroller.scrollLeft;
    });
    els.nodesContainer.querySelectorAll(".v-scroll-3.nodes-vscroll").forEach((scroller) => {
      const key = scroller.dataset.scrollKey || "__flat__";
      saved.vd[key] = scroller.scrollTop;
    });
    els.nodesContainer.querySelectorAll('[data-vscroll-shell="nodes"]').forEach((shell) => {
      const key = shell.dataset.scrollKey || "__flat__";
      const scroller = shell.querySelector(".nodes-list-scroll-mobile");
      if (scroller) saved.vm[key] = scroller.scrollTop;
    });
    return saved;
  }

  function restoreNodesScrollState(saved) {
    if (!saved) return;
    els.nodesContainer.querySelectorAll("[data-hscroll-block]").forEach((block) => {
      const key = block.dataset.scrollKey || "__flat__";
      const left = saved.h[key];
      const scroller = block.querySelector(".grid.grid-scroll, .grid.grid-scroll-mobile");
      if (scroller && left > 0) {
        scroller.style.scrollSnapType = "none";
        scroller.scrollLeft = left;
        syncHScrollBlock(block);
        requestAnimationFrame(() => {
          scroller.scrollLeft = left;
          scroller.style.scrollSnapType = "";
          syncHScrollBlock(block);
        });
      }
    });
    els.nodesContainer.querySelectorAll(".v-scroll-3.nodes-vscroll").forEach((scroller) => {
      const key = scroller.dataset.scrollKey || "__flat__";
      if (saved.vd[key] > 0) scroller.scrollTop = saved.vd[key];
    });
    els.nodesContainer.querySelectorAll('[data-vscroll-shell="nodes"]').forEach((shell) => {
      const key = shell.dataset.scrollKey || "__flat__";
      const scroller = shell.querySelector(".nodes-list-scroll-mobile");
      if (scroller && saved.vm[key] > 0) {
        scroller.scrollTop = saved.vm[key];
        syncVScrollShell(shell);
      }
    });
  }

  function renderNodes(preserveScroll = true) {
    const savedScroll = preserveScroll ? captureNodesScrollState() : null;
    const total = state.nodes.length;
    if (!total) {
      els.syncSummary.textContent = "No managed nodes";
      const hint = state.user.role === "admin"
        ? `No managed nodes configured yet. Switch to <b>Admin → Nodes</b> to add your first Oracle node.`
        : `No nodes are currently assigned to your account.`;
      els.nodesContainer.innerHTML = `<section class="data-card"><div class="empty-state">${hint}</div></section>`;
      return;
    }

    const okCount = state.nodes.filter((n) => n.in_sync && !n.oci.error && !n.xboard_error).length;
    els.syncSummary.textContent = okCount === total
      ? `All ${total} node${total > 1 ? "s" : ""} healthy`
      : `${okCount} / ${total} nodes in sync`;

    const q = state.searchQuery.trim().toLowerCase();
    const filtered = q
      ? state.nodes.filter((n) => {
          const hay = [n.name, n.key, n.region, n.oci.ip, n.oci.private_ip, n.panel_name]
            .filter(Boolean)
            .join(" ")
            .toLowerCase();
          return hay.includes(q);
        })
      : state.nodes;

    if (!filtered.length) {
      els.nodesContainer.innerHTML = `<section class="data-card"><div class="empty-state">No nodes match "${esc(state.searchQuery)}"</div></section>`;
      return;
    }

    const renderBlock = (list, scrollKey = "__flat__") => {
      if (state.layoutMode === "list") return buildCompactListHtml(list, scrollKey);
      if (list.length > 1) {
        const cls = list.length > 3 ? "grid grid-scroll" : "grid grid-scroll-mobile";
        return `
          <div data-hscroll-block="1" data-scroll-key="${esc(scrollKey)}">
            <section class="${cls}">${list.map(buildNodeCardHtml).join("")}</section>
            <div class="h-rail-wrap" aria-hidden="true"><div class="h-rail"><div class="h-thumb"></div></div></div>
          </div>
        `;
      }
      return `<section class="grid">${list.map(buildNodeCardHtml).join("")}</section>`;
    };

    if (state.groupBy === "none") {
      els.nodesContainer.innerHTML = renderBlock(filtered, "__flat__");
      restoreNodesScrollState(savedScroll);
      bindAllCustomScrollRails();
      return;
    }

    const groups = new Map();
    for (const n of filtered) {
      const gKey = state.groupBy === "panel"
        ? (n.has_panel ? (n.panel_name || "Panel") : "Standalone OCI")
        : (n.region || "Unknown Region");
      if (!groups.has(gKey)) groups.set(gKey, []);
      groups.get(gKey).push(n);
    }

    els.nodesContainer.innerHTML = Array.from(groups.entries()).map(([label, list]) => {
      const ok = list.filter((x) => x.in_sync && !x.oci.error && !x.xboard_error).length;
      const healthText = ok === list.length ? "All healthy" : `${ok}/${list.length} synced`;
      return `
        <div class="node-group">
          <div class="group-head">
            <span class="group-title">${esc(label)} <span class="group-count">${list.length}</span></span>
            <span class="section-note" style="font-size:12px">${esc(healthText)}</span>
          </div>
          ${renderBlock(list, label)}
        </div>
      `;
    }).join("");
    restoreNodesScrollState(savedScroll);
    bindAllCustomScrollRails();
  }

  function formatActionLabel(act) {
    const map = {
      rotate: "Rotate IP",
      sync: "Sync Only",
      node_create: "Add Node",
      node_update: "Edit Node",
      node_delete: "Delete Node",
      key_generate: "Generate Key",
      key_import: "Import Key",
      key_update: "Rename Key",
      key_delete: "Delete Key",
      panel_create: "Add Panel",
      panel_update: "Edit Panel",
      panel_delete: "Delete Panel",
      user_create: "Add User",
      user_update: "Edit User",
      user_delete: "Delete User",
      change_password: "Password",
      system_update: "System",
      system_setup: "Setup"
    };
    return map[act] || act;
  }

  function buildHistoryUrl() {
    const f = state.historyFilters;
    const params = new URLSearchParams();
    params.set("limit", String(f.limit || 30));
    if (f.action && f.action !== "all") params.set("action", f.action);
    if (f.status && f.status !== "all") params.set("status", f.status);
    if (f.nodeId) params.set("node_id", String(f.nodeId));
    if (f.q && f.q.trim()) params.set("q", f.q.trim());
    return `/api/history?${params.toString()}`;
  }

  function hasActiveHistoryFilter() {
    const f = state.historyFilters;
    return f.action !== "all" || f.status !== "all" || Boolean(f.nodeId) || Boolean(f.q.trim());
  }

  function syncHistoryNodeOptions() {
    const current = state.historyFilters.nodeId;
    const opts = [`<option value="">Node: All</option>`].concat(
      state.nodes.map((n) => `<option value="${n.id}" ${String(n.id) === String(current) ? "selected" : ""}>${esc(n.name)}</option>`)
    );
    els.historyNodeFilter.innerHTML = opts.join("");
  }

  async function loadHistoryOnly(preserveScroll = false) {
    try {
      const res = await apiFetch(buildHistoryUrl());
      renderHistory(res.items || [], res.total ?? (res.items || []).length, preserveScroll);
    } catch (err) {
      showToast(err.message || "Failed to filter activity log", "error");
    }
  }

  function renderHistory(items, total = null, preserveScroll = true) {
    const deskScroller = document.querySelector(".history-scroll .v-scroll-3");
    const savedDeskTop = (preserveScroll && deskScroller) ? deskScroller.scrollTop : 0;
    const savedMobTop = (preserveScroll && els.historyMobile) ? els.historyMobile.scrollTop : 0;

    state.history = items || [];
    state.historyTotal = total != null ? Number(total) : state.history.length;
    const filtered = hasActiveHistoryFilter();
    els.historyResetBtn.classList.toggle("hidden", !filtered);

    if (state.historyTotal === 0) {
      els.historyCount.textContent = filtered ? "0 matching events" : "No events";
    } else if (state.history.length < state.historyTotal) {
      els.historyCount.textContent = `Showing ${state.history.length} of ${state.historyTotal}`;
    } else {
      els.historyCount.textContent = `${state.historyTotal} event${state.historyTotal === 1 ? "" : "s"}`;
    }

    const canLoadMore = state.history.length < state.historyTotal && state.historyFilters.limit < 200;
    els.historyMoreWrap.classList.toggle("hidden", !canLoadMore);

    if (!state.history.length) {
      const emptyMsg = filtered ? "No events match current filters" : "No activity yet";
      els.historyDesktop.innerHTML = `<tr><td colspan="8" class="empty-state">${emptyMsg}</td></tr>`;
      els.historyMobile.innerHTML = `<div class="empty-state">${emptyMsg}</div>`;
      return;
    }

    els.historyDesktop.innerHTML = state.history.map((it) => {
      const pillCls = it.status === "success" ? "pill-ok" : it.status === "warning" ? "pill-warn" : "pill-err";
      const pillLabel = it.status === "success" ? "Success" : it.status === "warning" ? "Warning" : "Failed";
      const changeCol = (it.old_ip || it.new_ip)
        ? `${esc(it.old_ip || "-")}<span class="ip-arrow">→</span>${esc(it.new_ip || "-")}`
        : `<span style="color:var(--tertiary)">-</span>`;
      const dur = it.duration_ms ? `${(it.duration_ms / 1000).toFixed(1)}s` : "-";
      return `
        <tr>
          <td class="mono nowrap" style="color:var(--secondary)">${fmtTime(it.created_at)}</td>
          <td class="nowrap" style="color:var(--secondary)">${esc(it.actor_username || "system")}</td>
          <td class="nowrap" style="font-weight:500">${esc(it.node_name || it.target_type || "-")}</td>
          <td class="nowrap" style="color:var(--secondary)">${esc(formatActionLabel(it.action))}</td>
          <td class="mono nowrap">${changeCol}</td>
          <td class="nowrap"><span class="pill ${pillCls}"><span class="pill-dot"></span>${pillLabel}</span></td>
          <td class="mono nowrap" style="color:var(--secondary)">${dur}</td>
          <td style="color:var(--secondary);max-width:240px;word-break:break-word;">${esc(it.message || "")}</td>
        </tr>
      `;
    }).join("");

    els.historyMobile.innerHTML = state.history.map((it) => {
      const pillCls = it.status === "success" ? "pill-ok" : it.status === "warning" ? "pill-warn" : "pill-err";
      const pillLabel = it.status === "success" ? "Success" : it.status === "warning" ? "Warning" : "Failed";
      const dur = it.duration_ms ? `${(it.duration_ms / 1000).toFixed(1)}s` : "";
      const ipLine = (it.old_ip || it.new_ip)
        ? `<div class="hm-ips"><span class="hm-old">${esc(it.old_ip || "-")}</span><span class="ip-arrow">→</span><span class="hm-new">${esc(it.new_ip || "-")}</span></div>`
        : "";
      return `
        <div class="hm-item">
          <div class="hm-top">
            <div class="hm-title">
              <span class="hm-node">${esc(it.node_name || it.target_type || "-")}</span>
              <span class="hm-act">${esc(formatActionLabel(it.action))}</span>
            </div>
            <span class="pill ${pillCls}"><span class="pill-dot"></span>${pillLabel}</span>
          </div>
          ${ipLine}
          <div class="hm-meta">
            <span>${esc(it.actor_username || "system")}</span>
            <span>·</span>
            <span class="mono">${fmtCompactTime(it.created_at)}</span>
            ${dur ? `<span>·</span><span class="mono">${dur}</span>` : ""}
          </div>
          ${it.message ? `<div class="hm-msg">${esc(it.message)}</div>` : ""}
        </div>
      `;
    }).join("");
    if (deskScroller) deskScroller.scrollTop = preserveScroll ? savedDeskTop : 0;
    if (els.historyMobile) els.historyMobile.scrollTop = preserveScroll ? savedMobTop : 0;
    const histShell = document.querySelector('[data-vscroll-shell="history"]');
    if (histShell) syncVScrollShell(histShell);
    bindAllCustomScrollRails();
  }

  /* ==================== ROTATE SHEETS ==================== */

  function renderRotateSheet() {
    if (state.sheetMode === "confirm") {
      const node = state.nodes.find((n) => n.id === state.sheetNodeId);
      if (!node) { closeSheet(); return; }
      const xbNames = node.has_panel
        ? ((node.xboard_nodes || []).map((x) => `${x.name} (${x.type}#${x.id})`).join(", ") || "None")
        : "Standalone (OCI-only)";
      openModal(`
        <div class="modal-head"><h3 id="sheetTitle">Rotate Public IP</h3></div>
        <p class="modal-desc">A new Reserved IP will be allocated and hot-swapped onto this node, then the previous IP will be released${node.has_panel ? " and synced to the attached panel" : ""}.</p>
        <div class="modal-summary">
          <div class="ms-row"><span class="ms-k">Node</span><span class="ms-v">${esc(node.name)}</span></div>
          <div class="ms-row"><span class="ms-k">Region</span><span class="ms-v">${esc(node.region)}</span></div>
          <div class="ms-row"><span class="ms-k">Current IP</span><span class="ms-v">${esc(node.oci.ip || "None")}</span></div>
          <div class="ms-row"><span class="ms-k">Sync Target</span><span class="ms-v">${esc(xbNames)}</span></div>
        </div>
        <div class="modal-actions">
          <button class="btn" type="button" data-sheet="close">Cancel</button>
          <button class="btn btn-accent" type="button" data-sheet="confirm-rotate">Confirm Rotation</button>
        </div>
      `);
      return;
    }

    if (state.sheetMode === "progress") {
      const job = state.activeJobs[state.sheetNodeId];
      if (!job) { closeSheet(); return; }
      const prog = calcJobProgress(job);
      let pill = `<span class="pill pill-busy"><span class="pill-dot"></span>Running</span>`;
      let fillCls = "";
      let titleText = `Rotating · ${job.node_name}`;
      if (job.status === "success") {
        pill = `<span class="pill pill-ok"><span class="pill-dot"></span>Done</span>`;
        fillCls = "done";
        titleText = `Completed · ${job.node_name}`;
      } else if (job.status === "error") {
        pill = `<span class="pill pill-err"><span class="pill-dot"></span>Failed</span>`;
        fillCls = "error";
        titleText = `Failed · ${job.node_name}`;
      }

      const stepRows = (job.steps || []).map((s) => `
        <div class="step-item st-${esc(s.status)}">
          <span class="step-indicator si-${esc(s.status)}">${stepSvg(s.status)}</span>
          <div style="min-width:0">
            <div class="step-title">${esc(s.label)}</div>
            ${s.detail ? `<div class="step-desc">${esc(s.detail)}</div>` : ""}
          </div>
        </div>
      `).join("");

      let resultBlock = "";
      if (job.status === "success") {
        resultBlock = `<div class="result-banner"><span class="result-ips">${esc(job.old_ip || "None")} → ${esc(job.new_ip)}</span><span class="result-dur">${(job.duration_ms / 1000).toFixed(1)}s</span></div>`;
      } else if (job.status === "error") {
        resultBlock = `<div class="alert-err" style="margin-bottom:16px;">${esc(job.error || "Execution failed")}</div>`;
      }

      let actionsHtml = "";
      if (job.status === "running") {
        actionsHtml = `<div class="modal-actions single"><button class="btn" type="button" data-sheet="close">Run in Background</button></div>`;
      } else if (job.status === "success" && job.new_ip) {
        actionsHtml = `<div class="modal-actions"><button class="btn" type="button" data-sheet="copy-new" data-ip="${esc(job.new_ip)}">${ICONS.copy}<span>Copy New IP</span></button><button class="btn btn-primary" type="button" data-sheet="close">Done</button></div>`;
      } else {
        actionsHtml = `<div class="modal-actions single"><button class="btn btn-primary" type="button" data-sheet="close">Close</button></div>`;
      }

      openModal(`
        <div class="modal-head"><h3 id="sheetTitle">${esc(titleText)}</h3>${pill}</div>
        <div class="progress-track"><div class="progress-fill ${fillCls}" style="width:${prog.pct}%"></div></div>
        <div class="stepper">${stepRows}</div>
        ${resultBlock}
        ${actionsHtml}
      `, false, true);
    }
  }

  function startPollingJob(nodeId, jobId) {
    if (state.pollTimers[nodeId]) clearInterval(state.pollTimers[nodeId]);
    const pollOnce = async () => {
      try {
        const data = await apiFetch(`/api/jobs/${encodeURIComponent(jobId)}`);
        const job = data.job;
        state.activeJobs[nodeId] = job;
        if (state.sheetMode === "progress" && state.sheetNodeId === nodeId) renderRotateSheet();
        renderNodes();
        if (job.status !== "running") {
          clearInterval(state.pollTimers[nodeId]);
          delete state.pollTimers[nodeId];
          if (job.status === "success") {
            showToast(`${job.node_name} switched to ${job.new_ip}`, "success");
          } else {
            showToast(`${job.node_name} failed: ${job.error || "Unknown error"}`, "error");
          }
          await loadOverview(false);
          if (state.sheetMode === "progress" && state.sheetNodeId === nodeId) renderRotateSheet();
        }
      } catch (err) {
        clearInterval(state.pollTimers[nodeId]);
        delete state.pollTimers[nodeId];
        showToast(err.message || "Failed to poll job status", "error");
      }
    };
    pollOnce();
    state.pollTimers[nodeId] = setInterval(pollOnce, 800);
  }

  async function loadOverview(forceQuota = false) {
    els.refreshBtn.disabled = true;
    els.refreshIcon.classList.add("spin-svg");
    try {
      const [nodesRes, histRes] = await Promise.all([
        apiFetch(forceQuota ? "/api/nodes?refresh_quota=1" : "/api/nodes"),
        apiFetch(buildHistoryUrl())
      ]);
      state.nodes = nodesRes.nodes || [];
      for (const n of state.nodes) {
        if (n.active_job_id && !state.pollTimers[n.id]) {
          startPollingJob(n.id, n.active_job_id);
        }
      }
      syncHistoryNodeOptions();
      renderNodes();
      renderHistory(histRes.items || [], histRes.total ?? (histRes.items || []).length);
      els.lastUpdated.textContent = `Updated ${fmtShortTime(nodesRes.server_time)}`;
    } catch (err) {
      showToast(err.message || "Failed to refresh status", "error");
    } finally {
      els.refreshBtn.disabled = false;
      els.refreshIcon.classList.remove("spin-svg");
    }
  }

  /* ==================== ACCOUNT MODAL ==================== */

  function openAccountModal() {
    const u = state.user;
    const scopeText = (u.role === "admin" || u.all_nodes)
      ? "All managed nodes"
      : `${(u.node_ids || []).length} assigned node(s)`;
    openModal(`
      <div class="modal-head"><h3 id="sheetTitle">Account Settings</h3>${roleBadgeHtml(u.role)}</div>
      <div class="modal-summary">
        <div class="ms-row"><span class="ms-k">Account</span><span class="ms-v">${esc(u.username)}</span></div>
        <div class="ms-row"><span class="ms-k">Display Name</span><span class="ms-v">${esc(u.display_name || "-")}</span></div>
        <div class="ms-row"><span class="ms-k">Node Access</span><span class="ms-v">${esc(scopeText)}</span></div>
      </div>
      <form id="pwForm">
        <div class="field">
          <label for="curPw">Current Password</label>
          <input id="curPw" class="input" type="password" required autocomplete="current-password" />
        </div>
        <div class="field">
          <label for="newPw">New Password (min 8 chars)</label>
          <input id="newPw" class="input" type="password" required minlength="8" autocomplete="new-password" />
        </div>
        <div class="field">
          <label for="newPw2">Confirm New Password</label>
          <input id="newPw2" class="input" type="password" required minlength="8" autocomplete="new-password" />
        </div>
        <div id="pwErr" class="alert-err hidden"></div>
        <div class="modal-actions">
          <button class="btn" type="button" data-sheet="close">Close</button>
          <button id="pwSubmit" class="btn btn-primary" type="submit">Update Password</button>
        </div>
      </form>
    `);

    document.getElementById("pwForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("pwErr");
      errEl.classList.add("hidden");
      const curPw = document.getElementById("curPw").value;
      const newPw = document.getElementById("newPw").value;
      const newPw2 = document.getElementById("newPw2").value;
      if (newPw !== newPw2) {
        errEl.textContent = "New passwords do not match.";
        errEl.classList.remove("hidden");
        return;
      }
      const btn = document.getElementById("pwSubmit");
      btn.disabled = true;
      btn.textContent = "Updating...";
      try {
        await apiFetch("/api/me/password", {
          method: "POST",
          body: { current_password: curPw, new_password: newPw }
        });
        closeSheet();
        showToast("Password updated (other sessions signed out)", "success");
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove("hidden");
      } finally {
        btn.disabled = false;
        btn.textContent = "Update Password";
      }
    });
  }

  /* ==================== ADMIN CONSOLE ==================== */

  async function loadAdminData() {
    els.refreshBtn.disabled = true;
    els.refreshIcon.classList.add("spin-svg");
    try {
      const [nodesRes, keysRes, panelsRes, usersRes, sysRes] = await Promise.all([
        apiFetch("/api/admin/nodes"),
        apiFetch("/api/admin/keys"),
        apiFetch("/api/admin/panels"),
        apiFetch("/api/admin/users"),
        apiFetch("/api/admin/system")
      ]);
      state.adminData = {
        nodes: nodesRes.items || [],
        keys: keysRes.items || [],
        panels: panelsRes.items || [],
        users: usersRes.items || [],
        system: sysRes
      };
      renderAdminTab();
    } catch (err) {
      showToast(err.message || "Failed to load admin data", "error");
    } finally {
      els.refreshBtn.disabled = false;
      els.refreshIcon.classList.remove("spin-svg");
    }
  }

  function renderAdminTab(scrollTab = false) {
    els.adminSubtabs.querySelectorAll(".subtab").forEach((b) => {
      const active = b.dataset.subtab === state.adminTab;
      b.classList.toggle("active", active);
      if (scrollTab && active && typeof b.scrollIntoView === "function") {
        b.scrollIntoView({ behavior: "smooth", inline: "center", block: "nearest" });
      }
    });
    if (state.adminTab === "nodes") renderAdminNodes();
    else if (state.adminTab === "keys") renderAdminKeys();
    else if (state.adminTab === "panels") renderAdminPanels();
    else if (state.adminTab === "users") renderAdminUsers();
    else if (state.adminTab === "system") renderAdminSystem();
  }

  /* ---- Admin: Nodes ---- */

  function renderAdminNodes() {
    const items = state.adminData.nodes;
    const rowsDesktop = items.length ? items.map((n) => {
      const bindLabel = n.panel_id
        ? `${esc(n.panel_name || "Panel")} (${(n.panel_bindings || []).map((b) => `${b.type}#${b.id}`).join(", ") || "none"})`
        : `<span style="color:var(--tertiary)">OCI-only</span>`;
      return `
        <tr>
          <td class="nowrap">
            <div style="font-weight:700">${esc(n.name)}</div>
            <div class="mono" style="color:var(--tertiary);font-size:11.5px">${esc(n.slug)}</div>
          </td>
          <td class="mono nowrap">${esc(n.oci_region)}</td>
          <td class="nowrap">${esc(n.oci_key_name)}</td>
          <td class="mono nowrap">${esc(fmtLimit(n.quota_limit_gb))}</td>
          <td style="font-size:12.5px;color:var(--secondary)">${bindLabel}</td>
          <td class="nowrap">
            <div class="row-actions">
              <button class="btn btn-sm" type="button" data-admin="edit-node" data-id="${n.id}">Edit</button>
              <button class="btn btn-sm btn-danger" type="button" data-admin="del-node" data-id="${n.id}">Delete</button>
            </div>
          </td>
        </tr>
      `;
    }).join("") : `<tr><td colspan="6" class="empty-state">No Oracle nodes configured yet</td></tr>`;

    const rowsMobile = items.length ? items.map((n) => `
      <div class="hm-item">
        <div class="hm-top">
          <span class="hm-node">${esc(n.name)}</span>
          <span class="hm-act">${esc(n.oci_region)}</span>
        </div>
        <div class="hm-meta">
          <span>Key: ${esc(n.oci_key_name)}</span><span>·</span>
          <span>Quota: ${esc(fmtLimit(n.quota_limit_gb))}</span>
        </div>
        <div class="hm-msg">${n.panel_id ? `${esc(n.panel_name)} · ${(n.panel_bindings || []).map((b) => `${b.type}#${b.id}`).join(", ")}` : "Standalone OCI-only"}</div>
        <div class="row-actions" style="margin-top:4px">
          <button class="btn btn-sm" type="button" data-admin="edit-node" data-id="${n.id}">Edit</button>
          <button class="btn btn-sm btn-danger" type="button" data-admin="del-node" data-id="${n.id}">Delete</button>
        </div>
      </div>
    `).join("") : `<div class="empty-state">No Oracle nodes configured yet</div>`;

    els.adminContent.innerHTML = `
      <div class="section-bar">
        <div>
          <h2 class="section-title">Managed Oracle Nodes</h2>
          <span class="section-note">Add, edit, or remove OCI nodes and attach them to any proxy panel</span>
        </div>
        <button class="btn btn-primary" type="button" data-admin="add-node">${ICONS.plus}<span>Add Node</span></button>
      </div>
      <section class="data-card desktop-table">
        <table>
          <thead><tr><th>Node</th><th>Region</th><th>OCI Key</th><th>Monthly Quota</th><th>Panel Sync</th><th>Actions</th></tr></thead>
          <tbody>${rowsDesktop}</tbody>
        </table>
      </section>
      <section class="mobile-list">${rowsMobile}</section>
    `;
  }

  function openNodeModal(node = null) {
    const keys = state.adminData.keys;
    if (!keys.length) {
      showToast("Add or generate an OCI API Key first under OCI Keys", "error");
      state.adminTab = "keys";
      renderAdminTab();
      return;
    }
    const panels = state.adminData.panels.filter((p) => p.is_enabled);
    state.fetchedPanelNodes = [];
    state.modalBindings = JSON.parse(JSON.stringify(node ? (node.panel_bindings || []) : []));

    const defaultQuota = (state.adminData.system && state.adminData.system.settings && state.adminData.system.settings.default_quota_gb) || 10000;
    const keyOpts = keys.map((k) =>
      `<option value="${k.id}" ${node && node.oci_key_id === k.id ? "selected" : ""}>${esc(k.name)} (${esc(k.fingerprint.slice(0, 14))}...)</option>`
    ).join("");
    const panelOpts = [`<option value="">None (OCI-only standalone)</option>`].concat(
      panels.map((p) => `<option value="${p.id}" ${node && node.panel_id === p.id ? "selected" : ""}>${esc(p.name)} (${p.type === "xboard_docker" ? "Docker" : "Remote API"})</option>`)
    ).join("");

    openModal(`
      <div class="modal-head"><h3 id="sheetTitle">${node ? `Edit Node · ${esc(node.name)}` : "Add Oracle Node"}</h3></div>

      <div class="sub-box">
        <div class="sub-box-head">
          <span>Quick Paste OCI Config Preview</span>
          <button id="parseOciBtn" class="btn btn-sm" type="button">Parse</button>
        </div>
        <textarea id="ociPasteBox" class="textarea" style="min-height:66px" placeholder="Paste [DEFAULT] user=... fingerprint=... tenancy=... region=... and optional ocid1.privateip..."></textarea>
      </div>

      <form id="nodeForm">
        <div class="form-grid">
          <div class="field">
            <label for="nName">Node Name</label>
            <input id="nName" class="input" required value="${esc(node ? node.name : "")}" placeholder="JP-Tokyo" />
          </div>
          <div class="field">
            <label for="nSlug">Slug (optional)</label>
            <input id="nSlug" class="input" value="${esc(node ? node.slug : "")}" placeholder="jp-tokyo" />
          </div>
        </div>

        <div class="form-grid">
          <div class="field">
            <label for="nKeyId">OCI API Key</label>
            <select id="nKeyId" class="select">${keyOpts}</select>
          </div>
          <div class="field">
            <label for="nRegion">OCI Region</label>
            <input id="nRegion" class="input" required value="${esc(node ? node.oci_region : "")}" placeholder="ap-tokyo-1" />
          </div>
        </div>

        <div class="field">
          <label for="nUserOcid">OCI User OCID</label>
          <input id="nUserOcid" class="input" required value="${esc(node ? node.oci_user_ocid : "")}" placeholder="ocid1.user.oc1..aaaa..." />
        </div>
        <div class="field">
          <label for="nTenancyOcid">OCI Tenancy OCID</label>
          <input id="nTenancyOcid" class="input" required value="${esc(node ? node.oci_tenancy_ocid : "")}" placeholder="ocid1.tenancy.oc1..aaaa..." />
        </div>
        <div class="field">
          <label for="nPrivIpOcid">Primary Private IP OCID</label>
          <input id="nPrivIpOcid" class="input" required value="${esc(node ? node.oci_private_ip_ocid : "")}" placeholder="ocid1.privateip.oc1..." />
        </div>

        <div class="form-grid">
          <div class="field">
            <label for="nQuota">Monthly Egress Quota (GB)</label>
            <input id="nQuota" class="input" type="number" step="1" min="1" value="${esc(node ? node.quota_limit_gb : defaultQuota)}" />
          </div>
          <div class="field">
            <label for="nOrder">Sort Order</label>
            <input id="nOrder" class="input" type="number" step="1" value="${esc(node ? node.sort_order : state.adminData.nodes.length)}" />
          </div>
        </div>

        <div style="margin-bottom:14px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <button id="testOciBtn" class="btn btn-sm" type="button">Test OCI Connection</button>
          <span id="testOciMsg" style="font-size:12px;color:var(--secondary)"></span>
        </div>

        <div class="sub-box">
          <div class="sub-box-head">
            <span>Proxy Panel Sync</span>
            <button id="fetchPanelNodesBtn" class="btn btn-sm" type="button">Fetch Panel Nodes</button>
          </div>
          <div class="field" style="margin-bottom:10px">
            <select id="nPanelId" class="select">${panelOpts}</select>
          </div>
          <div id="bindingsArea"></div>
        </div>

        <div id="nodeFormErr" class="alert-err hidden"></div>
        <div class="modal-actions">
          <button class="btn" type="button" data-sheet="close">Cancel</button>
          <button id="nodeSubmitBtn" class="btn btn-primary" type="submit">${node ? "Save Changes" : "Add Node"}</button>
        </div>
      </form>
    `, true);

    const panelSelect = document.getElementById("nPanelId");
    const bindingsArea = document.getElementById("bindingsArea");
    const fetchBtn = document.getElementById("fetchPanelNodesBtn");

    function renderBindingsPicker() {
      const prevCheckList = bindingsArea.querySelector(".check-list");
      const savedListTop = prevCheckList ? prevCheckList.scrollTop : 0;
      const pid = panelSelect.value;
      fetchBtn.classList.toggle("hidden", !pid);
      if (!pid) {
        bindingsArea.innerHTML = `<div class="field-hint">This node will rotate OCI Reserved IPs without touching any proxy panel.</div>`;
        return;
      }
      const isChecked = (t, id) => state.modalBindings.some((b) => b.type === t && Number(b.id) === Number(id));
      let pickerHtml = "";
      if (state.fetchedPanelNodes.length) {
        pickerHtml = `
          <div class="check-list" style="margin-bottom:10px">
            ${state.fetchedPanelNodes.map((pn) => `
              <label class="check-row">
                <input type="checkbox" data-bind-type="${esc(pn.type)}" data-bind-id="${pn.id}" ${isChecked(pn.type, pn.id) ? "checked" : ""} />
                <span class="proto-tag">${esc(pn.type)}</span>
                <span>#${pn.id} · ${esc(pn.name)}</span>
                <span style="color:var(--tertiary);margin-left:auto;font-size:11.5px">${esc(pn.host || "")}:${esc(pn.port ?? "")}</span>
              </label>
            `).join("")}
          </div>
        `;
      }

      const selectedChips = state.modalBindings.length
        ? state.modalBindings.map((b, i) => `
            <span class="pill pill-muted" style="margin:2px 4px 2px 0">
              ${esc(b.type)}#${b.id}
              <button type="button" data-rm-bind="${i}" style="background:none;border:none;color:inherit;cursor:pointer;margin-left:4px;font-weight:700">×</button>
            </span>
          `).join("")
        : `<span style="font-size:12px;color:var(--tertiary)">No bound nodes selected yet</span>`;

      bindingsArea.innerHTML = `
        ${pickerHtml}
        <div style="margin-bottom:8px">${selectedChips}</div>
        <div style="display:flex;gap:8px;align-items:center;">
          <select id="manType" class="select" style="height:34px;max-width:130px">
            <option value="vless">vless</option>
            <option value="vmess">vmess</option>
            <option value="trojan">trojan</option>
            <option value="hysteria">hysteria</option>
            <option value="shadowsocks">shadowsocks</option>
          </select>
          <input id="manId" class="input" type="number" min="1" placeholder="Node ID" style="height:34px;max-width:110px" />
          <button id="manAddBtn" class="btn btn-sm" type="button">Add Binding</button>
        </div>
      `;
      const newCheckList = bindingsArea.querySelector(".check-list");
      if (newCheckList && savedListTop > 0) newCheckList.scrollTop = savedListTop;

      bindingsArea.querySelectorAll("input[data-bind-type]").forEach((cb) => {
        cb.addEventListener("change", () => {
          const t = cb.dataset.bindType;
          const id = Number(cb.dataset.bindId);
          if (cb.checked) {
            if (!isChecked(t, id)) state.modalBindings.push({ type: t, id });
          } else {
            state.modalBindings = state.modalBindings.filter((b) => !(b.type === t && Number(b.id) === id));
          }
          renderBindingsPicker();
        });
      });

      bindingsArea.querySelectorAll("[data-rm-bind]").forEach((btn) => {
        btn.addEventListener("click", () => {
          state.modalBindings.splice(Number(btn.dataset.rmBind), 1);
          renderBindingsPicker();
        });
      });

      document.getElementById("manAddBtn").addEventListener("click", () => {
        const t = document.getElementById("manType").value;
        const id = parseInt(document.getElementById("manId").value, 10);
        if (!id || id <= 0) return;
        if (!isChecked(t, id)) state.modalBindings.push({ type: t, id });
        renderBindingsPicker();
      });
    }

    renderBindingsPicker();
    panelSelect.addEventListener("change", () => {
      state.fetchedPanelNodes = [];
      if (!panelSelect.value) state.modalBindings = [];
      renderBindingsPicker();
    });

    document.getElementById("parseOciBtn").addEventListener("click", async () => {
      const text = document.getElementById("ociPasteBox").value;
      if (!text.trim()) return;
      try {
        const res = await apiFetch("/api/admin/oci/parse-config", { method: "POST", body: { text } });
        const p = res.parsed || {};
        if (p.user) document.getElementById("nUserOcid").value = p.user;
        if (p.tenancy) document.getElementById("nTenancyOcid").value = p.tenancy;
        if (p.region) document.getElementById("nRegion").value = p.region;
        if (p.private_ip_id) document.getElementById("nPrivIpOcid").value = p.private_ip_id;
        if (p.matched_key_id) document.getElementById("nKeyId").value = String(p.matched_key_id);
        showToast(p.matched_key_id ? "Parsed OCI config and matched stored key" : "Parsed OCI config fields", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    document.getElementById("testOciBtn").addEventListener("click", async () => {
      const btn = document.getElementById("testOciBtn");
      const msg = document.getElementById("testOciMsg");
      btn.disabled = true;
      msg.style.color = "var(--secondary)";
      msg.textContent = "Testing OCI API...";
      try {
        const res = await apiFetch("/api/admin/nodes/test-oci", {
          method: "POST",
          body: {
            oci_key_id: Number(document.getElementById("nKeyId").value),
            oci_user_ocid: document.getElementById("nUserOcid").value.trim(),
            oci_tenancy_ocid: document.getElementById("nTenancyOcid").value.trim(),
            oci_region: document.getElementById("nRegion").value.trim(),
            oci_private_ip_ocid: document.getElementById("nPrivIpOcid").value.trim(),
            quota_limit_gb: Number(document.getElementById("nQuota").value || 10000)
          }
        });
        const qTxt = res.quota && !res.quota.error ? ` · Egress ${fmtTraffic(res.quota.used_gb)}` : " · Quota unauthorized";
        msg.style.color = "var(--green)";
        msg.textContent = `OK: ${res.public_ip || "No Public IP"} (${res.lifetime}) · Private ${res.private_ip}${qTxt}`;
      } catch (err) {
        msg.style.color = "#ff6961";
        msg.textContent = err.message;
      } finally {
        btn.disabled = false;
      }
    });

    fetchBtn.addEventListener("click", async () => {
      const pid = panelSelect.value;
      if (!pid) return;
      fetchBtn.disabled = true;
      fetchBtn.textContent = "Fetching...";
      try {
        const res = await apiFetch(`/api/admin/panels/${pid}/test`, { method: "POST" });
        state.fetchedPanelNodes = res.nodes || [];
        renderBindingsPicker();
        showToast(`Loaded ${state.fetchedPanelNodes.length} node(s) from panel`, "success");
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        fetchBtn.disabled = false;
        fetchBtn.textContent = "Fetch Panel Nodes";
      }
    });

    document.getElementById("nodeForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("nodeFormErr");
      errEl.classList.add("hidden");
      const btn = document.getElementById("nodeSubmitBtn");
      btn.disabled = true;
      const payload = {
        name: document.getElementById("nName").value.trim(),
        slug: document.getElementById("nSlug").value.trim() || null,
        oci_key_id: Number(document.getElementById("nKeyId").value),
        oci_region: document.getElementById("nRegion").value.trim(),
        oci_user_ocid: document.getElementById("nUserOcid").value.trim(),
        oci_tenancy_ocid: document.getElementById("nTenancyOcid").value.trim(),
        oci_private_ip_ocid: document.getElementById("nPrivIpOcid").value.trim(),
        quota_limit_gb: Number(document.getElementById("nQuota").value || 10000),
        sort_order: Number(document.getElementById("nOrder").value || 0),
        panel_id: panelSelect.value ? Number(panelSelect.value) : null,
        panel_bindings: panelSelect.value ? state.modalBindings : []
      };
      try {
        if (node) {
          await apiFetch(`/api/admin/nodes/${node.id}`, { method: "PUT", body: payload });
          showToast(`Updated node ${payload.name}`, "success");
        } else {
          await apiFetch("/api/admin/nodes", { method: "POST", body: payload });
          showToast(`Added node ${payload.name}`, "success");
        }
        closeSheet();
        await loadAdminData();
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove("hidden");
      } finally {
        btn.disabled = false;
      }
    });
  }

  /* ---- Admin: OCI Keys ---- */

  function renderAdminKeys() {
    const items = state.adminData.keys;
    const rowsDesktop = items.length ? items.map((k) => `
      <tr>
        <td style="font-weight:700">${esc(k.name)}</td>
        <td class="mono" style="color:var(--secondary)">${esc(k.fingerprint)}</td>
        <td class="mono">${k.node_count} node(s)</td>
        <td class="mono nowrap" style="color:var(--secondary)">${fmtCompactTime(k.created_at)}</td>
        <td class="nowrap">
          <div class="row-actions">
            <button class="btn btn-sm" type="button" data-admin="view-pubkey" data-id="${k.id}">Public Key</button>
            <button class="btn btn-sm btn-danger" type="button" data-admin="del-key" data-id="${k.id}" ${k.node_count > 0 ? "disabled title='Assigned to active nodes'" : ""}>Delete</button>
          </div>
        </td>
      </tr>
    `).join("") : `<tr><td colspan="5" class="empty-state">No OCI API keys stored yet</td></tr>`;

    const rowsMobile = items.length ? items.map((k) => `
      <div class="hm-item">
        <div class="hm-top">
          <span class="hm-node">${esc(k.name)}</span>
          <span class="hm-act">${k.node_count} node(s)</span>
        </div>
        <div class="hm-msg mono">${esc(k.fingerprint)}</div>
        <div class="row-actions" style="margin-top:4px">
          <button class="btn btn-sm" type="button" data-admin="view-pubkey" data-id="${k.id}">Public Key</button>
          <button class="btn btn-sm btn-danger" type="button" data-admin="del-key" data-id="${k.id}" ${k.node_count > 0 ? "disabled" : ""}>Delete</button>
        </div>
      </div>
    `).join("") : `<div class="empty-state">No OCI API keys stored yet</div>`;

    els.adminContent.innerHTML = `
      <div class="section-bar">
        <div>
          <h2 class="section-title">OCI API Keys</h2>
          <span class="section-note">Encrypted RSA private keys — reuse one key across accounts or assign dedicated keys</span>
        </div>
        <div class="row-actions">
          <button class="btn" type="button" data-admin="import-key">Import PEM</button>
          <button class="btn btn-primary" type="button" data-admin="gen-key">${ICONS.plus}<span>Generate Keypair</span></button>
        </div>
      </div>
      <section class="data-card desktop-table">
        <table>
          <thead><tr><th>Name</th><th>MD5 Fingerprint</th><th>Usage</th><th>Created</th><th>Actions</th></tr></thead>
          <tbody>${rowsDesktop}</tbody>
        </table>
      </section>
      <section class="mobile-list">${rowsMobile}</section>
    `;
  }

  function openPublicKeyModal(k) {
    openModal(`
      <div class="modal-head"><h3 id="sheetTitle">OCI Public Key · ${esc(k.name)}</h3></div>
      <p class="modal-desc">Paste this public key into Oracle Cloud Console → User → API Keys → Add API Key. Private keys are encrypted at rest and never exposed.</p>
      <div class="modal-summary">
        <div class="ms-row"><span class="ms-k">Fingerprint</span><span class="ms-v">${esc(k.fingerprint)}</span></div>
      </div>
      <pre class="code-box">${esc(k.public_key_pem)}</pre>
      <div class="modal-actions">
        <button class="btn" type="button" data-sheet="close">Close</button>
        <button id="copyPubBtn" class="btn btn-primary" type="button">${ICONS.copy}<span>Copy Public Key</span></button>
      </div>
    `, true);
    document.getElementById("copyPubBtn").addEventListener("click", () => copyText(k.public_key_pem, "Copied public key PEM"));
  }

  function openKeyModal(mode) {
    const isGen = mode === "generate";
    openModal(`
      <div class="modal-head"><h3 id="sheetTitle">${isGen ? "Generate RSA-2048 Keypair" : "Import OCI Private Key"}</h3></div>
      <p class="modal-desc">${isGen ? "A fresh 2048-bit RSA keypair will be generated on the server and encrypted in the database. You will be shown the public key immediately." : "Paste an unencrypted RSA private key PEM. Its OCI MD5 fingerprint and public key are derived automatically."}</p>
      <form id="keyForm">
        <div class="field">
          <label for="kName">Key Name</label>
          <input id="kName" class="input" required placeholder="${isGen ? "Shared Oracle Key" : "Imported Key"}" />
        </div>
        ${isGen ? "" : `
          <div class="field">
            <label for="kPem">Private Key PEM</label>
            <textarea id="kPem" class="textarea" style="min-height:140px;font-family:monospace;font-size:12px" required placeholder="-----BEGIN PRIVATE KEY-----"></textarea>
          </div>
        `}
        <div id="keyErr" class="alert-err hidden"></div>
        <div class="modal-actions">
          <button class="btn" type="button" data-sheet="close">Cancel</button>
          <button id="keySubmit" class="btn btn-primary" type="submit">${isGen ? "Generate Keypair" : "Import Key"}</button>
        </div>
      </form>
    `, !isGen);

    document.getElementById("keyForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("keyErr");
      errEl.classList.add("hidden");
      const btn = document.getElementById("keySubmit");
      btn.disabled = true;
      try {
        const body = { name: document.getElementById("kName").value.trim(), mode };
        if (!isGen) body.private_key_pem = document.getElementById("kPem").value;
        const res = await apiFetch("/api/admin/keys", { method: "POST", body });
        await loadAdminData();
        showToast(`Created OCI key '${res.item.name}'`, "success");
        openPublicKeyModal(res.item);
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove("hidden");
      } finally {
        btn.disabled = false;
      }
    });
  }

  /* ---- Admin: Panels ---- */

  function renderAdminPanels() {
    const items = state.adminData.panels;
    const describe = (p) => {
      if (p.type === "xboard_docker") return `Container: ${p.config.container}`;
      return `${p.config.base_url} · /${p.config.admin_path} (${p.config.api_version})`;
    };

    const rowsDesktop = items.length ? items.map((p) => `
      <tr>
        <td style="font-weight:700">${esc(p.name)}</td>
        <td class="nowrap"><span class="proto-tag">${p.type === "xboard_docker" ? "LOCAL DOCKER" : "REMOTE API"}</span></td>
        <td style="color:var(--secondary);font-size:12.5px">${esc(describe(p))}</td>
        <td class="mono nowrap">${p.node_count} node(s)</td>
        <td class="nowrap"><span class="pill ${p.is_enabled ? "pill-ok" : "pill-muted"}"><span class="pill-dot"></span>${p.is_enabled ? "Enabled" : "Disabled"}</span></td>
        <td class="nowrap">
          <div class="row-actions">
            <button class="btn btn-sm" type="button" data-admin="test-panel" data-id="${p.id}">Test</button>
            <button class="btn btn-sm" type="button" data-admin="edit-panel" data-id="${p.id}">Edit</button>
            <button class="btn btn-sm btn-danger" type="button" data-admin="del-panel" data-id="${p.id}">Delete</button>
          </div>
        </td>
      </tr>
    `).join("") : `<tr><td colspan="6" class="empty-state">No proxy panel integrations configured</td></tr>`;

    const rowsMobile = items.length ? items.map((p) => `
      <div class="hm-item">
        <div class="hm-top">
          <span class="hm-node">${esc(p.name)}</span>
          <span class="proto-tag">${p.type === "xboard_docker" ? "DOCKER" : "API"}</span>
        </div>
        <div class="hm-msg">${esc(describe(p))}</div>
        <div class="hm-meta"><span>${p.node_count} node(s)</span><span>·</span><span>${p.is_enabled ? "Enabled" : "Disabled"}</span></div>
        <div class="row-actions" style="margin-top:4px">
          <button class="btn btn-sm" type="button" data-admin="test-panel" data-id="${p.id}">Test</button>
          <button class="btn btn-sm" type="button" data-admin="edit-panel" data-id="${p.id}">Edit</button>
          <button class="btn btn-sm btn-danger" type="button" data-admin="del-panel" data-id="${p.id}">Delete</button>
        </div>
      </div>
    `).join("") : `<div class="empty-state">No proxy panel integrations configured</div>`;

    els.adminContent.innerHTML = `
      <div class="section-bar">
        <div>
          <h2 class="section-title">Proxy Panel Integrations</h2>
          <span class="section-note">Connect local Xboard Docker containers or remote Xboard / V2Board Admin APIs</span>
        </div>
        <button class="btn btn-primary" type="button" data-admin="add-panel">${ICONS.plus}<span>Add Panel</span></button>
      </div>
      <section class="data-card desktop-table">
        <table>
          <thead><tr><th>Name</th><th>Adapter</th><th>Endpoint / Container</th><th>Bound Nodes</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>${rowsDesktop}</tbody>
        </table>
      </section>
      <section class="mobile-list">${rowsMobile}</section>
    `;
  }

  function openPanelModal(panel = null) {
    const pType = panel ? panel.type : "xboard_api";
    const cfg = panel ? (panel.config || {}) : {};
    openModal(`
      <div class="modal-head"><h3 id="sheetTitle">${panel ? `Edit Panel · ${esc(panel.name)}` : "Add Panel Integration"}</h3></div>
      <form id="panelForm">
        <div class="form-grid">
          <div class="field">
            <label for="pName">Panel Name</label>
            <input id="pName" class="input" required value="${esc(panel ? panel.name : "")}" placeholder="Primary Xboard" />
          </div>
          <div class="field">
            <label for="pType">Adapter Type</label>
            <select id="pType" class="select">
              <option value="xboard_api" ${pType === "xboard_api" ? "selected" : ""}>Remote Xboard / V2Board API</option>
              <option value="xboard_docker" ${pType === "xboard_docker" ? "selected" : ""}>Local Xboard Docker</option>
            </select>
          </div>
        </div>

        <div id="dockerFields" class="${pType === "xboard_docker" ? "" : "hidden"}">
          <div class="field">
            <label for="pContainer">Docker Container Name</label>
            <input id="pContainer" class="input" value="${esc(cfg.container || "xboard-xboard-1")}" placeholder="xboard-xboard-1" />
          </div>
        </div>

        <div id="apiFields" class="${pType === "xboard_api" ? "" : "hidden"}">
          <div class="field">
            <label for="pUrl">Panel Base URL</label>
            <input id="pUrl" class="input" value="${esc(cfg.base_url || "")}" placeholder="https://panel.example.com" />
          </div>
          <div class="form-grid">
            <div class="field">
              <label for="pPath">Admin Secure Path</label>
              <input id="pPath" class="input" value="${esc(cfg.admin_path || "")}" placeholder="2ae72c86" />
            </div>
            <div class="field">
              <label for="pVer">API Version</label>
              <select id="pVer" class="select">
                <option value="v1" ${(cfg.api_version || "v1") === "v1" ? "selected" : ""}>v1 (Xboard / V2Board)</option>
                <option value="v2" ${cfg.api_version === "v2" ? "selected" : ""}>v2 (Xboard v2)</option>
              </select>
            </div>
          </div>
          <div class="field">
            <label for="pAuthMode">Authentication Mode</label>
            <select id="pAuthMode" class="select">
              <option value="login" ${(cfg.auth_mode || "login") === "login" ? "selected" : ""}>Admin Email &amp; Password (auto JWT)</option>
              <option value="token" ${cfg.auth_mode === "token" ? "selected" : ""}>Static Authorization Token</option>
            </select>
          </div>
          <div id="authLoginFields" class="${(cfg.auth_mode || "login") === "login" ? "" : "hidden"}">
            <div class="form-grid">
              <div class="field">
                <label for="pEmail">Admin Email</label>
                <input id="pEmail" class="input" value="${esc(cfg.email || "")}" placeholder="admin@example.com" />
              </div>
              <div class="field">
                <label for="pPassword">Admin Password ${cfg.has_password ? "(leave blank to keep)" : ""}</label>
                <input id="pPassword" class="input" type="password" placeholder="${cfg.has_password ? "Configured" : "Enter password"}" />
              </div>
            </div>
          </div>
          <div id="authTokenFields" class="${cfg.auth_mode === "token" ? "" : "hidden"}">
            <div class="field">
              <label for="pToken">Authorization Header Token ${cfg.has_token ? "(leave blank to keep)" : ""}</label>
              <input id="pToken" class="input" type="password" placeholder="${cfg.has_token ? "Configured" : "Paste auth_data JWT"}" />
            </div>
          </div>
          <div class="field">
            <label class="toggle-row"><span>Verify TLS/SSL certificate</span><input id="pVerifySsl" class="toggle-switch" type="checkbox" ${cfg.verify_ssl !== false ? "checked" : ""} /></label>
          </div>
        </div>

        <div class="field">
          <label class="toggle-row"><span>Enabled</span><input id="pEnabled" class="toggle-switch" type="checkbox" ${!panel || panel.is_enabled ? "checked" : ""} /></label>
        </div>

        <div style="margin-bottom:14px;display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
          <button id="testDraftPanelBtn" class="btn btn-sm" type="button">Test Connection</button>
          <span id="testPanelMsg" style="font-size:12px;color:var(--secondary)"></span>
        </div>

        <div id="panelErr" class="alert-err hidden"></div>
        <div class="modal-actions">
          <button class="btn" type="button" data-sheet="close">Cancel</button>
          <button id="panelSubmit" class="btn btn-primary" type="submit">${panel ? "Save Changes" : "Add Panel"}</button>
        </div>
      </form>
    `, true);

    const pTypeEl = document.getElementById("pType");
    const pAuthEl = document.getElementById("pAuthMode");
    function syncPanelVisibility() {
      const t = pTypeEl.value;
      document.getElementById("dockerFields").classList.toggle("hidden", t !== "xboard_docker");
      document.getElementById("apiFields").classList.toggle("hidden", t !== "xboard_api");
      const m = pAuthEl.value;
      document.getElementById("authLoginFields").classList.toggle("hidden", m !== "login");
      document.getElementById("authTokenFields").classList.toggle("hidden", m !== "token");
    }
    pTypeEl.addEventListener("change", syncPanelVisibility);
    pAuthEl.addEventListener("change", syncPanelVisibility);

    function readPanelConfig() {
      const t = pTypeEl.value;
      if (t === "xboard_docker") {
        return { container: document.getElementById("pContainer").value.trim() };
      }
      return {
        base_url: document.getElementById("pUrl").value.trim(),
        admin_path: document.getElementById("pPath").value.trim(),
        api_version: document.getElementById("pVer").value,
        auth_mode: pAuthEl.value,
        email: document.getElementById("pEmail").value.trim(),
        password: document.getElementById("pPassword").value,
        auth_token: document.getElementById("pToken").value.trim(),
        verify_ssl: document.getElementById("pVerifySsl").checked
      };
    }

    document.getElementById("testDraftPanelBtn").addEventListener("click", async () => {
      const btn = document.getElementById("testDraftPanelBtn");
      const msg = document.getElementById("testPanelMsg");
      btn.disabled = true;
      msg.style.color = "var(--secondary)";
      msg.textContent = "Testing connection...";
      try {
        const res = await apiFetch("/api/admin/panels/test-draft", {
          method: "POST",
          body: { panel_id: panel ? panel.id : null, type: pTypeEl.value, config: readPanelConfig() }
        });
        msg.style.color = "var(--green)";
        msg.textContent = `Connected — discovered ${res.node_count} node(s)`;
      } catch (err) {
        msg.style.color = "#ff6961";
        msg.textContent = err.message;
      } finally {
        btn.disabled = false;
      }
    });

    document.getElementById("panelForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("panelErr");
      errEl.classList.add("hidden");
      const btn = document.getElementById("panelSubmit");
      btn.disabled = true;
      const body = {
        name: document.getElementById("pName").value.trim(),
        type: pTypeEl.value,
        config: readPanelConfig(),
        is_enabled: document.getElementById("pEnabled").checked
      };
      try {
        if (panel) {
          await apiFetch(`/api/admin/panels/${panel.id}`, { method: "PUT", body });
          showToast(`Updated panel '${body.name}'`, "success");
        } else {
          await apiFetch("/api/admin/panels", { method: "POST", body });
          showToast(`Created panel '${body.name}'`, "success");
        }
        closeSheet();
        await loadAdminData();
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove("hidden");
      } finally {
        btn.disabled = false;
      }
    });
  }

  /* ---- Admin: Users & RBAC ---- */

  function renderAdminUsers() {
    const items = state.adminData.users;
    const nodeNameById = Object.fromEntries(state.adminData.nodes.map((n) => [n.id, n.name]));
    const scopeSummary = (u) => {
      if (u.role === "admin" || u.all_nodes) return "All nodes";
      const names = (u.node_ids || []).map((id) => nodeNameById[id] || `#${id}`);
      return names.length ? names.join(", ") : "None";
    };

    const rowsDesktop = items.map((u) => `
      <tr>
        <td>
          <div style="font-weight:700">${esc(u.username)} ${u.id === state.user.id ? `<span class="hm-act" style="margin-left:4px">You</span>` : ""}</div>
          <div style="color:var(--tertiary);font-size:11.5px">${esc(u.display_name || "-")}</div>
        </td>
        <td class="nowrap">${roleBadgeHtml(u.role)}</td>
        <td style="color:var(--secondary);font-size:12.5px">${esc(scopeSummary(u))}</td>
        <td class="nowrap"><span class="pill ${u.is_active ? "pill-ok" : "pill-err"}"><span class="pill-dot"></span>${u.is_active ? "Active" : "Disabled"}</span></td>
        <td class="mono nowrap" style="color:var(--secondary)">${fmtCompactTime(u.last_login_at)}</td>
        <td class="nowrap">
          <div class="row-actions">
            <button class="btn btn-sm" type="button" data-admin="edit-user" data-id="${u.id}">Edit</button>
            <button class="btn btn-sm btn-danger" type="button" data-admin="del-user" data-id="${u.id}" ${u.id === state.user.id ? "disabled" : ""}>Delete</button>
          </div>
        </td>
      </tr>
    `).join("");

    const rowsMobile = items.map((u) => `
      <div class="hm-item">
        <div class="hm-top">
          <span class="hm-node">${esc(u.username)}</span>
          ${roleBadgeHtml(u.role)}
        </div>
        <div class="hm-meta"><span>Scope: ${esc(scopeSummary(u))}</span><span>·</span><span>${u.is_active ? "Active" : "Disabled"}</span></div>
        <div class="row-actions" style="margin-top:4px">
          <button class="btn btn-sm" type="button" data-admin="edit-user" data-id="${u.id}">Edit</button>
          <button class="btn btn-sm btn-danger" type="button" data-admin="del-user" data-id="${u.id}" ${u.id === state.user.id ? "disabled" : ""}>Delete</button>
        </div>
      </div>
    `).join("");

    els.adminContent.innerHTML = `
      <div class="section-bar">
        <div>
          <h2 class="section-title">Users &amp; Access Control</h2>
          <span class="section-note">Assign Admin, Operator, or Viewer roles and restrict access to specific Oracle nodes</span>
        </div>
        <button class="btn btn-primary" type="button" data-admin="add-user">${ICONS.plus}<span>Add User</span></button>
      </div>
      <section class="data-card desktop-table">
        <table>
          <thead><tr><th>User</th><th>Role</th><th>Node Scope</th><th>Status</th><th>Last Login</th><th>Actions</th></tr></thead>
          <tbody>${rowsDesktop}</tbody>
        </table>
      </section>
      <section class="mobile-list">${rowsMobile}</section>
    `;
  }

  function openUserModal(u = null) {
    const allNodesList = state.adminData.nodes;
    const roleVal = u ? u.role : "operator";
    const allNodesVal = u ? (u.role === "admin" || u.all_nodes) : true;
    const selectedIds = new Set(u ? (u.node_ids || []) : []);

    openModal(`
      <div class="modal-head"><h3 id="sheetTitle">${u ? `Edit User · ${esc(u.username)}` : "Add User"}</h3></div>
      <form id="userForm">
        <div class="form-grid">
          <div class="field">
            <label for="uName">Username / Email</label>
            <input id="uName" class="input" ${u ? "disabled" : "required"} value="${esc(u ? u.username : "")}" placeholder="ops@example.com" />
          </div>
          <div class="field">
            <label for="uDisp">Display Name</label>
            <input id="uDisp" class="input" value="${esc(u ? u.display_name : "")}" placeholder="Operations" />
          </div>
        </div>
        <div class="form-grid">
          <div class="field">
            <label for="uRole">Role</label>
            <select id="uRole" class="select">
              <option value="admin" ${roleVal === "admin" ? "selected" : ""}>Admin (full control)</option>
              <option value="operator" ${roleVal === "operator" ? "selected" : ""}>Operator (rotate &amp; sync)</option>
              <option value="viewer" ${roleVal === "viewer" ? "selected" : ""}>Viewer (read-only)</option>
            </select>
          </div>
          <div class="field">
            <label for="uPw">${u ? "Reset Password (optional)" : "Password (min 8 chars)"}</label>
            <input id="uPw" class="input" type="password" ${u ? "" : "required minlength='8'"} placeholder="${u ? "Leave blank to keep" : "Enter password"}" />
          </div>
        </div>

        <div id="scopeBox" class="sub-box">
          <div class="sub-box-head"><span>Authorized Node Scope</span></div>
          <div class="field" style="margin-bottom:8px">
            <label id="uAllNodesRow" class="toggle-row"><span>Allow access to all managed nodes</span><input id="uAllNodes" class="toggle-switch" type="checkbox" ${allNodesVal ? "checked" : ""} /></label>
          </div>
          <div id="uNodeChecklist" class="check-list ${allNodesVal ? "hidden" : ""}">
            ${allNodesList.length ? allNodesList.map((n) => `
              <label class="check-row">
                <input type="checkbox" class="u-node-cb" value="${n.id}" ${selectedIds.has(n.id) ? "checked" : ""} />
                <span>${esc(n.name)}</span>
                <span style="color:var(--tertiary);margin-left:auto;font-size:11.5px">${esc(n.oci_region)}</span>
              </label>
            `).join("") : `<span style="font-size:12px;color:var(--tertiary)">No nodes configured yet</span>`}
          </div>
        </div>

        <div class="field">
          <label class="toggle-row ${u && u.id === state.user.id ? "disabled" : ""}"><span>Account active</span><input id="uActive" class="toggle-switch" type="checkbox" ${!u || u.is_active ? "checked" : ""} ${u && u.id === state.user.id ? "disabled" : ""} /></label>
        </div>

        <div id="userErr" class="alert-err hidden"></div>
        <div class="modal-actions">
          <button class="btn" type="button" data-sheet="close">Cancel</button>
          <button id="userSubmit" class="btn btn-primary" type="submit">${u ? "Save Changes" : "Create User"}</button>
        </div>
      </form>
    `, true);

    const roleSel = document.getElementById("uRole");
    const allCb = document.getElementById("uAllNodes");
    const checklist = document.getElementById("uNodeChecklist");
    function syncScopeUi() {
      const isAdmin = roleSel.value === "admin";
      if (isAdmin) { allCb.checked = true; }
      allCb.disabled = isAdmin;
      const allRow = document.getElementById("uAllNodesRow");
      if (allRow) allRow.classList.toggle("disabled", isAdmin);
      checklist.classList.toggle("hidden", isAdmin || allCb.checked);
    }
    syncScopeUi();
    roleSel.addEventListener("change", syncScopeUi);
    allCb.addEventListener("change", syncScopeUi);

    document.getElementById("userForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = document.getElementById("userErr");
      errEl.classList.add("hidden");
      const btn = document.getElementById("userSubmit");
      btn.disabled = true;
      const nodeIds = Array.from(document.querySelectorAll(".u-node-cb:checked")).map((c) => Number(c.value));
      const pw = document.getElementById("uPw").value;
      const body = {
        display_name: document.getElementById("uDisp").value.trim(),
        role: roleSel.value,
        all_nodes: roleSel.value === "admin" ? true : allCb.checked,
        node_ids: (roleSel.value === "admin" || allCb.checked) ? [] : nodeIds,
        is_active: document.getElementById("uActive").checked
      };
      if (pw) body.password = pw;
      try {
        if (u) {
          await apiFetch(`/api/admin/users/${u.id}`, { method: "PUT", body });
          showToast(`Updated user '${u.username}'`, "success");
        } else {
          body.username = document.getElementById("uName").value.trim();
          await apiFetch("/api/admin/users", { method: "POST", body });
          showToast(`Created user '${body.username}'`, "success");
        }
        closeSheet();
        await loadAdminData();
      } catch (err) {
        errEl.textContent = err.message;
        errEl.classList.remove("hidden");
      } finally {
        btn.disabled = false;
      }
    });
  }

  /* ---- Admin: System ---- */

  function renderAdminSystem() {
    const sys = state.adminData.system || { settings: state.site, stats: {} };
    const s = sys.settings || {};
    const st = sys.stats || {};
    els.adminContent.innerHTML = `
      <div class="stats-grid">
        <div class="stat-card"><div class="stat-k">Managed Nodes</div><div class="stat-v">${st.nodes ?? 0}</div></div>
        <div class="stat-card"><div class="stat-k">OCI API Keys</div><div class="stat-v">${st.keys ?? 0}</div></div>
        <div class="stat-card"><div class="stat-k">Proxy Panels</div><div class="stat-v">${st.panels ?? 0}</div></div>
        <div class="stat-card"><div class="stat-k">Users</div><div class="stat-v">${st.users ?? 0}</div></div>
      </div>

      <div class="settings-grid">
        <section class="settings-card">
          <h2 class="section-title" style="margin-bottom:16px">Console Settings</h2>
          <form id="sysForm">
            <div class="field">
              <label for="sTitle">Console Title</label>
              <input id="sTitle" class="input" required value="${esc(s.site_title || "")}" />
              <div class="field-hint">Use "Brand · Subtitle" format for clean mobile header truncation.</div>
            </div>
            <div class="form-grid">
              <div class="field">
                <label for="sCooldown">Rotation Cooldown (seconds)</label>
                <input id="sCooldown" class="input" type="number" min="0" max="3600" value="${esc(s.cooldown_seconds ?? 30)}" />
              </div>
              <div class="field">
                <label for="sQuota">Default Monthly Quota (GB)</label>
                <input id="sQuota" class="input" type="number" min="1" step="1" value="${esc(s.default_quota_gb ?? 10000)}" />
              </div>
            </div>
            <button id="sysSubmit" class="btn btn-primary" type="submit" style="margin-top:6px">Save Settings</button>
          </form>
        </section>

        <section class="settings-card">
          <h2 class="section-title" style="margin-bottom:16px">Security &amp; Runtime</h2>
          <div class="info-list">
            <div class="info-row"><span class="info-k">Credential Vault</span><span class="info-v">Fernet AES Encrypted</span></div>
            <div class="info-row"><span class="info-k">Session Auth</span><span class="info-v">HMAC-SHA256 · Token Version</span></div>
            <div class="info-row"><span class="info-k">Access Model</span><span class="info-v">3-Tier RBAC + Node Scopes</span></div>
            <div class="info-row"><span class="info-k">Storage Engine</span><span class="info-v">SQLite (WAL Mode)</span></div>
            <div class="info-row"><span class="info-k">Quota Cache</span><span class="info-v">15 min · UTC Calendar Month</span></div>
          </div>
        </section>
      </div>
    `;

    document.getElementById("sysForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = document.getElementById("sysSubmit");
      btn.disabled = true;
      try {
        const res = await apiFetch("/api/admin/system", {
          method: "PUT",
          body: {
            site_title: document.getElementById("sTitle").value.trim(),
            cooldown_seconds: Number(document.getElementById("sCooldown").value || 0),
            default_quota_gb: Number(document.getElementById("sQuota").value || 10000)
          }
        });
        state.site = res.settings;
        applyBrandTitle(res.settings.site_title);
        showToast("System settings saved", "success");
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
      }
    });
  }

  function confirmDeleteModal(title, message, onConfirm) {
    openModal(`
      <div class="modal-head"><h3 id="sheetTitle">${esc(title)}</h3></div>
      <p class="modal-desc">${esc(message)}</p>
      <div class="modal-actions">
        <button class="btn" type="button" data-sheet="close">Cancel</button>
        <button id="confirmDelBtn" class="btn btn-danger" type="button">Delete</button>
      </div>
    `);
    document.getElementById("confirmDelBtn").addEventListener("click", async (e) => {
      e.target.disabled = true;
      try {
        await onConfirm();
        closeSheet();
      } catch (err) {
        showToast(err.message, "error");
        e.target.disabled = false;
      }
    });
  }

  /* ==================== EVENTS & INIT ==================== */

  function switchView(view) {
    state.view = view;
    els.overviewView.classList.toggle("hidden", view !== "overview");
    els.adminView.classList.toggle("hidden", view !== "admin");
    document.querySelectorAll("[data-view]").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
    if (view === "admin") loadAdminData();
    else loadOverview(false);
  }

  document.addEventListener("click", (e) => {
    const viewBtn = e.target.closest("[data-view]");
    if (viewBtn) switchView(viewBtn.dataset.view);
  });

  els.nodeSearch.addEventListener("input", () => {
    state.searchQuery = els.nodeSearch.value;
    renderNodes(false);
  });

  els.groupSelect.addEventListener("change", () => {
    state.groupBy = els.groupSelect.value;
    localStorage.setItem("ops_group_by", state.groupBy);
    renderNodes(false);
  });

  els.viewSwitch.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-layout]");
    if (!btn) return;
    state.layoutMode = btn.dataset.layout;
    localStorage.setItem("ops_layout_mode", state.layoutMode);
    document.documentElement.dataset.layout = state.layoutMode;
    els.viewSwitch.querySelectorAll("[data-layout]").forEach((b) => b.classList.toggle("active", b.dataset.layout === state.layoutMode));
    if (state.nodes.length) renderNodes(false);
  });

  let historySearchTimer = null;
  els.historySearch.addEventListener("input", () => {
    state.historyFilters.q = els.historySearch.value;
    state.historyFilters.limit = 30;
    clearTimeout(historySearchTimer);
    historySearchTimer = setTimeout(() => loadHistoryOnly(false), 220);
  });

  els.historyActionFilter.addEventListener("change", () => {
    state.historyFilters.action = els.historyActionFilter.value;
    state.historyFilters.limit = 30;
    loadHistoryOnly(false);
  });

  els.historyStatusFilter.addEventListener("change", () => {
    state.historyFilters.status = els.historyStatusFilter.value;
    state.historyFilters.limit = 30;
    loadHistoryOnly(false);
  });

  els.historyNodeFilter.addEventListener("change", () => {
    state.historyFilters.nodeId = els.historyNodeFilter.value;
    state.historyFilters.limit = 30;
    loadHistoryOnly(false);
  });

  els.historyResetBtn.addEventListener("click", () => {
    state.historyFilters = { action: "all", status: "all", nodeId: "", q: "", limit: 30 };
    els.historySearch.value = "";
    els.historyActionFilter.value = "all";
    els.historyStatusFilter.value = "all";
    els.historyNodeFilter.value = "";
    loadHistoryOnly(false);
  });

  els.historyMoreBtn.addEventListener("click", async () => {
    state.historyFilters.limit = Math.min(200, (state.historyFilters.limit || 30) + 30);
    els.historyMoreBtn.disabled = true;
    await loadHistoryOnly(true);
    els.historyMoreBtn.disabled = false;
  });

  els.adminSubtabs.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-subtab]");
    if (!btn) return;
    state.adminTab = btn.dataset.subtab;
    renderAdminTab(true);
  });

  els.adminContent.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-admin]");
    if (!btn) return;
    const act = btn.dataset.admin;
    const id = Number(btn.dataset.id || 0);

    if (act === "add-node") return openNodeModal(null);
    if (act === "edit-node") return openNodeModal(state.adminData.nodes.find((n) => n.id === id));
    if (act === "del-node") {
      const n = state.adminData.nodes.find((x) => x.id === id);
      return confirmDeleteModal("Delete Node", `Remove '${n.name}' from the console? Its OCI resources will not be altered.`, async () => {
        await apiFetch(`/api/admin/nodes/${id}`, { method: "DELETE" });
        showToast(`Deleted node '${n.name}'`, "success");
        await loadAdminData();
      });
    }

    if (act === "gen-key") return openKeyModal("generate");
    if (act === "import-key") return openKeyModal("import");
    if (act === "view-pubkey") return openPublicKeyModal(state.adminData.keys.find((k) => k.id === id));
    if (act === "del-key") {
      const k = state.adminData.keys.find((x) => x.id === id);
      return confirmDeleteModal("Delete OCI Key", `Permanently delete encrypted key '${k.name}'?`, async () => {
        await apiFetch(`/api/admin/keys/${id}`, { method: "DELETE" });
        showToast(`Deleted key '${k.name}'`, "success");
        await loadAdminData();
      });
    }

    if (act === "add-panel") return openPanelModal(null);
    if (act === "edit-panel") return openPanelModal(state.adminData.panels.find((p) => p.id === id));
    if (act === "test-panel") {
      btn.disabled = true;
      const orig = btn.textContent;
      btn.textContent = "Testing...";
      try {
        const res = await apiFetch(`/api/admin/panels/${id}/test`, { method: "POST" });
        showToast(`Panel connected — ${res.node_count} node(s) found`, "success");
      } catch (err) {
        showToast(err.message, "error");
      } finally {
        btn.disabled = false;
        btn.textContent = orig;
      }
      return;
    }
    if (act === "del-panel") {
      const p = state.adminData.panels.find((x) => x.id === id);
      return confirmDeleteModal("Delete Panel Integration", `Remove '${p.name}'? Bound nodes will switch to OCI-only mode.`, async () => {
        await apiFetch(`/api/admin/panels/${id}`, { method: "DELETE" });
        showToast(`Deleted panel '${p.name}'`, "success");
        await loadAdminData();
      });
    }

    if (act === "add-user") return openUserModal(null);
    if (act === "edit-user") return openUserModal(state.adminData.users.find((u) => u.id === id));
    if (act === "del-user") {
      const u = state.adminData.users.find((x) => x.id === id);
      return confirmDeleteModal("Delete User", `Permanently delete account '${u.username}'?`, async () => {
        await apiFetch(`/api/admin/users/${id}`, { method: "DELETE" });
        showToast(`Deleted user '${u.username}'`, "success");
        await loadAdminData();
      });
    }
  });

  els.nodesContainer.addEventListener("click", async (e) => {
    const copyBtn = e.target.closest("[data-copy]");
    if (copyBtn) {
      const ip = copyBtn.getAttribute("data-copy");
      if (await copyText(ip, `Copied ${ip}`)) {
        copyBtn.classList.add("copied");
        copyBtn.innerHTML = ICONS.check;
        setTimeout(() => { copyBtn.classList.remove("copied"); copyBtn.innerHTML = ICONS.copy; }, 1500);
      }
      return;
    }

    const actionBtn = e.target.closest("[data-action]");
    if (!actionBtn) return;
    const action = actionBtn.dataset.action;
    const nodeId = Number(actionBtn.dataset.id);

    if (action === "ping") {
      runNodePing(nodeId);
      return;
    }
    if (action === "view-ping") {
      openPingModal(nodeId);
      return;
    }
    if (action === "rotate") {
      state.sheetMode = "confirm";
      state.sheetNodeId = nodeId;
      renderRotateSheet();
      return;
    }
    if (action === "view-progress") {
      state.sheetMode = "progress";
      state.sheetNodeId = nodeId;
      renderRotateSheet();
      return;
    }
    if (action === "sync") {
      actionBtn.disabled = true;
      actionBtn.innerHTML = `${ICONS.spin}<span>Syncing</span>`;
      try {
        const res = await apiFetch(`/api/nodes/${nodeId}/sync`, { method: "POST" });
        showToast(`Synced ${res.oci_ip} to panel`, "success");
        await loadOverview(false);
      } catch (err) {
        showToast(err.message || "Sync failed", "error");
        renderNodes();
      }
    }
  });

  els.sheetModal.addEventListener("click", async (e) => {
    const btn = e.target.closest("[data-sheet]");
    if (!btn) return;
    const act = btn.dataset.sheet;
    if (act === "close") return closeSheet();
    if (act === "copy-new") return copyText(btn.dataset.ip, `Copied ${btn.dataset.ip}`);
    if (act === "confirm-rotate") {
      const nodeId = state.sheetNodeId;
      const node = state.nodes.find((n) => n.id === nodeId);
      btn.disabled = true;
      btn.innerHTML = `${ICONS.spin}<span>Starting</span>`;
      try {
        const res = await apiFetch(`/api/nodes/${nodeId}/rotate`, { method: "POST" });
        const steps = [
          { key: "inspect", label: "Inspect current OCI IP", status: "running", detail: "Connecting to OCI..." },
          { key: "allocate", label: "Allocate new Reserved IP", status: "pending", detail: "" },
          { key: "unassign", label: "Unassign previous Reserved IP", status: "pending", detail: "" },
          { key: "assign", label: "Assign new IP to VNIC", status: "pending", detail: "" },
          { key: "cleanup", label: "Release previous Reserved IP", status: "pending", detail: "" }
        ];
        if (node && node.has_panel) {
          steps.push({ key: "sync_panel", label: `Sync ${node.panel_name || "panel"} bindings`, status: "pending", detail: "" });
        }
        state.activeJobs[nodeId] = {
          job_id: res.job_id,
          node_id: nodeId,
          node_name: node ? node.name : `#${nodeId}`,
          status: "running",
          steps
        };
        state.sheetMode = "progress";
        renderRotateSheet();
        startPollingJob(nodeId, res.job_id);
      } catch (err) {
        closeSheet();
        showToast(err.message || "Failed to start rotation", "error");
      }
    }
  });

  els.sheetBackdrop.addEventListener("click", (e) => { if (e.target === els.sheetBackdrop) closeSheet(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && els.sheetBackdrop.classList.contains("show")) closeSheet(); });
  els.accountBtn.addEventListener("click", openAccountModal);
  els.refreshBtn.addEventListener("click", () => {
    if (state.view === "admin") loadAdminData();
    else loadOverview(true);
  });
  els.logoutBtn.addEventListener("click", async () => {
    try { await apiFetch("/api/logout", { method: "POST" }); }
    finally { window.location.href = "/login"; }
  });

  // Boot
  applyBrandTitle(state.site.site_title);
  els.navUserName.textContent = state.user.username || "";
  els.navRoleBadge.className = `role-badge role-${state.user.role || "viewer"}`;
  els.navRoleBadge.textContent = state.user.role || "viewer";
  if (state.user.role === "admin") {
    els.primaryTabs.classList.remove("hidden");
    els.mobilePrimaryTabs.classList.remove("hidden");
    els.historyAdminOpt.classList.remove("hidden");
  }
  els.groupSelect.value = state.groupBy;
  els.viewSwitch.querySelectorAll("[data-layout]").forEach((b) => b.classList.toggle("active", b.dataset.layout === state.layoutMode));
  loadOverview(false);
})();
