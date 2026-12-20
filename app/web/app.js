/* Cuanta: interface. Research (Terminal), Factors, Backtest and Paper, on top of the local engine. */
"use strict";
const TOKEN = document.querySelector('meta[name="cuanta-token"]').content;
const $ = s => document.querySelector(s);
const V = $("#vista");
const VISTAS = {};

// ------------------------------------------------------------------ format
const nf2 = new Intl.NumberFormat("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2, useGrouping: "always" });
const nf0 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0, useGrouping: "always" });
const nf1 = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });
const eur = (v, dec = 2) => v == null ? "—" : (dec ? nf2 : nf0).format(v);
const eurS = (v, dec = 2) => v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + (dec ? nf2 : nf0).format(Math.abs(v));
const pct = (v, d = 1) => v == null ? "—" : (v * 100).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d }) + "%";
const pctS = (v, d = 1) => v == null ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + pct(Math.abs(v), d);
const num = (v, d = 2) => v == null ? "—" : v.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
const cls = v => v == null ? "" : v > 0 ? "pos" : v < 0 ? "neg" : "";
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const MESES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const fecha = f => f ? new Date(f.slice(0, 10) + "T12:00").toLocaleDateString("en-US", { day: "numeric", month: "short", year: "numeric" }) : "—";
const cssv = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const vacio = (t, txt, accion = "") => `<div class="vacio"><h2>${t}</h2><p>${txt}</p>${accion}</div>`;
const cab = (t, sub, controles = "") => `<div class="cabecera"><div><h1>${t}</h1>${sub ? `<p>${sub}</p>` : ""}</div><div class="controles">${controles}</div></div>`;
let MARINO = "#e8e8e8";

async function api(ruta, cuerpo) {
  const r = await fetch(ruta, {
    method: cuerpo ? "POST" : "GET",
    headers: { "X-Cuanta-Token": TOKEN, "Content-Type": "application/json" },
    body: cuerpo ? JSON.stringify(cuerpo) : undefined,
  });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || "Error " + r.status);
  return j;
}
function avisar(txt, error) {
  const t = $("#aviso");
  t.textContent = txt; t.className = "toast" + (error ? " error" : ""); t.hidden = false;
  clearTimeout(avisar.t); avisar.t = setTimeout(() => t.hidden = true, 3600);
}
// Downsample a series to ~n points for drawing (calculations use all of them).
function muestrear(fechas, series, n = 700) {
  const k = Math.max(1, Math.ceil(fechas.length / n)), idx = [];
  for (let i = 0; i < fechas.length; i += k) idx.push(i);
  if (idx[idx.length - 1] !== fechas.length - 1) idx.push(fechas.length - 1);
  return { fechas: idx.map(i => fechas[i]), series: series.map(s => idx.map(i => s[i])) };
}
const fechaEje = f => MESES[+f.slice(5, 7) - 1] + " " + f.slice(2, 4);

// ------------------------------------------------------------------ backtest
const NOMBRES = {
  compra_mantener: "Buy and hold", tendencia: "Trend", cruce_medias: "Moving-average crossover",
  reversion_rsi: "RSI mean reversion", momento_relativo: "Relative momentum",
};
const PARAM = {
  ventana: "lookback (bars)", vol_objetivo: "target volatility", ventana_vol: "volatility lookback",
  largo_corto: "also short", rapida: "fast average", lenta: "slow average", n: "RSI period",
  entrada: "enter below", salida: "exit above", saltar: "skip the last (bars)",
  top: "assets held", solo_positivos: "only if rising",
};
const FREC = { diaria: "Every day", semanal: "Every week", mensual: "Every month" };
const COSTES = { minorista: "retail", institucional: "institutional", sin_costes: "zero" };
let CAT = null;
const BT = { cfg: JSON.parse(localStorage.getItem("cuanta-bt") || "null"), res: null, cargando: false };
const CFG0 = { tickers: "SPY TLT GLD BTC-USD", estrategia: "tendencia", parametros: {}, frecuencia: "semanal", costes: "minorista", desde: "",
  capital: 100000, reparto: { metodo: "estrategia" }, reglas: {} };
const REPARTOS = { estrategia: "as the strategy says", igual: "equally", inversa_vol: "by inverse volatility",
  paridad_riesgo: "by risk parity", hrp: "with HRP", min_varianza: "by minimum variance" };
const pctIn = v => v ? String(+(v * 100).toFixed(2)) : "";
const leerPct = s => { const x = parseFloat(String(s)); return isFinite(x) && x > 0 ? x / 100 : 0; };

