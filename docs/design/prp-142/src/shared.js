/* Shared sample data and helpers, inlined into each direction file by build.py. All data is invented. */
const NS = (() => {
  let seed = 20261215;
  const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296);
  const pick = (a) => a[Math.floor(rnd() * a.length)];
  const series = (n, base, vol, drift = 0) => {
    const out = []; let v = base;
    for (let i = 0; i < n; i++) { v = Math.max(base * 0.2, v + (rnd() - 0.5) * vol + drift); out.push(+v.toFixed(2)); }
    return out;
  };

  const domains = [
    { key: "care", name: "Customer Care", lead: "Priya Raman" },
    { key: "fin", name: "Finance", lead: "Marcus Oyelaran" },
    { key: "people", name: "People", lead: "Hannah Lindqvist" },
    { key: "eng", name: "Engineering", lead: "Diego Fuentes" },
    { key: "loom", name: "Loom", lead: "Aiko Tanaka" },
    { key: "legal", name: "Legal & Risk", lead: "Samuel Adeyemi" },
    { key: "field", name: "Field Operations", lead: "Corinne Baptiste" },
  ];
  const models = [
    { id: "m-41mini", name: "gpt-4.1-mini", vendor: "Azure OpenAI", region: "East US 2", share: 41 },
    { id: "m-41", name: "gpt-4.1", vendor: "Azure OpenAI", region: "East US 2", share: 22 },
    { id: "m-4o", name: "gpt-4o", vendor: "Azure OpenAI", region: "Sweden Central", share: 14 },
    { id: "m-o4mini", name: "o4-mini", vendor: "Azure OpenAI", region: "East US 2", share: 9 },
    { id: "m-phi4", name: "Phi-4", vendor: "Azure AI Foundry", region: "West US 3", share: 8 },
    { id: "m-emb", name: "text-embedding-3-large", vendor: "Azure OpenAI", region: "East US 2", share: 6 },
  ];
  const owners = ["Priya Raman", "Marcus Oyelaran", "Hannah Lindqvist", "Diego Fuentes", "Aiko Tanaka", "Samuel Adeyemi",
    "Corinne Baptiste", "Tomasz Wrona", "Leila Haddad", "Ben Whitaker", "Nadia Okafor", "Jun Park"];
  const platforms = ["Azure AI Foundry", "Azure AI Foundry", "Azure AI Foundry", "Copilot Studio", "Custom (API Management)"];
  const names = {
    care: ["Claims Intake Assistant", "Policy Q&A Helper", "Refund Triage Agent", "Call Summary Writer", "Complaint Router", "Member Onboarding Guide", "Renewal Reminder Agent"],
    fin: ["Invoice Matching Agent", "Expense Audit Assistant", "Forecast Explainer", "Vendor Risk Screener", "Month-End Close Helper", "Contract Clause Finder"],
    people: ["HR Benefits Guide", "Recruiting Screener", "Onboarding Buddy", "Leave Policy Helper", "Learning Path Advisor"],
    eng: ["Code Review Companion", "Incident Summarizer", "Release Notes Drafter", "Runbook Navigator", "Test Case Generator", "Dependency Advisor", "Log Triage Agent"],
    loom: ["Loom Research Assistant", "Loom Data Steward", "Loom Lineage Explainer", "Loom Query Coach", "Loom Catalog Tagger", "Loom Access Advisor"],
    legal: ["Contract Review Assistant", "Regulatory Watch Agent", "Privacy Request Handler", "Policy Drift Monitor"],
    field: ["Field Dispatch Planner", "Parts Lookup Agent", "Safety Checklist Coach", "Work Order Summarizer", "Site Survey Assistant"],
  };
  const special = {
    "Refund Triage Agent": { status: "In review" }, "Vendor Risk Screener": { status: "In review" },
    "Loom Access Advisor": { status: "In review" }, "Site Survey Assistant": { status: "In review" },
    "Recruiting Screener": { status: "Suspended" },
    "Log Triage Agent": { status: "Unregistered", owner: null }, "Parts Lookup Agent": { status: "Unregistered", owner: null },
    "Renewal Reminder Agent": { status: "Unregistered", owner: null },
  };
  const agents = [];
  domains.forEach((d) => names[d.key].forEach((n) => {
    const sp = special[n] || {};
    const model = pick(models.slice(0, 5));
    const base = 20 + rnd() * 380;
    const spark = series(14, base / 14, base / 110, (rnd() - 0.42) * (base / 420));
    const cost = spark.reduce((a, b) => a + b, 0) * 2.1;
    agents.push({
      id: "agt-" + Math.floor(rnd() * 0xfffff).toString(16).padStart(5, "0"),
      name: n, domain: d.name, dkey: d.key,
      owner: sp.owner === null ? null : pick(owners),
      model: model.name, platform: sp.status === "Unregistered" ? "Custom (API Management)" : pick(platforms),
      status: sp.status || "Approved",
      cost: +cost.toFixed(0), calls: Math.floor(cost * (38 + rnd() * 90)),
      p95: +(0.7 + rnd() * 3.6).toFixed(1), quality: sp.status === "Unregistered" ? null : Math.floor(71 + rnd() * 27),
      spark, trend: +(((spark[13] - spark[0]) / spark[0]) * 100).toFixed(0),
      violations: 0,
    });
  }));
  const A = (n) => agents.find((a) => a.name === n);
  /* Keep the named storylines consistent with the violations below. */
  Object.assign(A("Month-End Close Helper"), { cost: 1240, trend: 38, model: "gpt-4.1" });
  Object.assign(A("Recruiting Screener"), { model: "gpt-4o" });
  Object.assign(A("Parts Lookup Agent"), { model: "Phi-4" });
  Object.assign(A("Loom Query Coach"), { model: "gpt-4o" });
  Object.assign(A("Code Review Companion"), { cost: 936, trend: -6 });

  const policies = [
    { name: "Every agent has a named owner", scope: "All domains", mode: "Enforced", breaches: 3, updated: "Dec 2" },
    { name: "Personal data stays in approved regions", scope: "Customer Care, People", mode: "Enforced", breaches: 1, updated: "Nov 21" },
    { name: "Only approved models in production", scope: "All domains", mode: "Enforced", breaches: 2, updated: "Dec 9" },
    { name: "Monthly spend limit per agent", scope: "Finance, Engineering", mode: "Warn only", breaches: 2, updated: "Dec 11" },
    { name: "Evaluation before publication", scope: "All domains", mode: "Enforced", breaches: 1, updated: "Oct 30" },
    { name: "Human approval for write actions", scope: "Finance, Legal & Risk", mode: "Enforced", breaches: 0, updated: "Nov 4" },
    { name: "Prompt and response capture consent", scope: "People", mode: "Draft", breaches: 0, updated: "Dec 12" },
  ];
  const V = (agent, policy, sev, age, detail, state = "Open") => {
    const a = A(agent); a.violations++;
    return { agent, id: a.id, domain: a.domain, owner: a.owner, policy, sev, age, detail, state };
  };
  const violations = [
    V("Log Triage Agent", "Every agent has a named owner", "High", "6 days", "Discovered through API Management traffic, never registered"),
    V("Recruiting Screener", "Personal data stays in approved regions", "High", "2 days", "Called gpt-4o in Sweden Central with candidate records", "Suspended"),
    V("Parts Lookup Agent", "Only approved models in production", "High", "4 days", "Uses a Phi-4 deployment that has not been reviewed"),
    V("Parts Lookup Agent", "Every agent has a named owner", "Medium", "4 days", "No owner assigned since discovery"),
    V("Month-End Close Helper", "Monthly spend limit per agent", "Medium", "1 day", "$1,240 spent against a $900 limit"),
    V("Code Review Companion", "Monthly spend limit per agent", "Low", "3 days", "At 104% of limit, trending down"),
    V("Renewal Reminder Agent", "Every agent has a named owner", "Medium", "9 days", "Owner left the company on Dec 6"),
    V("Vendor Risk Screener", "Evaluation before publication", "Medium", "5 hours", "Published to Finance without a passing evaluation run", "Exception requested"),
    V("Loom Query Coach", "Only approved models in production", "Low", "12 days", "Still pinned to a retired gpt-4o version", "Acknowledged"),
  ];

  const cost = series(30, 1480, 260, 14).map((v, i) => +(v + (i % 7 > 4 ? -340 : 0)).toFixed(0));
  cost[26] += 520; cost[27] += 610;
  const costDays = cost.map((_, i) => { const d = new Date(2026, 10, 16 + i); return d.toLocaleDateString("en-US", { month: "short", day: "numeric" }); });
  const costByDomain = domains.map((d) => ({ name: d.name, v: agents.filter((a) => a.dkey === d.key).reduce((s, a) => s + a.cost, 0) }))
    .sort((a, b) => b.v - a.v);

  const sources = [
    { key: "foundry", name: "Azure AI Foundry", what: "Agents, model deployments and evaluations", state: "ok", status: "Connected",
      last: "4 minutes ago", next: "in 11 minutes", found: "31 agents, 9 deployments", scope: "5 of 7 domains", runs: [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1] },
    { key: "apim", name: "API Management", what: "Gateways, traffic and unregistered callers", state: "error", status: "Needs access",
      last: "Failed 38 minutes ago", next: "paused", found: "2 gateways, 9 agents (stale)", scope: "4 of 7 domains", runs: [1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0, 0],
      error: { title: "Worker has no access to domain Loom", body: "The sync worker identity is missing the Reader role on the Loom gateway, so traffic from 6 agents is not being collected.", fix: "Grant access" } },
    { key: "cost", name: "Cost and billing", what: "Daily spend by subscription, deployment and tag", state: "ok", status: "Connected",
      last: "Today, 06:10", next: "tomorrow, 06:00", found: "30 days of spend, 3 subscriptions", scope: "All domains", runs: [1, 1, 1, 1, 1, 2, 1, 1, 1, 1, 1, 1] },
    { key: "monitor", name: "Azure Monitor", what: "Latency, errors and traces for agents and models", state: "idle", status: "Not connected",
      last: "Never", next: "", found: "", scope: "", runs: [] },
  ];

  const attention = [
    { sev: "High", kind: "violation", title: "3 agents have no owner", body: "Log Triage Agent, Parts Lookup Agent and Renewal Reminder Agent", action: "Assign owners", go: "governance" },
    { sev: "High", kind: "source", title: "API Management stopped syncing", body: "Worker has no access to domain Loom", action: "Grant access", go: "sources" },
    { sev: "Medium", kind: "cost", title: "Finance spend is 34% over last week", body: "Month-End Close Helper passed its $900 limit yesterday", action: "Investigate cost", go: "catalog" },
    { sev: "Medium", kind: "approval", title: "4 agents are waiting for review", body: "Oldest request: Refund Triage Agent, 3 days", action: "Open review queue", go: "catalog" },
    { sev: "Low", kind: "approval", title: "1 exception request to decide", body: "Vendor Risk Screener, evaluation before publication", action: "Decide", go: "governance" },
  ];

  /* Topology subset: enough to read at 1440px. */
  const gAgents = ["Claims Intake Assistant", "Refund Triage Agent", "Invoice Matching Agent", "Month-End Close Helper", "Recruiting Screener",
    "Code Review Companion", "Log Triage Agent", "Loom Research Assistant", "Loom Query Coach", "Contract Review Assistant", "Field Dispatch Planner", "Parts Lookup Agent"];
  const tools = [
    { id: "t-crm", name: "CRM lookup", sub: "Dynamics 365 connector" }, { id: "t-search", name: "Enterprise search", sub: "Azure AI Search index" },
    { id: "t-erp", name: "Ledger query", sub: "SAP read-only tool" }, { id: "t-git", name: "Repository reader", sub: "GitHub MCP server" },
    { id: "t-ticket", name: "Ticket writer", sub: "ServiceNow action" }, { id: "t-sql", name: "Loom SQL runner", sub: "Bounded query tool" },
  ];
  const data = [
    { id: "d-claims", name: "Claims records", sub: "Contains personal data" }, { id: "d-ledger", name: "General ledger", sub: "Finance restricted" },
    { id: "d-hr", name: "Candidate profiles", sub: "Contains personal data" }, { id: "d-lake", name: "Loom lakehouse", sub: "142 governed tables" },
    { id: "d-docs", name: "Contract library", sub: "SharePoint, 18k files" },
  ];
  const gateways = [{ id: "g-main", name: "Corporate AI gateway", sub: "API Management, East US 2" }, { id: "g-loom", name: "Loom gateway", sub: "API Management, West US 3" }];
  const nodes = [
    ...gAgents.map((n) => { const a = A(n); return { id: a.id, type: "agent", name: a.name, sub: a.domain, status: a.status, dkey: a.dkey, ref: a }; }),
    ...gateways.map((g) => ({ ...g, type: "gateway", status: g.id === "g-loom" ? "Not syncing" : "Healthy" })),
    ...models.slice(0, 5).map((m) => ({ id: m.id, type: "model", name: m.name, sub: m.vendor + ", " + m.region, status: m.name === "Phi-4" ? "Not reviewed" : "Approved" })),
    ...tools.map((t) => ({ ...t, type: "tool", status: "Approved" })),
    ...data.map((d) => ({ ...d, type: "data", status: "Governed" })),
  ];
  const id = (n) => A(n).id;
  const E = [
    ["Claims Intake Assistant", "g-main"], ["Refund Triage Agent", "g-main"], ["Invoice Matching Agent", "g-main"], ["Month-End Close Helper", "g-main"],
    ["Recruiting Screener", "g-main"], ["Code Review Companion", "g-main"], ["Log Triage Agent", "g-main"], ["Contract Review Assistant", "g-main"],
    ["Field Dispatch Planner", "g-main"], ["Loom Research Assistant", "g-loom"], ["Loom Query Coach", "g-loom"], ["Parts Lookup Agent", "g-loom"],
    ["Claims Intake Assistant", "t-crm"], ["Refund Triage Agent", "t-crm"], ["Refund Triage Agent", "t-ticket"], ["Invoice Matching Agent", "t-erp"],
    ["Month-End Close Helper", "t-erp"], ["Recruiting Screener", "t-search"], ["Code Review Companion", "t-git"], ["Log Triage Agent", "t-ticket"],
    ["Loom Research Assistant", "t-search"], ["Loom Research Assistant", "t-sql"], ["Loom Query Coach", "t-sql"], ["Contract Review Assistant", "t-search"],
    ["Field Dispatch Planner", "t-ticket"], ["Parts Lookup Agent", "t-erp"],
  ].map(([a, b]) => [id(a), b]).concat([
    ["g-main", "m-41mini"], ["g-main", "m-41"], ["g-main", "m-4o"], ["g-main", "m-o4mini"], ["g-loom", "m-41"], ["g-loom", "m-phi4"], ["g-loom", "m-41mini"],
    ["t-crm", "d-claims"], ["t-erp", "d-ledger"], ["t-search", "d-docs"], ["t-search", "d-hr"], ["t-sql", "d-lake"], ["t-git", "d-docs"],
  ]);
  const neighbours = (nid) => { const s = new Set([nid]); E.forEach(([a, b]) => { if (a === nid) s.add(b); if (b === nid) s.add(a); }); return s; };

  const P = {
    home: '<path d="M4 11l8-7 8 7v8a1 1 0 0 1-1 1h-4v-6h-6v6H5a1 1 0 0 1-1-1z"/>',
    map: '<circle cx="6" cy="6" r="2.5"/><circle cx="18" cy="8" r="2.5"/><circle cx="9" cy="18" r="2.5"/><path d="M8.3 7l7.3.7M7 8.4l1.4 7.2M11 16.6l5.4-6.6"/>',
    list: '<path d="M8 6h12M8 12h12M8 18h12"/><circle cx="4" cy="6" r=".8"/><circle cx="4" cy="12" r=".8"/><circle cx="4" cy="18" r=".8"/>',
    shield: '<path d="M12 3l7 3v5c0 4.6-2.9 8.3-7 10-4.100-1.700-7-5.400-7-10V6z"/><path d="M9 12l2.200 2.200L15.500 10"/>',
    plug: '<path d="M9 3v5M15 3v5M6 8h12v3a6 6 0 0 1-12 0zM12 17v4"/>',
    search: '<circle cx="11" cy="11" r="6.5"/><path d="M16 16l4.500 4.500"/>',
    sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2.500M12 19.500V22M2 12h2.500M19.500 12H22M5 5l1.800 1.800M17.200 17.200L19 19M5 19l1.800-1.800M17.200 6.800L19 5"/>',
    moon: '<path d="M20 14.500A8 8 0 0 1 9.500 4a8 8 0 1 0 10.500 10.500z"/>',
    chev: '<path d="M9 6l6 6-6 6"/>', down: '<path d="M6 9l6 6 6-6"/>',
    alert: '<path d="M12 4l9 16H3z"/><path d="M12 10v4.500M12 17.300v.200"/>',
    check: '<path d="M5 12.500l4.500 4.500L19 7.500"/>', x: '<path d="M6 6l12 12M18 6L6 18"/>',
    clock: '<circle cx="12" cy="12" r="8.500"/><path d="M12 7.500V12l3 2"/>',
    coin: '<circle cx="12" cy="12" r="8.500"/><path d="M14.500 9.300c-.500-.900-1.400-1.300-2.500-1.300-1.500 0-2.600.800-2.600 2 0 2.800 5.300 1.200 5.300 4 0 1.200-1.200 2-2.700 2-1.200 0-2.200-.500-2.700-1.400M12 6.500V8M12 16v1.500"/>',
    agent: '<rect x="5" y="8" width="14" height="11" rx="3"/><path d="M12 8V4.500M9.500 13v1.500M14.500 13v1.500"/><circle cx="12" cy="3.800" r="1"/>',
    model: '<path d="M12 3l8 4.500v9L12 21l-8-4.500v-9z"/><path d="M4 7.500l8 4.500 8-4.500M12 12v9"/>',
    tool: '<path d="M14.500 6.500a4 4 0 0 0 5 5L11 20a2.100 2.100 0 0 1-3-3l8.500-8.500z" transform="rotate(-8 12 12)"/>',
    data: '<ellipse cx="12" cy="6" rx="7" ry="2.800"/><path d="M5 6v6c0 1.500 3.100 2.800 7 2.800s7-1.300 7-2.800V6M5 12v6c0 1.500 3.100 2.800 7 2.800s7-1.300 7-2.800v-6"/>',
    gateway: '<path d="M4 20V9l8-5 8 5v11M9 20v-6h6v6"/>',
    filter: '<path d="M4 6h16l-6 7v5l-4 2v-7z"/>',
    spark: '<path d="M12 3l1.800 5.200L19 10l-5.200 1.800L12 17l-1.800-5.200L5 10l5.200-1.800zM18.500 16l.700 2 2 .700-2 .700-.700 2-.700-2-2-.700 2-.700z"/>',
    arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>', user: '<circle cx="12" cy="8" r="3.500"/><path d="M5 20c.600-3.500 3.400-5.500 7-5.500s6.400 2 7 5.500"/>',
    refresh: '<path d="M19.500 12a7.500 7.500 0 1 1-2.200-5.300M19.500 4v4h-4"/>', plus: '<path d="M12 5v14M5 12h14"/>',
    doc: '<path d="M7 3h7l4 4v14H7z"/><path d="M14 3v4h4M10 12h5M10 16h5"/>', bell: '<path d="M6 16V11a6 6 0 0 1 12 0v5l1.500 2h-15zM10 20.500h4"/>',
    gear: '<circle cx="12" cy="12" r="3"/><path d="M12 3v2.500M12 18.500V21M3 12h2.500M18.500 12H21M5.600 5.600l1.800 1.800M16.600 16.600l1.800 1.800M5.600 18.400l1.800-1.800M16.600 7.400l1.800-1.800"/>',
    chart: '<path d="M4 20V4M4 20h16M8 16v-4M12 16V8M16 16v-6"/>', star: '<path d="M12 4l2.400 5 5.400.700-4 3.800 1 5.500L12 16.400 7.200 19l1-5.500-4-3.800 5.400-.700z"/>',
    panel: '<rect x="3.500" y="4.500" width="17" height="15" rx="2"/><path d="M9 4.500v15"/>', play: '<path d="M8 5.500v13l10.500-6.500z"/>',
    send: '<path d="M4 12l16-7-6 15-3-6z"/>', zoom: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  };
  const icon = (n, s = 16, cls = "") =>
    `<svg class="i ${cls}" width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${P[n] || ""}</svg>`;

  const spark = (vals, w = 80, h = 22, o = {}) => {
    const mn = Math.min(...vals), mx = Math.max(...vals), r = mx - mn || 1;
    const pts = vals.map((v, i) => [(i / (vals.length - 1)) * (w - 2) + 1, h - 2 - ((v - mn) / r) * (h - 4)]);
    const d = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join("");
    const fill = o.fill ? `<path d="${d}L${w - 1} ${h}L1 ${h}Z" fill="${o.color || "currentColor"}" opacity=".14"/>` : "";
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true">${fill}<path d="${d}" fill="none" stroke="${o.color || "currentColor"}" stroke-width="${o.sw || 1.4}" stroke-linejoin="round" stroke-linecap="round"/>${o.dot ? `<circle cx="${pts.at(-1)[0]}" cy="${pts.at(-1)[1]}" r="2" fill="${o.color || "currentColor"}"/>` : ""}</svg>`;
  };

  /* Cost chart: returns SVG markup; styling comes from CSS classes (.cc-grid, .cc-line, .cc-area, .cc-axis, .cc-mark). */
  const costChart = (w, h, o = {}) => {
    const pl = 44, pr = 12, pt = 10, pb = 22, mx = 3000, iw = w - pl - pr, ih = h - pt - pb;
    const x = (i) => pl + (i / (cost.length - 1)) * iw, y = (v) => pt + ih - (v / mx) * ih;
    const line = cost.map((v, i) => (i ? "L" : "M") + x(i).toFixed(1) + " " + y(v).toFixed(1)).join("");
    let g = "";
    [0, 1000, 2000, 3000].forEach((t) => { g += `<line class="cc-grid" x1="${pl}" x2="${w - pr}" y1="${y(t)}" y2="${y(t)}"/><text class="cc-axis" x="${pl - 8}" y="${y(t) + 3.5}" text-anchor="end">$${t / 1000}k</text>`; });
    [0, 7, 14, 21, 29].forEach((i) => { g += `<text class="cc-axis" x="${x(i)}" y="${h - 5}" text-anchor="${i === 29 ? "end" : i ? "middle" : "start"}">${costDays[i]}</text>`; });
    const bars = o.bars ? cost.map((v, i) => `<rect class="cc-bar${i >= 26 && i <= 27 ? " hot" : ""}" x="${(x(i) - iw / 70).toFixed(1)}" width="${(iw / 35).toFixed(1)}" y="${y(v).toFixed(1)}" height="${(pt + ih - y(v)).toFixed(1)}" rx="1.5"><title>${costDays[i]}: $${v.toLocaleString()}</title></rect>`).join("") : "";
    const body = o.bars ? bars : `<path class="cc-area" d="${line}L${x(29)} ${pt + ih}L${pl} ${pt + ih}Z"/><path class="cc-line" d="${line}"/>`;
    const mark = `<g class="cc-mark"><line x1="${x(27)}" x2="${x(27)}" y1="${y(cost[27]) - 4}" y2="${pt + 2}"/><circle cx="${x(27)}" cy="${y(cost[27])}" r="3.500"/><text x="${x(27) - 8}" y="${pt + 10}" text-anchor="end">${o.note || "Month-end close run"}</text></g>`;
    return `<svg viewBox="0 0 ${w} ${h}" width="100%" role="img" aria-label="Daily AI spend for the last 30 days, peaking on ${costDays[27]}">${g}${body}${mark}</svg>`;
  };

  const money = (n) => "$" + Math.round(n).toLocaleString("en-US");
  const total = cost.reduce((a, b) => a + b, 0);
  const prev = total / 1.12;

  const initTheme = (def) => {
    const root = document.documentElement, btn = document.getElementById("themeToggle");
    const set = (t) => { root.dataset.theme = t; if (btn) { btn.innerHTML = icon(t === "dark" ? "sun" : "moon", 16); btn.setAttribute("aria-label", "Switch to " + (t === "dark" ? "light" : "dark") + " theme"); btn.title = btn.getAttribute("aria-label"); } };
    set(def); if (btn) btn.addEventListener("click", () => set(root.dataset.theme === "dark" ? "light" : "dark"));
  };
  /* Screens are <section data-screen="x">; anything with data-go="x" navigates. */
  const router = (first, onShow) => {
    const show = (s) => {
      document.querySelectorAll("[data-screen]").forEach((el) => { el.hidden = el.dataset.screen !== s; });
      document.querySelectorAll("[data-go]").forEach((el) => { if (el.dataset.nav !== undefined) el.setAttribute("aria-current", el.dataset.go === s ? "page" : "false"); });
      document.documentElement.dataset.view = s; if (onShow) onShow(s);
    };
    document.addEventListener("click", (e) => { const t = e.target.closest("[data-go]"); if (t) { e.preventDefault(); show(t.dataset.go); } });
    show(first); return show;
  };
  const initials = (n) => n.split(" ").map((p) => p[0]).slice(0, 2).join("");

  return { domains, models, agents, policies, violations, cost, costDays, costByDomain, sources, attention, nodes, edges: E, neighbours, tools, data, gateways,
    icon, spark, costChart, money, total, prev, initTheme, router, initials, A };
})();