function frase(cfg) {
  const est = CAT.estrategias.find(e => e.nombre === cfg.estrategia);
  const sel = (id, opciones, v) => `<select id="${id}" class="f-sel">${Object.entries(opciones).map(([k, n]) => `<option value="${k}" ${k === v ? "selected" : ""}>${n}</option>`).join("")}</select>`;
  const params = Object.entries(est.parametros).map(([k, d]) => {
    const v = cfg.parametros[k] ?? d;
    const enRejilla = est.rejilla[k] ? `<span class="f-rej" title="Walk-forward also tries ${est.rejilla[k].join(", ")}">↻</span>` : "";
    return typeof d === "boolean"
      ? `<label class="f-p"><input type="checkbox" data-p="${k}" ${v ? "checked" : ""}> ${PARAM[k] || k}</label>`
      : `<label class="f-p">${PARAM[k] || k}${enRejilla} <input class="f-in f-num" data-p="${k}" value="${v}" size="${String(v).length + 1}"></label>`;
  }).join("");
  return `<form id="f-bt" class="f-frase" autocomplete="off">
    <p class="f-linea">${sel("f-frec", FREC, cfg.frecuencia)}, run ${sel("f-est", Object.fromEntries(CAT.estrategias.map(e => [e.nombre, NOMBRES[e.nombre] || e.nombre])), cfg.estrategia)}
      on <input id="f-tk" class="f-in f-tk" value="${esc(cfg.tickers)}" spellcheck="false" size="${Math.max(14, cfg.tickers.length + 1)}">
      from <input id="f-desde" class="f-in" type="date" value="${esc(cfg.desde)}"> with ${sel("f-costes", COSTES, cfg.costes)} costs.</p>
    <p class="f-linea f-linea2">With <input id="f-capital" class="f-in f-num" value="${nf0.format(cfg.capital || 100000)}" size="${nf0.format(cfg.capital || 100000).length + 1}"> of capital, weight ${sel("f-reparto", REPARTOS, (cfg.reparto || {}).metodo || "estrategia")};
      exit at a <input class="f-in f-pct" data-r="stop" value="${pctIn((cfg.reglas || {}).stop)}" placeholder="—" size="3">% stop,
      a <input class="f-in f-pct" data-r="objetivo" value="${pctIn((cfg.reglas || {}).objetivo)}" placeholder="—" size="3">% target
      or a <input class="f-in f-pct" data-r="trailing" value="${pctIn((cfg.reglas || {}).trailing)}" placeholder="—" size="3">% trailing stop.
      Market impact <input class="f-in f-num" data-rn="impacto" value="${(cfg.reglas || {}).impacto ? String((cfg.reglas || {}).impacto) : ""}" placeholder="—" size="3">
      and at most <input class="f-in f-pct" data-r="participacion_max" value="${pctIn((cfg.reglas || {}).participacion_max)}" placeholder="—" size="3">% of daily volume.</p>
    <p class="f-desc">${esc(est.descripcion)}</p>
    ${params ? `<div class="f-params">${params}</div>` : ""}
    <div class="f-acc"><button class="btn" id="b-probar">${BT.cargando ? "Running…" : "Run"}</button>
      <span class="tenue">No date: from the first available bar. ↻ = walk-forward also tries other values. — = rule off. Impact: square-root-law coefficient (0.5–1 is typical).</span></div>
  </form>`;
}

function leerFrase() {
  const est = $("#f-est").value, cfg = { tickers: $("#f-tk").value, estrategia: est, frecuencia: $("#f-frec").value,
    costes: $("#f-costes").value, desde: $("#f-desde").value, parametros: {},
    capital: +String($("#f-capital").value).replace(/,/g, "") || 100000, reparto: { metodo: $("#f-reparto").value }, reglas: {} };
  document.querySelectorAll("[data-r]").forEach(i => { const v = leerPct(i.value); if (v) cfg.reglas[i.dataset.r] = v; });
  document.querySelectorAll("[data-rn]").forEach(i => { const v = parseFloat(i.value); if (v > 0) cfg.reglas[i.dataset.rn] = v; });
  if (est === (BT.cfg || {}).estrategia) document.querySelectorAll("[data-p]").forEach(i => cfg.parametros[i.dataset.p] = i.type === "checkbox" ? i.checked : i.value);
  return cfg;
}

VISTAS.backtest = async () => {
  if (!CAT) CAT = await api("/api/catalogo");
  BT.cfg = { ...CFG0, ...(BT.cfg || {}) };
  V.innerHTML = cab("Backtest", "Write the strategy as a sentence. Every result comes with its out-of-sample test and its luck test.") + frase(BT.cfg) + `<div id="bt-res"></div>`;
  const re = () => { BT.cfg = leerFrase(); VISTAS.backtest(); };
  ["#f-est"].forEach(s => $(s).onchange = re);
  $("#f-tk").oninput = e => e.target.size = Math.max(14, e.target.value.length + 1);
  document.querySelectorAll(".f-num").forEach(i => i.oninput = () => i.size = i.value.length + 1);
  $("#f-bt").onsubmit = async e => {
    e.preventDefault();
    BT.cfg = leerFrase();
    localStorage.setItem("cuanta-bt", JSON.stringify(BT.cfg));
    BT.cargando = true; $("#b-probar").textContent = "Running…"; $("#b-probar").disabled = true;
    try { BT.res = await api("/api/backtest", BT.cfg); }
    catch (err) { avisar(err.message, true); }
    finally { BT.cargando = false; VISTAS.backtest(); }
  };
  if (BT.res) pintarResultado(BT.res);
  else if (!BT.cargando) $("#f-bt").requestSubmit();
};

function veredicto(r) {
  const m = r.metricas, wf = r.walk_forward;
  if (!wf) return `<section class="r-cuanto"><div class="r-cifra">${num(m.sharpe)}</div><p class="bt-eti">Sharpe, ${fecha(r.fechas[0])} – ${fecha(r.fechas[r.fechas.length - 1])}</p>
    <p class="r-frase">With no parameters to choose, nothing can be overfitted. Annual return <b>${pct(m.cagr)}</b>, max drawdown <b class="neg">${pct(m.caida_maxima)}</b>.</p></section>`;
  const o = wf.metricas, t = wf.tus_parametros, dif = o.sharpe - t.sharpe, dsr = o.sharpe_deflactado;
  const prob = dsr == null ? "—" : dsr > 0.99 ? "over 99%" : dsr < 0.01 ? "under 1%" : pct(dsr, 0);
  return `<section class="r-cuanto">
    <div class="r-cifra ${o.sharpe < 0 ? "neg" : ""}">${num(o.sharpe)}</div>
    <p class="bt-eti">Out-of-sample Sharpe, ${fecha(wf.fechas[0])} – ${fecha(wf.fechas[wf.fechas.length - 1])}</p>
    <p class="r-frase">Every ${wf.prueba_meses} months, walk-forward picked the parameters using the previous ${wf.entreno_anios} years, without seeing what came next.
      With your parameters fixed, over the same dates, the Sharpe would have been <b>${num(t.sharpe)}</b>:
      ${Math.abs(dif) < 0.05 ? "picking them in hindsight barely changes anything" : dif < 0 ? `picking them in hindsight costs <b class="neg">${num(-dif)}</b>` : `picking them in hindsight adds <b class="pos">${num(dif)}</b>`}.
      Out of sample it makes <b class="${cls(o.cagr)}">${pctS(o.cagr)}</b> a year with a max drawdown of <b class="neg">${pct(o.caida_maxima)}</b>.
      Probability that the true Sharpe is positive, after discounting the ${o.combinaciones} combinations tried: <b>${prob}</b>.</p>
  </section>`;
}

function tablaMetricas(r) {
  const wf = r.walk_forward, cols = [["Your parameters", r.metricas, r.fechas], ...(wf ? [["Out of sample", wf.metricas, wf.fechas]] : []), ["Buy and hold", r.metricas_ref, r.fechas]];
  const filas = [
    ["Annual return", m => `<span class="${cls(m.cagr)}">${pctS(m.cagr)}</span>`],
    ["Volatility", m => pct(m.volatilidad)],
    ["Sharpe", m => num(m.sharpe)],
    ["Sortino", m => num(m.sortino)],
    ["Max drawdown", m => `<span class="neg">${pct(m.caida_maxima)}</span>`],
    ["Longest time under water", m => m.dias_bajo_maximo == null ? "—" : nf0.format(m.dias_bajo_maximo) + " days"],
    ["Calmar", m => num(m.calmar)],
    ["Turnover", m => m.rotacion_anual == null ? "—" : num(m.rotacion_anual, 1) + "× a year"],
    ["Trading cost", m => m.coste_anual == null ? "—" : pct(m.coste_anual, 2) + " a year"],
    ["Average exposure", m => m.exposicion_media == null ? "—" : pct(m.exposicion_media, 0)],
    ["Beta vs buy and hold", m => m.beta == null ? "—" : num(m.beta)],
    ["Annual alpha", m => m.alfa_anual == null ? "—" : `<span class="${cls(m.alfa_anual)}">${pctS(m.alfa_anual)}</span>`],
    ["Information ratio", m => m.ratio_informacion == null ? "—" : num(m.ratio_informacion)],
    ["Worst 5% of days (VaR 95)", m => m.var_95 == null ? "—" : `<span class="neg">${pct(m.var_95, 2)}</span>`],
    ["Average of that 5% (CVaR 95)", m => m.cvar_95 == null ? "—" : `<span class="neg">${pct(m.cvar_95, 2)}</span>`],
    ["Skewness", m => m.asimetria == null ? "—" : num(m.asimetria)],
    ["Ulcer (drawdown pain)", m => m.ulcer == null ? "—" : pct(m.ulcer)],
    ["Financing", m => m.financiacion_anual == null ? "—" : pct(m.financiacion_anual, 2) + " a year"],
    ["Stop exits", m => m.salidas_por_stop == null ? "—" : nf0.format(m.salidas_por_stop)],
  ];
  return `<table class="bt-t"><thead><tr><th></th>${cols.map(([n, , f]) => `<th class="n">${n}<span class="sub">${f[0].slice(0, 4)}–${f[f.length - 1].slice(0, 4)}</span></th>`).join("")}</tr></thead>
    <tbody>${filas.map(([n, fn]) => `<tr><td>${n}</td>${cols.map(([, m]) => `<td class="n">${fn(m)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
}

function franjaWF(wf) {
  const clave = p => Object.entries(p).map(([k, v]) => `${PARAM[k] || k} ${v}`).join(" · ");
  const combos = [...new Set(wf.tramos.map(t => clave(t.parametros)))];
  const tonos = ["var(--tinta)", "var(--tinta-2)", "var(--tinta-3)", "var(--linea)", "#5a5a5a", "#8a8a8a"];
  const ton = c => tonos[combos.indexOf(c) % tonos.length];
  const cuenta = c => wf.tramos.filter(t => clave(t.parametros) === c).length;
  return `<div class="wf-franja">${wf.tramos.map(t => `<i style="background:${ton(clave(t.parametros))}" title="${fecha(t.desde)} – ${fecha(t.hasta)}: ${esc(clave(t.parametros))} · test Sharpe ${num(t.prueba)}"></i>`).join("")}</div>
    <div class="wf-eje"><span>${wf.tramos[0].desde.slice(0, 4)}</span><span>${wf.tramos[wf.tramos.length - 1].hasta.slice(0, 4)}</span></div>
    <div class="i-ley wf-ley">${combos.map(c => `<span><i style="background:${ton(c)}"></i>${esc(c)} · ${cuenta(c)} of ${wf.tramos.length} windows</span>`).join("")}</div>`;
}

function tablaMensual(m) {
  const anios = Object.keys(m).sort().reverse();
  return `<div class="tabla-ancha"><table class="bt-mes"><thead><tr><th></th>${MESES.map(x => `<th class="n">${x}</th>`).join("")}<th class="n">Year</th></tr></thead><tbody>
    ${anios.map(a => { const v = m[a], an = v.reduce((p, x) => x == null ? p : p * (1 + x), 1) - 1;
      const celda = x => x == null ? `<td></td>` : `<td class="n mc" style="background:rgba(${x >= 0 ? cssv("--pos-rgb") : cssv("--neg-rgb")},${(Math.min(Math.abs(x) / 0.06, 1) * .5 + .06).toFixed(2)})">${num(x * 100, 1)}</td>`;
      return `<tr><td>${a}</td>${v.map(celda).join("")}<td class="n ${cls(an)}"><b>${num(an * 100, 1)}</b></td></tr>`; }).join("")}
  </tbody></table></div>`;
}

function pintarResultado(r) {
  const wf = r.walk_forward;
  const fuera = wf ? (() => { const k = r.fechas.indexOf(wf.fechas[0]), f = r.capital[k] / wf.capital[0]; return r.fechas.map((_, i) => i < k ? null : wf.capital[i - k] * f); })() : null;
  const s = muestrear(r.fechas, [r.capital, r.referencia, ...(fuera ? [fuera] : []), r.caida]);
  const pesos = Object.entries(r.pesos_finales).filter(([, w]) => Math.abs(w) > 1e-4);
  $("#bt-res").innerHTML = veredicto(r) + seccionRobustez(r) + `
    <section class="panel bt-graf">
      <div class="graf" id="g-cap"></div>
      <div class="graf" id="g-dd"></div>
    </section>
    <section class="panel"><h2>Numbers</h2>${tablaMetricas(r)}</section>
    <div class="rejilla r2">
      <section class="panel">${wf ? `<h2>What walk-forward picked</h2><p class="tenue bt-nota">Each strip is a ${wf.prueba_meses}-month window; its shade, the parameters that won over the previous ${wf.entreno_anios} years. If they change a lot, the strategy depends on fitting luck.</p>${franjaWF(wf)}` : `<h2>Walk-forward</h2><p class="tenue">This strategy has no parameters to choose.</p>`}
      </section>
      <section class="panel"><h2>Final portfolio</h2>
        <table class="r-t"><tbody>${pesos.length ? pesos.map(([t, w]) => `<tr><td><a href="#terminal/${encodeURIComponent(t)}">${esc(t)}</a><span class="sub">${esc(r.nombres[t] || "")}</span></td><td class="n">${pct(w)}</td></tr>`).join("") : `<tr><td class="tenue">All in cash</td><td></td></tr>`}</tbody></table>
      </section>
    </div>
    <section class="panel"><h2>Month by month (%)</h2>${tablaMensual(r.mensual)}</section>
    <section class="panel"><div class="panel-cab"><h2>Trades</h2><span class="tenue">${nf0.format(r.n_operaciones)} in total · costs ${eur(r.costes_totales, 0)} on starting capital of ${eur(r.config.capital, 0)}</span></div>
      <div class="tabla-ancha"><table><thead><tr><th>Date</th><th>Asset</th><th class="n">Quantity</th><th class="n">Price</th><th class="n">Fee</th></tr></thead><tbody>
      ${r.operaciones.slice(0, 25).map(o => { const sal = r.salidas.find(x => x[0] === o.fecha && x[1] === o.ticker); return `<tr><td>${fecha(o.fecha)}</td><td>${esc(o.ticker)}${sal ? ` <span class="rb-tag">${esc({ objetivo: "target", "stop dinámico": "trailing stop" }[sal[2]] || sal[2])}</span>` : ""}</td><td class="n ${cls(o.cantidad)}">${eurS(o.cantidad, 4)}</td><td class="n">${eur(o.precio)}</td><td class="n tenue">${eur(o.comision)}</td></tr>`; }).join("")}</tbody></table></div>
    </section>
    <section class="panel bt-paper"><h2>Follow it in paper</h2>
      <form class="fila" id="f-paper">
        <label class="campo">Name<input name="nombre" placeholder="${esc(NOMBRES[r.config.estrategia] + " · " + r.config.tickers.slice(0, 3).join(" "))}"></label>
        <label class="campo">Capital<input name="capital" type="number" value="${r.config.capital}" step="1000"></label>
        <label class="campo">Start<input name="empezar" type="date" title="Empty: from the next bar. With a date: a replay on data already known."></label>
        <button class="btn">Create account</button>
      </form>
      <p class="nota">Without a date, the account starts at the next bar and only trades on data that does not exist yet. With a past date it is a replay: useful to see how it works, but it proves nothing.</p>
    </section>`;
  const neutro = cssv("--serie-ref"), A = cssv("--serie-a"), B = cssv("--serie-b");
  // Log scale: the same vertical distance is the same return, wherever it starts.
  const lg = a => a.map(v => v == null || v <= 0 ? null : Math.log10(v));
  G.linea($("#g-cap"), { etiquetas: s.fechas.map(fechaEje), titulos: s.fechas.map(fecha), alto: 340, cabecera: `Capital · log scale · start ${eur(r.config.capital, 0)}`,
    fmt: v => G.compacto(Math.pow(10, v)), fmtTip: v => eur(Math.pow(10, v), 0),
    series: [{ nombre: "Your parameters", valores: lg(s.series[0]), color: A }, ...(fuera ? [{ nombre: "Out of sample", valores: lg(s.series[2]), color: B, discontinua: true }] : []),
      { nombre: "Buy and hold", valores: lg(s.series[1]), color: neutro, ancho: 1 }] });
  G.linea($("#g-dd"), { etiquetas: s.fechas.map(fechaEje), titulos: s.fechas.map(fecha), alto: 130, fmt: v => pct(v, 0), fmtTip: v => pct(v), cabecera: "Drawdown from peak",
    series: [{ nombre: "Your parameters", valores: s.series[s.series.length - 1], color: cssv("--neg"), ancho: 1 }], desde0: true, relleno: .22 });
  pintarRobustez(r);
  $("#f-paper").onsubmit = async e => {
    e.preventDefault();
    const f = e.target;
    try {
      const c = await api("/api/paper/crear", { ...BT.cfg, nombre: f.nombre.value, capital: +f.capital.value, empezar: f.empezar.value });
      avisar("Account created"); location.hash = "#paper/" + c.id;
    } catch (err) { avisar(err.message, true); }
  };
}

// ------------------------------------------------------------------ robustez
const nombreCombo = c => Object.entries(c).map(([k, v]) => `${PARAM[k] || k} ${v}`).join(" · ");

function seccionRobustez(r) {
  const rb = r.robustez;
  if (!rb) return "";
  const b = rb.bootstrap, filas = [];
  if (rb.pbo) {
    const p = rb.pbo.pbo;
    filas.push([pct(p, 0), p < 0.2 ? "pos" : p < 0.4 ? "" : "neg", "Overfitting (PBO)",
      `I split the history into ${rb.pbo.bloques} blocks and tried all ${nf0.format(rb.pbo.particiones)} ways of using half of them for training.
       The best combination on that half landed below the median on the other half <b>${pct(p, 0)}</b> of the time.
       ${p < 0.2 ? "Choosing parameters here does add something." : p < 0.4 ? "There is something, but it is noisy." : rb.mapa && rb.mapa.ratio_meseta >= 0.8 ? "The combinations perform alike: picking one over another adds nothing, but there is no misleading peak either." : "Choosing parameters here is close to a coin flip."}
       It lost money out of sample in ${pct(rb.pbo.prob_perdida, 0)} of the splits.`]);
  }
  if (rb.cpcv) {
    const c = rb.cpcv;
    filas.push([num(c.sharpe_mediano), c.sharpe_min > 0 ? "pos" : "neg", "Out-of-sample paths (CPCV)",
      `Instead of a single walk-forward, ${c.sharpe.length} complete out-of-sample histories built from ${c.particiones} purged and embargoed splits.
       Sharpe of each: ${c.sharpe.map(x => `<b>${num(x)}</b>`).join(" · ")}.`]);
  }
  filas.push([`${num(b.sharpe.p5)}<span class="rb-a">to</span>${num(b.sharpe.p95)}`, b.sharpe.p5 > 0 ? "pos" : "neg", "Range with different luck (bootstrap)",
    `Resampling ${nf0.format(b.n)} histories in blocks of ~${b.bloque} bars, the Sharpe lands in this range 9 times out of 10;
     annual return between <b>${pctS(b.cagr.p5)}</b> and <b>${pctS(b.cagr.p95)}</b>.
     One history in 20 has a drawdown worse than <b class="neg">${pct(b.caida_maxima.p5)}</b>, and ${pct(b.prob_perdida, 0)} end up losing money.`]);
  if (rb.mapa) {
    const k = rb.mapa.ratio_meseta;
    filas.push([pct(k, 0), k >= 0.8 ? "pos" : k >= 0.5 ? "" : "neg", "Parameter plateau",
      `The neighbours of the best combination (${esc(nombreCombo(rb.mapa.mejor))}) keep <b>${pct(k, 0)}</b> of its Sharpe.
       ${k >= 0.8 ? "It is a plateau: nudging the parameters breaks nothing." : "It is a peak: step slightly aside and the result falls apart."}`]);
  }
  return `<section class="panel rb"><h2>Is it real or is it luck?</h2>
    <div class="rb-filas">${filas.map(([n, c, t, txt]) => `<div class="rb-fila"><div class="rb-n ${c}">${n}</div><div><h3>${t}</h3><p>${txt}</p></div></div>`).join("")}</div>
    <div class="rejilla r2 rb-graf">
      ${rb.mapa ? `<section class="panel"><h2>Parameter map · Sharpe</h2><p class="tenue bt-nota">Vectorized sweep of ${rb.mapa.combos.length} combinations with your weighting and your costs. Box: yours. Dot: the best.</p>${mapaCalor(rb.mapa)}</section>` : ""}
      <section class="panel"><h2>Capital fan</h2><div class="graf" id="g-boot"></div></section>
    </div></section>`;
}

function mapaCalor(m) {
  const [ka, kb] = m.claves, ea = m.ejes[ka], eb = kb ? m.ejes[kb] : [null];
  const lo = Math.min(...m.sharpe), hi = Math.max(...m.sharpe);
  const val = (a, b) => { const i = m.combos.findIndex(c => c[ka] === a && (kb ? c[kb] === b : true)); return i < 0 ? null : i; };
  const igual = (c, d) => d && Object.keys(d).every(k => c[k] === d[k]);
  const celda = i => {
    if (i == null) return `<td></td>`;
    const v = m.sharpe[i], t = hi > lo ? (v - lo) / (hi - lo) : 1;
    const fondo = v < 0 ? `rgba(${cssv("--neg-rgb")},${(0.15 + 0.5 * Math.min(-v, 1)).toFixed(2)})` : `rgba(216,138,26,${(0.08 + 0.8 * t).toFixed(2)})`;
    const c = m.combos[i];
    return `<td class="n mc-p${igual(c, m.tuyo) ? " tuyo" : ""}${igual(c, m.mejor) ? " mejor" : ""}" style="background:${fondo};color:${t > 0.6 && v >= 0 ? "#000" : "var(--tinta)"}"
      title="${esc(nombreCombo(c))}: Sharpe ${num(v)} · ${pctS(m.cagr[i])} a year · drawdown ${pct(m.caida_maxima[i])}">${num(v)}</td>`;
  };
  return `<p class="mapa-ejes">${kb ? `<span>Rows: ${PARAM[ka] || ka}</span><span>Columns: ${PARAM[kb] || kb}</span>` : `<span>Columns: ${PARAM[ka] || ka}</span>`}</p><div class="tabla-ancha"><table class="mapa"><thead><tr><th></th>${kb ? eb.map(b => `<th class="n">${b}</th>`).join("") : ea.map(a => `<th class="n">${a}</th>`).join("")}</tr></thead><tbody>
    ${kb ? ea.map(a => `<tr><td>${a}</td>${eb.map(b => celda(val(a, b))).join("")}</tr>`).join("") : `<tr><td>Sharpe</td>${ea.map(a => celda(val(a))).join("")}</tr>`}
  </tbody></table></div>`;
}

function pintarRobustez(r) {
  const rb = r.robustez;
  if (!rb || !$("#g-boot")) return;
  const a = rb.bootstrap.abanico, idx = rb.bootstrap.indices, k0 = r.config.capital;
  const f = idx.map(i => r.fechas[Math.min(i + 1, r.fechas.length - 1)]);
  const lg = arr => arr.map(v => Math.log10(v * k0));
  const gris = cssv("--serie-ref");
  G.linea($("#g-boot"), { etiquetas: f.map(fechaEje), titulos: f.map(fecha), alto: 260, cabecera: "1,000 resampled histories · log",
    fmt: v => G.compacto(Math.pow(10, v)), fmtTip: v => eur(Math.pow(10, v), 0),
    series: [{ nombre: "Median", valores: lg(a.p50), color: cssv("--serie-a") },
      { nombre: "Top quartile", valores: lg(a.p75), color: gris, ancho: 1 }, { nombre: "Bottom quartile", valores: lg(a.p25), color: gris, ancho: 1 },
      { nombre: "Best 5%", valores: lg(a.p95), color: gris, ancho: 1, discontinua: true }, { nombre: "Worst 5%", valores: lg(a.p5), color: cssv("--neg"), ancho: 1, discontinua: true }] });
}

// ------------------------------------------------------------------ factores
const FCFG0 = { tickers: "SPY QQQ IWM EFA EEM TLT LQD HYG GLD DBC VNQ BTC-USD", factor: "momento_12_1", desde: "2005-01-01" };
const FT = { cfg: JSON.parse(localStorage.getItem("cuanta-factor") || "null") || { ...FCFG0 }, res: null };

VISTAS.factores = async () => {
  if (!CAT) CAT = await api("/api/catalogo");
  const c = FT.cfg;
  V.innerHTML = cab("Factors", "Does a signal rank assets by what they will return? Rank correlation with future returns, quantiles and long-short.") + `
    <form id="f-fa" class="f-frase" autocomplete="off">
      <p class="f-linea">Rank <input id="fa-tk" class="f-in f-tk" value="${esc(c.tickers)}" spellcheck="false" size="${Math.max(14, c.tickers.length + 1)}">
        by <select id="fa-f" class="f-sel">${Object.entries(CAT.factores).map(([k, v]) => `<option value="${k}" ${k === c.factor ? "selected" : ""}>${esc(v.nombre)}</option>`).join("")}</select>
        from <input id="fa-desde" class="f-in" type="date" value="${esc(c.desde)}">.</p>
      <p class="f-desc">${esc(CAT.factores[c.factor].descripcion)} With few assets the figures are only indicative: a factor is measured by comparing many.</p>
      <div class="f-acc"><button class="btn" id="b-fa">Analyze</button></div>
    </form><div id="fa-res"></div>`;
  $("#fa-f").onchange = () => { FT.cfg = leerFactor(); VISTAS.factores(); };
  $("#f-fa").onsubmit = async e => {
    e.preventDefault();
    FT.cfg = leerFactor(); localStorage.setItem("cuanta-factor", JSON.stringify(FT.cfg));
    $("#b-fa").textContent = "Running…"; $("#b-fa").disabled = true;
    try { FT.res = await api("/api/factores", FT.cfg); pintarFactor(FT.res); }
    catch (err) { avisar(err.message, true); }
    finally { $("#b-fa").textContent = "Analyze"; $("#b-fa").disabled = false; }
  };
  if (FT.res && FT.res.factor.clave === c.factor) pintarFactor(FT.res); else $("#f-fa").requestSubmit();
};
const leerFactor = () => ({ tickers: $("#fa-tk").value, factor: $("#fa-f").value, desde: $("#fa-desde").value });

function pintarFactor(a) {
  const H = a.horizontes, h21 = H["21"] || H[21], h1 = H["1"] || H[1];
  const t = h21.t_estadistico, sig = t == null ? "" : Math.abs(t) >= 3 ? "pos" : Math.abs(t) >= 2 ? "" : "neg";
  const q = h21.por_cuantil;
  $("#fa-res").innerHTML = `
    <section class="r-cuanto"><div class="r-cifra ${cls(h21.ic_medio)}">${num(h21.ic_medio, 3)}</div>
      <p class="bt-eti">Mean IC at 21 sessions · ${esc(a.factor.nombre)}</p>
      <p class="r-frase">Every day I ranked the assets already trading (${num(a.activos_medios, 0)} on average) by the factor and compared that order with what they returned over the next month.
        The mean correlation is <b>${num(h21.ic_medio, 3)}</b> with a t of <b class="${sig}">${num(t, 1)}</b> (corrected for overlap):
        ${t == null ? "" : Math.abs(t) >= 3 ? "hard to put down to chance." : Math.abs(t) >= 2 ? "a weak signal." : "indistinguishable from noise."}
        ${h21.ic_medio < 0 ? "The sign is negative: the factor works backwards in this basket." : ""}
        The top group changes ${pct(a.rotacion_alto, 0)} from one day to the next.</p></section>
    <section class="panel"><h2>By horizon</h2><table class="bt-t"><thead><tr><th></th>${Object.keys(H).map(k => `<th class="n">${k} ${+k === 1 ? "session" : "sessions"}</th>`).join("")}</tr></thead><tbody>
      ${[["Mean IC", x => num(x.ic_medio, 3)], ["t-statistic", x => num(x.t_estadistico, 1)], ["IC / std dev (IR)", x => num(x.ic_ir, 2)],
         ["Days with positive IC", x => pct(x.ic_positivo, 0)], ["Days measured", x => nf0.format(x.dias)]]
        .map(([n, fn]) => `<tr><td>${n}</td>${Object.values(H).map(x => `<td class="n">${fn(x)}</td>`).join("")}</tr>`).join("")}</tbody></table></section>
    <div class="rejilla r2">
      <section class="panel"><h2>Return by quantile · 21 sessions</h2><p class="tenue bt-nota">Mean per session, in basis points. A useful factor rises from the first to the last.</p><div class="graf" id="g-q"></div></section>
      <section class="panel"><h2>Rolling IC · 63 days</h2><div class="graf" id="g-ic"></div></section>
    </div>
    <section class="panel"><div class="graf" id="g-ls"></div><p class="nota">Long the top quantile and short the bottom one, rebuilt daily and without costs: it measures the factor, not a strategy you could trade as is.</p></section>`;
  G.barras($("#g-q"), { etiquetas: q.map((_, i) => i === 0 ? "Q1 low" : i === q.length - 1 ? `Q${q.length} high` : `Q${i + 1}`), alto: 220,
    series: [{ nombre: "bp per session", valores: q.map(x => x == null ? 0 : x * 1e4), color: cssv("--serie-a") }], fmt: v => num(v, 1) });
  if (h21.ic_movil) G.linea($("#g-ic"), { etiquetas: h21.ic_movil.fechas.map(fechaEje), titulos: h21.ic_movil.fechas.map(fecha), alto: 220, cabecera: "IC 21 sessions",
    fmt: v => num(v, 2), series: [{ nombre: "IC", valores: h21.ic_movil.valores, color: cssv("--serie-b") }], desde0: true, relleno: .12 });
  const ls = a.largo_corto;
  G.linea($("#g-ls"), { etiquetas: ls.fechas.map(fechaEje), titulos: ls.fechas.map(fecha), alto: 260, cabecera: "Factor long-short · 1 = start",
    fmt: v => num(v, 2), series: [{ nombre: esc(a.factor.nombre), valores: ls.valores, color: cssv("--serie-a") }] });
}

// ------------------------------------------------------------------ paper
function spark(v) {
  if (!v || v.length < 2) return "";
  const lo = Math.min(...v), hi = Math.max(...v), w = 90, h = 22;
  const d = v.map((x, i) => `${i ? "L" : "M"}${(i / (v.length - 1) * w).toFixed(1)} ${(h - (hi === lo ? h / 2 : (x - lo) / (hi - lo) * h)).toFixed(1)}`).join("");
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}"><path d="${d}" fill="none" stroke="currentColor" stroke-width="1.2"/></svg>`;
}

VISTAS.paper = async (id) => {
  if (id) return detallePaper(decodeURIComponent(id));
  const l = await api("/api/paper");
  const total = l.cuentas.reduce((a, c) => a + c.capital, 0), ini = l.cuentas.reduce((a, c) => a + c.capital_inicial, 0);
  V.innerHTML = cab("Paper", "Strategies running with simulated money, bar by bar. No order ever reaches a broker.",
    `<button class="btn sec" id="b-avanzar">Fetch new bars</button>`) + (l.cuentas.length ? `
    <section class="r-cuanto"><div class="r-cifra ${cls(total - ini)}">${eurS(total - ini, 0)}</div>
      <p class="r-frase">${l.cuentas.length} ${l.cuentas.length === 1 ? "account" : "accounts"} with ${eur(ini, 0)} simulated in total. Now worth <b>${eur(total, 0)}</b>.</p></section>
    <section class="panel"><table class="p-t"><thead><tr><th>Account</th><th>Since</th><th class="n">Capital</th><th class="n">Result</th><th></th><th class="n">Trades</th><th>Last bar</th></tr></thead><tbody>
    ${l.cuentas.map(c => `<tr><td><a href="#paper/${encodeURIComponent(c.id)}">${esc(c.nombre)}</a><span class="sub">${esc(NOMBRES[c.estrategia] || c.estrategia)} · ${esc(c.tickers.join(" "))} · ${FREC[c.frecuencia]}</span></td>
      <td>${fecha(c.desde)}${c.repeticion ? `<span class="sub">replay</span>` : ""}</td><td class="n">${eur(c.capital, 0)}</td><td class="n ${cls(c.rentabilidad)}">${pctS(c.rentabilidad, 2)}</td>
      <td class="p-spark ${cls(c.rentabilidad)}">${spark(c.spark)}</td><td class="n">${c.operaciones}</td><td class="tenue">${fecha(c.ultima_fecha)}</td></tr>`).join("")}
    </tbody></table></section>` : vacio("No accounts yet", "Test a strategy in Backtest and, below the result, move it to paper.", `<a class="btn" href="#backtest">Go to Backtest</a>`));
  const b = $("#b-avanzar");
  if (b) b.onclick = async () => {
    b.disabled = true; b.textContent = "Downloading…";
    try { const r = await api("/api/paper/avanzar", {}); const n = Object.values(r.velas_nuevas).reduce((a, x) => a + x, 0); avisar(n ? `${n} new bars processed` : "No new bars yet"); VISTAS.paper(); }
    catch (err) { avisar(err.message, true); b.disabled = false; b.textContent = "Fetch new bars"; }
  };
};

async function detallePaper(id) {
  const c = await api("/api/paper/" + encodeURIComponent(id));
  const ganado = c.capital - c.capital_inicial;
  V.innerHTML = cab(esc(c.nombre), `${esc(NOMBRES[c.estrategia] || c.estrategia)} · ${FREC[c.frecuencia].toLowerCase()} on ${esc(c.tickers.join(", "))} · ${COSTES[c.perfil_costes] || c.perfil_costes} costs`,
    `<a class="btn sec" href="#paper">All</a>`) + `
    <section class="r-cuanto"><div class="r-cifra ${cls(ganado)}">${eurS(ganado, 0)}</div>
      <p class="r-frase"><b class="${cls(c.rentabilidad)}">${pctS(c.rentabilidad, 2)}</b> since ${fecha(c.desde)}. ${c.repeticion ? `This is a <b>replay</b>: it started on a past date with data already known, so it proves nothing. ` : ""}Worth <b>${eur(c.capital, 0)}</b>; ${c.operaciones} trades and ${eur(c.costes, 0)} in costs. Last bar: ${fecha(c.ultima_fecha)}.</p>
      ${c.curva.length > 2 ? `<div class="graf" id="g-paper"></div>` : `<p class="tenue">The curve appears once new bars arrive.</p>`}
    </section>
    <div class="rejilla r2">
      <section class="panel"><h2>Positions</h2><table><thead><tr><th>Asset</th><th class="n">Units</th><th class="n">Value</th><th class="n">Weight</th></tr></thead><tbody>
        ${c.posiciones.map(p => `<tr><td><a href="#terminal/${encodeURIComponent(p.ticker)}">${esc(p.ticker)}</a><span class="sub">${esc(p.nombre)}</span></td><td class="n">${num(p.unidades, 4)}</td><td class="n">${eur(p.valor, 0)}</td><td class="n">${pct(p.peso)}</td></tr>`).join("")}
        <tr><td class="tenue">Cash</td><td></td><td class="n">${eur(c.efectivo, 0)}</td><td class="n">${pct(c.efectivo / c.capital)}</td></tr></tbody></table></section>
      <section class="panel"><h2>Recent trades</h2>${c.operaciones_recientes.length ? `<table><thead><tr><th>Date</th><th>Asset</th><th class="n">Quantity</th><th class="n">Price</th></tr></thead><tbody>
        ${c.operaciones_recientes.slice(0, 15).map(o => `<tr><td>${fecha(o.fecha)}</td><td>${esc(o.ticker)}</td><td class="n ${cls(o.cantidad)}">${eurS(o.cantidad, 4)}</td><td class="n">${eur(o.precio)}</td></tr>`).join("")}</tbody></table>` : `<p class="tenue">None yet.</p>`}</section>
    </div>
    <p><button class="enlace" id="b-borrar">Delete this account</button></p>`;
  if (c.curva.length > 2) {
    const f = c.curva.map(x => x[0]), v = c.curva.map(x => x[1]);
    G.linea($("#g-paper"), { etiquetas: f.map(fechaEje), titulos: f.map(fecha), alto: 260, fmtTip: x => eur(x, 0), cabecera: "Simulated capital", relleno: .08, series: [{ nombre: esc(c.nombre), valores: v, color: cssv("--serie-a") }] });
  }
  $("#b-borrar").onclick = async () => {
    if (!confirm(`Delete “${c.nombre}”? Its history will be lost.`)) return;
    try { await api("/api/paper/borrar", { id }); location.hash = "#paper"; } catch (err) { avisar(err.message, true); }
  };
}

// ------------------------------------------------------------------ navigation
function pintar() {
  const [id, arg] = (location.hash || "#backtest").slice(1).split("/");
  const vista = VISTAS[id] ? id : "backtest";
  document.querySelectorAll("#nav a").forEach(a => a.classList.toggle("activo", a.getAttribute("href") === "#" + vista));
  V.className = vista === "terminal" ? "ancho" : "";
  G.ocultarTip();
  Promise.resolve().then(() => VISTAS[vista](arg)).catch(e => { console.error(e); V.innerHTML = vacio("Could not display this", esc(e.message)); });
}
addEventListener("hashchange", () => { pintar(); scrollTo(0, 0); });
let rz;
addEventListener("resize", () => { clearTimeout(rz); rz = setTimeout(() => location.hash.startsWith("#terminal") ? TERM.redimensionar() : (location.hash.startsWith("#backtest") && BT.res ? pintarResultado(BT.res) : null), 150); });
$("#pie-datos").textContent = "Cuanta 0.8 · Prices: Yahoo Finance (development only)";
document.documentElement.dataset.tema = "palantir";
MARINO = cssv("--graf-1");
addEventListener("DOMContentLoaded", pintar);
