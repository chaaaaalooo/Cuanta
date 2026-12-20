/* Cuanta · Terminal: multi-pane candlestick chart on canvas, indicators and quantitative statistics.
   Everything is computed in the browser from OHLCV bars served by the local server. */
"use strict";
const TERM = (() => {
  const st = {
    ticker: null, intervalo: "1d", rango: "1A", tipo: "velas",
    ov: new Set(["sma50", "sma200"]),
    panes: ["vol", "rsi", "macd", "dd"],
    d: null, ind: null, i0: 0, i1: 0, hover: -1, lista: null, cargando: false, rf: 0.02,
  };
  const RANGOS = ["1D", "5D", "1M", "3M", "6M", "YTD", "1A", "3A", "5A", "MAX"];
  const OVERLAYS = [["sma20", "SMA 20"], ["sma50", "SMA 50"], ["sma200", "SMA 200"], ["bb", "Bollinger"]];
  const PANES = [["vol", "Volume"], ["rsi", "RSI 14"], ["macd", "MACD"], ["dd", "Drawdown"], ["volat", "Volatility"], ["beta", "Beta / corr."], ["atr", "ATR 14"]];
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const N = (x, d) => x == null || !isFinite(x) ? "—" : x.toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: "always" });
  const decs = x => Math.abs(x) >= 1000 ? 2 : Math.abs(x) >= 1 ? 2 : 4;
  const P = x => N(x, decs(x || 0));
  const PCT = (x, d = 2) => x == null || !isFinite(x) ? "—" : (x > 0 ? "+" : x < 0 ? "−" : "") + N(Math.abs(x) * 100, d) + "%";
  const PCTu = (x, d = 1) => x == null || !isFinite(x) ? "—" : N(x * 100, d) + "%";
  const VOL = v => v >= 1e9 ? N(v / 1e9, 2) + " B" : v >= 1e6 ? N(v / 1e6, 2) + " M" : v >= 1e3 ? N(v / 1e3, 1) + " k" : N(v, 0);
  const cls = x => x > 0 ? "pos" : x < 0 ? "neg" : "";
  const e = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // ---------------------------------------------------------------- indicadores
  function sma(a, n) { const o = new Array(a.length).fill(null); let s = 0; for (let i = 0; i < a.length; i++) { s += a[i]; if (i >= n) s -= a[i - n]; if (i >= n - 1) o[i] = s / n; } return o; }
  function ema(a, n) { const o = new Array(a.length).fill(null), k = 2 / (n + 1); let p = null; for (let i = 0; i < a.length; i++) { if (a[i] == null) continue; p = p == null ? a[i] : a[i] * k + p * (1 - k); if (i >= n - 1) o[i] = p; } return o; }
  function stdRoll(a, n) { const o = new Array(a.length).fill(null); for (let i = n - 1; i < a.length; i++) { let s = 0, s2 = 0, k = 0; for (let j = i - n + 1; j <= i; j++) { if (a[j] == null) continue; s += a[j]; s2 += a[j] * a[j]; k++; } if (k > 2) o[i] = Math.sqrt(Math.max(0, (s2 - s * s / k) / (k - 1))); } return o; }
  function rsi(c, n = 14) { const o = new Array(c.length).fill(null); let g = 0, l = 0; for (let i = 1; i < c.length; i++) { const d = c[i] - c[i - 1], up = Math.max(d, 0), dn = Math.max(-d, 0); if (i <= n) { g += up / n; l += dn / n; if (i === n) o[i] = l === 0 ? 100 : 100 - 100 / (1 + g / l); } else { g = (g * (n - 1) + up) / n; l = (l * (n - 1) + dn) / n; o[i] = l === 0 ? 100 : 100 - 100 / (1 + g / l); } } return o; }
  function atr(h, l, c, n = 14) { const tr = c.map((x, i) => i ? Math.max(h[i] - l[i], Math.abs(h[i] - c[i - 1]), Math.abs(l[i] - c[i - 1])) : h[i] - l[i]); const o = new Array(c.length).fill(null); let p = null; for (let i = 0; i < c.length; i++) { if (i < n - 1) continue; p = p == null ? tr.slice(0, n).reduce((a, b) => a + b, 0) / n : (p * (n - 1) + tr[i]) / n; o[i] = p; } return o; }
  function rollCov(a, b, n) { const beta = new Array(a.length).fill(null), corr = new Array(a.length).fill(null); for (let i = n; i < a.length; i++) { let sa = 0, sb = 0, saa = 0, sbb = 0, sab = 0, k = 0; for (let j = i - n + 1; j <= i; j++) { if (a[j] == null || b[j] == null) continue; sa += a[j]; sb += b[j]; saa += a[j] * a[j]; sbb += b[j] * b[j]; sab += a[j] * b[j]; k++; } if (k < n * 0.7) continue; const cov = (sab - sa * sb / k), va = saa - sa * sa / k, vb = sbb - sb * sb / k; if (vb > 0) beta[i] = cov / vb; if (va > 0 && vb > 0) corr[i] = cov / Math.sqrt(va * vb); } return { beta, corr }; }

  function calcular() {
    const d = st.d.serie, c = d.c, n = c.length;
    const ret = c.map((x, i) => i ? x / c[i - 1] - 1 : null);
    const diario = st.intervalo === "1d";
    const anual = diario ? 252 : st.intervalo === "5m" ? 252 * 78 : 252 * 7;
    const m12 = ema(c, 12), m26 = ema(c, 26);
    const macd = c.map((_, i) => m12[i] != null && m26[i] != null ? m12[i] - m26[i] : null);
    const sig = ema(macd.map(x => x == null ? null : x), 9);
    const sd20 = stdRoll(c, 20), s20 = sma(c, 20);
    let pico = -Infinity; const dd = c.map(x => { pico = Math.max(pico, x); return x / pico - 1; });
    const v21 = stdRoll(ret, 21).map(x => x == null ? null : x * Math.sqrt(anual));
    const v63 = stdRoll(ret, 63).map(x => x == null ? null : x * Math.sqrt(anual));
    let bc = null, bret = null, bb = { beta: [], corr: [] };
    if (st.d.bench && diario) {
      const mapa = new Map(st.d.bench.t.map((t, i) => [t, st.d.bench.c[i]]));
      let ult = null; bc = d.t.map(t => { if (mapa.has(t)) ult = mapa.get(t); return ult; });
      bret = bc.map((x, i) => i && x != null && bc[i - 1] != null && d.t[i] && mapa.has(d.t[i]) ? x / bc[i - 1] - 1 : null);
      bb = rollCov(ret, bret, 126);
    }
    st.ind = {
      ret, anual, bc, bret, sma20: s20, sma50: sma(c, 50), sma200: sma(c, 200),
      bbU: s20.map((m, i) => m == null || sd20[i] == null ? null : m + 2 * sd20[i]), bbL: s20.map((m, i) => m == null || sd20[i] == null ? null : m - 2 * sd20[i]),
      rsi: rsi(c), macd, sig, hist: macd.map((x, i) => x == null || sig[i] == null ? null : x - sig[i]),
      dd, v21, v63, beta: bb.beta, corr: bb.corr, atr: atr(d.h, d.l, c), vma: sma(d.v, 20),
    };
  }

  // ---------------------------------------------------------------- rango visible
  function aplicarRango() {
    const t = st.d.serie.t, n = t.length;
    st.i1 = n - 1;
    if (st.intervalo !== "1d") {
      if (st.rango === "1D") { const dia = t[n - 1].slice(0, 10); st.i0 = t.findIndex(x => x.startsWith(dia)); }
      else st.i0 = 0;
      return;
    }
    const fin = new Date(t[n - 1] + "T12:00");
    const r = st.rango, f = new Date(fin);
    if (r === "MAX") { st.i0 = 0; return; }
    if (r === "YTD") f.setMonth(0, 1);
    else if (r.endsWith("M")) f.setMonth(f.getMonth() - parseInt(r));
    else if (r.endsWith("A")) f.setFullYear(f.getFullYear() - parseInt(r));
    const iso = f.toISOString().slice(0, 10);
    st.i0 = Math.max(0, t.findIndex(x => x >= iso));
  }

  // ---------------------------------------------------------------- dibujo
  let cv, ctx, W = 0, H = 0, dpr = 1, layout = [];
  const EJE = 70, PIE = 22, ALTO_PRECIO = 380, ALTO_PANE = 92, SEP = 6;

  function medir() {
    const caja = cv.parentElement;
    dpr = window.devicePixelRatio || 1;
    W = caja.clientWidth;
    H = ALTO_PRECIO + st.panes.length * (ALTO_PANE + SEP) + PIE;
    cv.width = W * dpr; cv.height = H * dpr;
    cv.style.width = W + "px"; cv.style.height = H + "px";
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    layout = [{ id: "precio", y0: 0, y1: ALTO_PRECIO }];
    let y = ALTO_PRECIO + SEP;
    st.panes.forEach(p => { layout.push({ id: p, y0: y, y1: y + ALTO_PANE }); y += ALTO_PANE + SEP; });
  }
  const xDe = (i) => { const n = st.i1 - st.i0 + 1, w = (W - EJE) / n; return (i - st.i0 + 0.5) * w; };
  const anchoBarra = () => (W - EJE) / (st.i1 - st.i0 + 1);

  function escala(min, max, y0, y1, pad = 0.06) {
    if (!isFinite(min) || !isFinite(max)) { min = 0; max = 1; }
    if (min === max) { min -= Math.abs(min) * 0.01 || 1; max += Math.abs(max) * 0.01 || 1; }
    const r = max - min; min -= r * pad; max += r * pad;
    const f = v => y1 - (v - min) / (max - min) * (y1 - y0);
    f.inv = y => min + (y1 - y) / (y1 - y0) * (max - min);
    f.min = min; f.max = max;
    return f;
  }
  function marcas(min, max, n = 5) {
    const paso0 = (max - min) / n, mag = Math.pow(10, Math.floor(Math.log10(paso0)));
    const paso = [1, 2, 2.5, 5, 10].map(m => m * mag).find(p => p >= paso0) || paso0;
    const out = []; for (let v = Math.ceil(min / paso) * paso; v <= max; v += paso) out.push(v); return out;
  }
  function linea(arr, y, color, ancho = 1, discont) {
    ctx.beginPath(); ctx.strokeStyle = color; ctx.lineWidth = ancho; ctx.setLineDash(discont || []);
    let dentro = false;
    for (let i = st.i0; i <= st.i1; i++) { const v = arr[i]; if (v == null) { dentro = false; continue; } const X = xDe(i), Y = y(v); if (!dentro) { ctx.moveTo(X, Y); dentro = true; } else ctx.lineTo(X, Y); }
    ctx.stroke(); ctx.setLineDash([]);
  }
  function rejilla(p, y, fmt, ticks) {
    ctx.font = "10.5px " + css("--sans"); ctx.textBaseline = "middle"; ctx.textAlign = "left";
    (ticks || marcas(y.min, y.max, p.id === "precio" ? 7 : 3)).forEach(v => {
      const Y = Math.round(y(v)) + 0.5; if (Y < p.y0 + 4 || Y > p.y1 - 4) return;
      ctx.strokeStyle = css("--b-rej"); ctx.lineWidth = 1; ctx.setLineDash([1, 3]); ctx.beginPath(); ctx.moveTo(0, Y); ctx.lineTo(W - EJE, Y); ctx.stroke(); ctx.setLineDash([]);
      ctx.fillStyle = css("--b-eje"); ctx.fillText(fmt(v), W - EJE + 8, Y);
    });
    ctx.strokeStyle = css("--linea"); ctx.strokeRect(0.5, p.y0 + 0.5, W - EJE - 1, p.y1 - p.y0 - 1);
  }
  function etiqueta(p, texto) {
    ctx.font = "700 10px " + css("--sans"); ctx.fillStyle = css("--b-ambar"); ctx.textAlign = "left"; ctx.textBaseline = "top";
    ctx.fillText(texto, 8, p.y0 + 6);
  }
  function marcaEje(Y, texto, fondo, tinta) {
    ctx.font = "600 10.5px " + css("--sans"); const w = EJE - 4;
    ctx.fillStyle = fondo; ctx.fillRect(W - EJE + 2, Y - 9, w, 18);
    ctx.fillStyle = tinta; ctx.textAlign = "left"; ctx.textBaseline = "middle"; ctx.fillText(texto, W - EJE + 7, Y);
  }

  function dibujar() {
    if (!st.d) return;
    const s = st.d.serie, I = st.ind, POS = css("--pos"), NEG = css("--neg"), T1 = css("--tinta"), T2 = css("--tinta-2"), T3 = css("--tinta-3");
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = css("--papel"); ctx.fillRect(0, 0, W, H);
    const bw = anchoBarra();
    const hv = st.hover >= st.i0 && st.hover <= st.i1 ? st.hover : -1;
    layout.forEach(p => {
      ctx.save(); ctx.beginPath(); ctx.rect(0, p.y0, W, p.y1 - p.y0); ctx.clip();
      if (p.id === "precio") {
        let lo = Infinity, hi = -Infinity;
        for (let i = st.i0; i <= st.i1; i++) { lo = Math.min(lo, s.l[i]); hi = Math.max(hi, s.h[i]); if (st.ov.has("bb") && I.bbU[i] != null) { lo = Math.min(lo, I.bbL[i]); hi = Math.max(hi, I.bbU[i]); } }
        const pos = st.d.posicion, conCoste = st.ov.has("coste") && pos && pos.coste_medio > 0;
        if (conCoste) { lo = Math.min(lo, pos.coste_medio); hi = Math.max(hi, pos.coste_medio); }
        const y = escala(lo, hi, p.y0 + 22, p.y1 - 8, 0.04); p.y = y;
        rejilla(p, y, P);
        if (st.ov.has("bb")) {
          ctx.beginPath(); let ok = false;
          for (let i = st.i0; i <= st.i1; i++) if (I.bbU[i] != null) { ok ? ctx.lineTo(xDe(i), y(I.bbU[i])) : ctx.moveTo(xDe(i), y(I.bbU[i])); ok = true; }
          for (let i = st.i1; i >= st.i0; i--) if (I.bbL[i] != null) ctx.lineTo(xDe(i), y(I.bbL[i]));
          ctx.fillStyle = "rgba(" + css("--graf-banda-rgb") + ",.05)"; ctx.fill();
          linea(I.bbU, y, T3, 1); linea(I.bbL, y, T3, 1);
        }
        const velas = st.tipo === "velas" && bw >= 2.2;
        if (velas) {
          if (conCoste) {
            const Yc = y(pos.coste_medio);
            [["--pos-rgb", 0, Yc], ["--neg-rgb", Yc, p.y1]].forEach(([v, a0, b0]) => {
              ctx.save(); ctx.beginPath(); ctx.rect(0, a0, W - EJE, b0 - a0); ctx.clip();
              ctx.beginPath(); ctx.moveTo(xDe(st.i0), Yc);
              for (let i = st.i0; i <= st.i1; i++) ctx.lineTo(xDe(i), y(s.c[i]));
              ctx.lineTo(xDe(st.i1), Yc); ctx.closePath(); ctx.fillStyle = "rgba(" + css(v) + ",.07)"; ctx.fill(); ctx.restore();
            });
          }
          const cw = Math.max(1, Math.min(bw * 0.68, 14));
          for (let i = st.i0; i <= st.i1; i++) {
            const X = xDe(i), sube = s.c[i] >= s.o[i], col = sube ? POS : NEG;
            ctx.strokeStyle = col; ctx.lineWidth = 1;
            ctx.beginPath(); ctx.moveTo(Math.round(X) + 0.5, y(s.h[i])); ctx.lineTo(Math.round(X) + 0.5, y(s.l[i])); ctx.stroke();
            const ya = y(Math.max(s.o[i], s.c[i])), yb = y(Math.min(s.o[i], s.c[i])), hgt = Math.max(1, yb - ya);
            ctx.fillStyle = col; ctx.fillRect(X - cw / 2, ya, cw, hgt);
          }
        } else {
          if (conCoste) {
            const Yc = y(pos.coste_medio);
            [["--pos-rgb", 0, Yc], ["--neg-rgb", Yc, p.y1]].forEach(([v, a, b]) => {
              ctx.save(); ctx.beginPath(); ctx.rect(0, a, W - EJE, b - a); ctx.clip();
              ctx.beginPath(); ctx.moveTo(xDe(st.i0), Yc);
              for (let i = st.i0; i <= st.i1; i++) ctx.lineTo(xDe(i), y(s.c[i]));
              ctx.lineTo(xDe(st.i1), Yc); ctx.closePath(); ctx.fillStyle = "rgba(" + css(v) + ",.13)"; ctx.fill(); ctx.restore();
            });
          } else {
            ctx.beginPath(); ctx.moveTo(xDe(st.i0), p.y1);
            for (let i = st.i0; i <= st.i1; i++) ctx.lineTo(xDe(i), y(s.c[i]));
            ctx.lineTo(xDe(st.i1), p.y1); ctx.closePath(); ctx.fillStyle = "rgba(" + css("--graf-banda-rgb") + ",.06)"; ctx.fill();
          }
          linea(s.c, y, css("--serie-a"), 1.5);
        }
        if (st.ov.has("sma20")) linea(I.sma20, y, "#9a9a9a", 1);
        if (st.ov.has("sma50")) linea(I.sma50, y, css("--serie-b"), 1.2);
        if (st.ov.has("sma200")) linea(I.sma200, y, T2, 1.2, [5, 3]);
        st._costeY = null;
        if (conCoste) {
          const Y = Math.round(y(pos.coste_medio)) + 0.5, d = s.c[st.i1] / pos.coste_medio - 1;
          ctx.strokeStyle = T1; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(0, Y); ctx.lineTo(W - EJE, Y); ctx.stroke();
          ctx.font = "600 10px " + css("--sans"); ctx.fillStyle = T1; ctx.textAlign = "left"; ctx.textBaseline = "bottom";
          ctx.fillText("YOUR COST " + P(pos.coste_medio) + "  ·  " + PCT(d) + " FROM HERE", 8, Y - 4);
          st._costeY = Y;
        }
        if (st.ov.has("ops") && st.intervalo === "1d") {
          const idx = new Map(s.t.map((t, i) => [t, i]));
          st.d.operaciones.forEach(o => {
            let i = idx.get(o.fecha); if (i == null) i = s.t.findIndex(t => t >= o.fecha); if (i < st.i0 || i > st.i1 || i < 0) return;
            const X = xDe(i), compra = o.tipo === "comprar";
            const Y = compra ? y(s.l[i]) + 12 : y(s.h[i]) - 12;
            ctx.fillStyle = compra ? POS : NEG; ctx.beginPath();
            if (compra) { ctx.moveTo(X, Y - 6); ctx.lineTo(X - 5, Y + 3); ctx.lineTo(X + 5, Y + 3); }
            else { ctx.moveTo(X, Y + 6); ctx.lineTo(X - 5, Y - 3); ctx.lineTo(X + 5, Y - 3); }
            ctx.fill();
          });
        }
        // último precio
        const ult = s.c[st.i1], prev = st.i1 > 0 ? s.c[st.i1 - 1] : ult;
        const Yu = y(ult); ctx.strokeStyle = T3; ctx.setLineDash([2, 3]); ctx.beginPath(); ctx.moveTo(0, Math.round(Yu) + 0.5); ctx.lineTo(W - EJE, Math.round(Yu) + 0.5); ctx.stroke(); ctx.setLineDash([]);
        ctx.restore(); ctx.save();
        if (st._costeY != null) { marcaEje(st._costeY, P(st.d.posicion.coste_medio), "#000", T1); ctx.strokeStyle = T1; ctx.lineWidth = 1; ctx.strokeRect(W - EJE + 2.5, st._costeY - 8.5, EJE - 5, 17); }
        marcaEje(Yu, P(ult), ult >= prev ? POS : NEG, "#000");
        ctx.restore(); ctx.save(); ctx.beginPath(); ctx.rect(0, p.y0, W, p.y1 - p.y0); ctx.clip();
        let ley = `${s.ticker} · ${st.intervalo === "1d" ? "DAILY" : st.intervalo.toUpperCase()}`;
        const ovs = [["sma20", "SMA20", I.sma20], ["sma50", "SMA50", I.sma50], ["sma200", "SMA200", I.sma200]].filter(o => st.ov.has(o[0]));
        const ih = hv >= 0 ? hv : st.i1;
        etiqueta(p, ley + "   " + ovs.map(o => `${o[1]} ${P(o[2][ih])}`).join("   "));
      } else {
        pane(p, hv, POS, NEG, T1, T2, T3);
      }
      ctx.restore();
    });
    // eje de tiempo
    const yT = H - PIE;
    ctx.font = "10.5px " + css("--sans"); ctx.fillStyle = T3; ctx.textAlign = "center"; ctx.textBaseline = "middle";
    const paso = Math.max(1, Math.ceil(90 / bw));
    let ultimaX = -1e9;
    for (let i = st.i0; i <= st.i1; i += paso) { const X = xDe(i); if (X - ultimaX < 80 || X > W - EJE - 30) continue; ctx.fillText(fechaCorta(s.t[i]), X, yT + PIE / 2); ultimaX = X; }
    // retícula
    if (hv >= 0) {
      const X = Math.round(xDe(hv)) + 0.5;
      ctx.strokeStyle = T3; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(X, 0); ctx.lineTo(X, H - PIE); ctx.stroke(); ctx.setLineDash([]);
      const txt = fechaLarga(s.t[hv]); ctx.font = "600 10.5px " + css("--sans"); const w = ctx.measureText(txt).width + 14;
      ctx.fillStyle = T1; ctx.fillRect(Math.min(Math.max(0, X - w / 2), W - EJE - w), yT + 2, w, PIE - 4);
      ctx.fillStyle = "#000"; ctx.textAlign = "center"; ctx.fillText(txt, Math.min(Math.max(w / 2, X), W - EJE - w / 2), yT + PIE / 2);
      if (st.mouseY != null) {
        const p = layout.find(q => st.mouseY >= q.y0 && st.mouseY <= q.y1);
        if (p && p.y) {
          ctx.strokeStyle = T3; ctx.setLineDash([3, 3]); ctx.beginPath(); ctx.moveTo(0, Math.round(st.mouseY) + 0.5); ctx.lineTo(W - EJE, Math.round(st.mouseY) + 0.5); ctx.stroke(); ctx.setLineDash([]);
          const v = p.y.inv(st.mouseY);
          marcaEje(st.mouseY, p.fmt ? p.fmt(v) : P(v), T1, "#000");
        }
      }
    }
    lectura(hv >= 0 ? hv : st.i1);
  }

  function pane(p, hv, POS, NEG, T1, T2, T3) {
    const I = st.ind, s = st.d.serie, ih = hv >= 0 ? hv : st.i1;
    const rango = (arrs, extra = []) => { let lo = Infinity, hi = -Infinity; arrs.forEach(a => { for (let i = st.i0; i <= st.i1; i++) if (a[i] != null) { lo = Math.min(lo, a[i]); hi = Math.max(hi, a[i]); } }); extra.forEach(v => { lo = Math.min(lo, v); hi = Math.max(hi, v); }); return [lo, hi]; };
    const y0 = p.y0 + 18, y1 = p.y1 - 4;
    if (p.id === "vol") {
      const [, hi] = rango([s.v]); const y = escala(0, hi || 1, y0, y1, 0.02); p.y = y; p.fmt = VOL;
      rejilla(p, y, VOL, [hi / 2, hi]);
      const bw = anchoBarra(), cw = Math.max(1, bw * 0.7);
      for (let i = st.i0; i <= st.i1; i++) { ctx.fillStyle = (s.c[i] >= s.o[i] ? POS : NEG) + "88"; const Y = y(s.v[i]); ctx.fillRect(xDe(i) - cw / 2, Y, cw, y1 - Y); }
      linea(I.vma, y, T2, 1);
      etiqueta(p, `VOLUME ${VOL(s.v[ih])}   AVG 20 ${VOL(I.vma[ih] || 0)}`);
    } else if (p.id === "rsi") {
      const y = escala(0, 100, y0, y1, 0); p.y = y; p.fmt = v => N(v, 0);
      rejilla(p, y, v => N(v, 0), [30, 50, 70]);
      ctx.fillStyle = "rgba(" + css("--graf-banda-rgb") + ",.04)"; ctx.fillRect(0, y(70), W - EJE, y(30) - y(70));
      linea(I.rsi, y, T1, 1.2);
      etiqueta(p, `RSI 14  ${N(I.rsi[ih], 1)}${I.rsi[ih] > 70 ? "  OVERBOUGHT" : I.rsi[ih] < 30 ? "  OVERSOLD" : ""}`);
    } else if (p.id === "macd") {
      const [lo, hi] = rango([I.macd, I.sig, I.hist], [0]); const m = Math.max(Math.abs(lo), Math.abs(hi));
      const y = escala(-m, m, y0, y1, 0.05); p.y = y; p.fmt = v => N(v, 2);
      rejilla(p, y, v => N(v, 2), [0]);
      const bw = anchoBarra(), cw = Math.max(1, bw * 0.6);
      for (let i = st.i0; i <= st.i1; i++) { const v = I.hist[i]; if (v == null) continue; ctx.fillStyle = (v >= 0 ? POS : NEG) + "99"; const Y = y(v), Z = y(0); ctx.fillRect(xDe(i) - cw / 2, Math.min(Y, Z), cw, Math.abs(Y - Z) || 1); }
      linea(I.macd, y, T1, 1.2); linea(I.sig, y, T3, 1);
      etiqueta(p, `MACD 12·26·9  ${N(I.macd[ih], 3)}   SIGNAL ${N(I.sig[ih], 3)}   HIST ${N(I.hist[ih], 3)}`);
    } else if (p.id === "dd") {
      const [lo] = rango([I.dd], [0]); const y = escala(lo, 0, y0, y1, 0.04); p.y = y; p.fmt = v => PCTu(v);
      rejilla(p, y, v => N(v * 100, 0) + " %", marcas(lo, 0, 3));
      ctx.beginPath(); ctx.moveTo(xDe(st.i0), y(0));
      for (let i = st.i0; i <= st.i1; i++) ctx.lineTo(xDe(i), y(I.dd[i]));
      ctx.lineTo(xDe(st.i1), y(0)); ctx.closePath(); ctx.fillStyle = NEG + "33"; ctx.fill();
      linea(I.dd, y, NEG, 1);
      etiqueta(p, `DRAWDOWN FROM PEAK  ${PCT(I.dd[ih], 1)}   RANGE LOW ${PCT(lo, 1)}`);
    } else if (p.id === "volat") {
      const [lo, hi] = rango([I.v21, I.v63], [0]); const y = escala(0, hi, y0, y1, 0.04); p.y = y; p.fmt = v => PCTu(v, 0);
      rejilla(p, y, v => N(v * 100, 0) + " %", marcas(0, hi, 3));
      linea(I.v21, y, T1, 1.2); linea(I.v63, y, T3, 1);
      etiqueta(p, `ANNUALIZED VOLATILITY  21 SESSIONS ${PCTu(I.v21[ih])}   63 SESSIONS ${PCTu(I.v63[ih])}`);
    } else if (p.id === "beta") {
      if (!st.ind.bc) { etiqueta(p, "BETA: daily chart only"); return; }
      const [lo, hi] = rango([I.beta, I.corr], [0, 1]); const y = escala(lo, hi, y0, y1, 0.06); p.y = y; p.fmt = v => N(v, 2);
      rejilla(p, y, v => N(v, 1), [0, 1]);
      linea(I.beta, y, T1, 1.2); linea(I.corr, y, T3, 1);
      etiqueta(p, `BETA 126 vs ${st.d.bench.ticker}  ${N(I.beta[ih], 2)}   CORRELATION ${N(I.corr[ih], 2)}`);
    } else if (p.id === "atr") {
      const [lo, hi] = rango([I.atr]); const y = escala(lo, hi, y0, y1, 0.08); p.y = y; p.fmt = P;
      rejilla(p, y, P, marcas(lo, hi, 2));
      linea(I.atr, y, T1, 1.2);
      etiqueta(p, `ATR 14  ${P(I.atr[ih])}   ${PCTu(I.atr[ih] / s.c[ih], 2)} OF PRICE`);
    }
  }

  const MES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const RL = r => r.replace(/A$/, "Y");
  function fechaCorta(t) {
    if (t.length > 10) return t.slice(11, 16) === "09:30" || t.slice(11, 13) === "09" && st.rango === "5D" ? t.slice(8, 10) + " " + MES[+t.slice(5, 7) - 1] : t.slice(11, 16);
    const n = st.i1 - st.i0;
    return n > 400 ? MES[+t.slice(5, 7) - 1] + " " + t.slice(2, 4) : +t.slice(8, 10) + " " + MES[+t.slice(5, 7) - 1];
  }
  function fechaLarga(t) { return +t.slice(8, 10) + " " + MES[+t.slice(5, 7) - 1] + " " + t.slice(0, 4) + (t.length > 10 ? " " + t.slice(11, 16) : ""); }

  function lectura(i) {
    const s = st.d.serie, el = document.getElementById("t-lectura");
    if (!el) return;
    const ch = i > 0 ? s.c[i] / s.c[i - 1] - 1 : null;
    el.innerHTML = `<span>${fechaLarga(s.t[i])}</span><span>O <b>${P(s.o[i])}</b></span><span>H <b>${P(s.h[i])}</b></span><span>L <b>${P(s.l[i])}</b></span><span>C <b>${P(s.c[i])}</b></span><span class="${cls(ch)}">${PCT(ch)}</span><span>VOL <b>${VOL(s.v[i])}</b></span><span>RANGE <b>${PCTu((s.h[i] - s.l[i]) / s.l[i], 2)}</b></span>`;
  }

  // ---------------------------------------------------------------- estadística del rango
  function estadisticas() {
    const s = st.d.serie, I = st.ind, a = st.i0, b = st.i1, k = st.ind.anual;
    const r = []; for (let i = Math.max(a, 1); i <= b; i++) if (I.ret[i] != null) r.push(I.ret[i]);
    const n = r.length; if (n < 5) return null;
    const media = r.reduce((x, y) => x + y, 0) / n;
    const sd = Math.sqrt(r.reduce((x, y) => x + (y - media) ** 2, 0) / (n - 1));
    const neg = r.filter(x => x < 0), dsd = Math.sqrt(r.reduce((x, y) => x + Math.min(y, 0) ** 2, 0) / n);
    const skew = r.reduce((x, y) => x + ((y - media) / sd) ** 3, 0) / n;
    const kurt = r.reduce((x, y) => x + ((y - media) / sd) ** 4, 0) / n - 3;
    const ord = [...r].sort((x, y) => x - y), q = Math.floor(0.05 * n);
    const var95 = ord[q], cvar = ord.slice(0, q + 1).reduce((x, y) => x + y, 0) / (q + 1);
    const total = s.c[b] / s.c[a] - 1;
    const diario = st.intervalo === "1d";
    const anios = diario ? (new Date(s.t[b]) - new Date(s.t[a])) / 3.15576e10 : null;
    const cagr = diario && anios > 0.2 ? Math.pow(1 + total, 1 / anios) - 1 : null;
    let pico = s.c[a], mdd = 0; for (let i = a; i <= b; i++) { pico = Math.max(pico, s.c[i]); mdd = Math.min(mdd, s.c[i] / pico - 1); }
    const vol = sd * Math.sqrt(k), rfp = st.rf / k;
    const sharpe = (media - rfp) / sd * Math.sqrt(k), sortino = dsd ? (media - rfp) / dsd * Math.sqrt(k) : null;
    let beta = null, corr = null;
    if (I.bret) { const pa = [], pb = []; for (let i = Math.max(a, 1); i <= b; i++) if (I.ret[i] != null && I.bret[i] != null) { pa.push(I.ret[i]); pb.push(I.bret[i]); } if (pa.length > 20) { const ma = pa.reduce((x, y) => x + y) / pa.length, mb = pb.reduce((x, y) => x + y) / pb.length; let c = 0, va = 0, vb = 0; pa.forEach((x, j) => { c += (x - ma) * (pb[j] - mb); va += (x - ma) ** 2; vb += (pb[j] - mb) ** 2; }); beta = c / vb; corr = c / Math.sqrt(va * vb); } }
    const n52 = diario ? Math.max(0, b - 251) : a; let mx = -Infinity, mn = Infinity; for (let i = n52; i <= b; i++) { mx = Math.max(mx, s.h[i]); mn = Math.min(mn, s.l[i]); }
    return { n, total, cagr, vol, sharpe, sortino, mdd, calmar: cagr != null && mdd < 0 ? cagr / -mdd : null, skew, kurt, var95, cvar, mejor: ord[n - 1], peor: ord[0], pos: r.filter(x => x > 0).length / n, beta, corr, mx, mn, media, sd, r, atr: I.atr[b] / s.c[b] };
  }

  function pintarEstadisticas() {
    const E = estadisticas(), el = document.getElementById("t-stats"); if (!el) return;
    if (!E) { el.innerHTML = `<p class="tenue">Pick a longer range.</p>`; return; }
    const s = st.d.serie, b = st.i1, diario = st.intervalo === "1d";
    const f = (k, v, c = "") => `<tr><td>${k}</td><td class="n ${c}">${v}</td></tr>`;
    el.innerHTML = `<table class="t-tabla"><tbody>
      ${f("Range return", PCT(E.total), cls(E.total))}
      ${diario ? f("Annualized (CAGR)", PCT(E.cagr), cls(E.cagr)) : ""}
      ${f("Annualized volatility", PCTu(E.vol))}
      ${f("Sharpe (rf " + N(st.rf * 100, 1) + "%)", N(E.sharpe, 2))}
      ${f("Sortino", N(E.sortino, 2))}
      ${f("Max drawdown", PCT(E.mdd), "neg")}
      ${diario ? f("Calmar", N(E.calmar, 2)) : ""}
      ${E.beta != null ? f("Beta vs " + e(st.d.bench.ticker), N(E.beta, 2)) : ""}
      ${E.corr != null ? f("Correlation vs " + e(st.d.bench.ticker), N(E.corr, 2)) : ""}
      ${f("VaR 95% (one session)", PCT(E.var95), "neg")}
      ${f("CVaR 95% (mean tail loss)", PCT(E.cvar), "neg")}
      ${f("Skewness", N(E.skew, 2))}
      ${f("Excess kurtosis", N(E.kurt, 2))}
      ${f("Best / worst session", `<span class="pos">${PCT(E.mejor)}</span> / <span class="neg">${PCT(E.peor)}</span>`)}
      ${f("Up sessions", PCTu(E.pos))}
      ${f("ATR 14 / price", PCTu(E.atr, 2))}
      ${f(diario ? "52-week high" : "Range high", P(E.mx) + ` <span class="tenue">${PCT(s.c[b] / E.mx - 1, 1)}</span>`)}
      ${f(diario ? "52-week low" : "Range low", P(E.mn) + ` <span class="tenue">${PCT(s.c[b] / E.mn - 1, 1)}</span>`)}
      ${f("Observations", N(E.n, 0))}
    </tbody></table>`;
    histograma(E);
  }

  function histograma(E) {
    const c = document.getElementById("t-hist"); if (!c) return;
    const w = c.parentElement.clientWidth, h = 210, d = window.devicePixelRatio || 1;
    c.width = w * d; c.height = h * d; c.style.width = w + "px"; c.style.height = h + "px";
    const g = c.getContext("2d"); g.setTransform(d, 0, 0, d, 0, 0); g.clearRect(0, 0, w, h);
    const r = E.r, lo = Math.max(E.peor, E.media - 5 * E.sd), hi = Math.min(E.mejor, E.media + 5 * E.sd), nb = 41, bin = (hi - lo) / nb;
    const cnt = new Array(nb).fill(0); r.forEach(x => { const i = Math.min(nb - 1, Math.max(0, Math.floor((x - lo) / bin))); cnt[i]++; });
    const mx = Math.max(...cnt), pad = 22, X = v => pad + (v - lo) / (hi - lo) * (w - 2 * pad), Y = v => h - 20 - v / mx * (h - 40);
    g.strokeStyle = css("--linea"); g.beginPath(); g.moveTo(pad, h - 20 + 0.5); g.lineTo(w - pad, h - 20 + 0.5); g.stroke();
    cnt.forEach((k, i) => { const x0 = X(lo + i * bin), x1 = X(lo + (i + 1) * bin); g.fillStyle = lo + (i + 0.5) * bin < E.var95 ? css("--neg") : css("--tinta-2"); g.globalAlpha = 0.75; g.fillRect(x0 + 0.5, Y(k), Math.max(1, x1 - x0 - 1), h - 20 - Y(k)); });
    g.globalAlpha = 1;
    // normal curve with the same mean and standard deviation
    g.beginPath(); g.strokeStyle = css("--tinta"); g.lineWidth = 1.2;
    for (let i = 0; i <= 120; i++) { const v = lo + (hi - lo) * i / 120, dens = Math.exp(-0.5 * ((v - E.media) / E.sd) ** 2) / (E.sd * Math.sqrt(2 * Math.PI)) * r.length * bin; i ? g.lineTo(X(v), Y(dens)) : g.moveTo(X(v), Y(dens)); }
    g.stroke();
    const vline = (v, col, txt) => { g.strokeStyle = col; g.setLineDash([4, 3]); g.beginPath(); g.moveTo(X(v), 14); g.lineTo(X(v), h - 20); g.stroke(); g.setLineDash([]); g.fillStyle = col; g.font = "600 10px " + css("--sans"); g.textAlign = "center"; g.fillText(txt, X(v), 10); };
    vline(E.var95, css("--neg"), "VaR 95%"); vline(0, css("--tinta-3"), "0");
    g.fillStyle = css("--tinta-3"); g.font = "10px " + css("--sans"); g.textAlign = "left"; g.fillText(PCT(lo, 1), pad, h - 6); g.textAlign = "right"; g.fillText(PCT(hi, 1), w - pad, h - 6);
  }

  function pintarMensual() {
    const el = document.getElementById("t-mensual"); if (!el) return;
    if (st.intervalo !== "1d") { el.innerHTML = `<p class="tenue">Daily chart only.</p>`; return; }
    const s = st.d.serie, fin = {};
    s.t.forEach((t, i) => { fin[t.slice(0, 7)] = s.c[i]; });
    const meses = Object.keys(fin).sort(), ret = {};
    for (let i = 1; i < meses.length; i++) ret[meses[i]] = fin[meses[i]] / fin[meses[i - 1]] - 1;
    const anios = [...new Set(meses.map(m => m.slice(0, 4)))].sort().reverse().slice(0, 12);
    const celda = v => { if (v == null) return `<td></td>`; const a = Math.min(Math.abs(v) / 0.08, 1) * 0.55 + 0.06; const col = v >= 0 ? css("--pos-rgb") : css("--neg-rgb"); return `<td class="n" style="background:rgba(${col},${a.toFixed(2)})">${N(v * 100, 1)}</td>`; };
    el.innerHTML = `<div class="tabla-ancha"><table class="t-tabla t-mensual"><thead><tr><th>Year</th>${MES.map(m => `<th class="n">${m}</th>`).join("")}<th class="n">Year</th></tr></thead><tbody>
      ${anios.map(y => { const fy = fin[y + "-12"] ?? fin[meses.filter(m => m.startsWith(y)).pop()], fp = fin[(+y - 1) + "-12"]; const ya = fp ? fy / fp - 1 : null;
        return `<tr><td>${y}</td>${MES.map((_, j) => celda(ret[`${y}-${String(j + 1).padStart(2, "0")}`])).join("")}${celda(ya)}</tr>`; }).join("")}
    </tbody></table></div>`;
  }

  function pintarPosicion() {
    const el = document.getElementById("t-pos"); if (!el) return;
    const pos = st.d.posicion, s = st.d.serie, ult = s.c[s.c.length - 1], ops = st.d.operaciones;
    if (!pos) { el.innerHTML = `<p class="tenue" style="margin:0">Not held.</p>`; return; }
    const valor = pos.cantidad * ult, coste = pos.cantidad * pos.coste_medio, res = valor - coste;
    el.innerHTML = `<table class="t-tabla"><tbody>
      <tr><td>Units</td><td class="n">${N(pos.cantidad, pos.cantidad % 1 ? 4 : 0)}</td></tr>
      <tr><td>Average cost</td><td class="n">${P(pos.coste_medio)}</td></tr>
      <tr><td>Last price</td><td class="n">${P(ult)}</td></tr>
      <tr><td>Market value</td><td class="n">${N(valor, 2)} ${e(s.moneda)}</td></tr>
      <tr><td>Unrealized P&amp;L</td><td class="n ${cls(res)}">${(res >= 0 ? "+" : "−") + N(Math.abs(res), 2)} · ${PCT(coste ? res / coste : null)}</td></tr>
      <tr><td>Target weight</td><td class="n">${PCTu(pos.objetivo, 0)}</td></tr>
      <tr><td>Price at +10% / −10%</td><td class="n">${P(pos.coste_medio * 1.1)} / ${P(pos.coste_medio * 0.9)}</td></tr>
    </tbody></table>
    ${ops.length ? `<h3 style="margin:16px 0 6px">Trades</h3><table class="t-tabla"><tbody>${ops.slice().reverse().map(o => `<tr><td>${e(o.fecha)}</td><td class="${o.tipo === "comprar" ? "pos" : "neg"}">${o.tipo === "comprar" ? "BUY" : "SELL"}</td><td class="n">${N(+o.cantidad, +o.cantidad % 1 ? 4 : 0)}</td><td class="n">${P(+o.precio)}</td></tr>`).join("")}</tbody></table>` : ""}`;
  }

  // ---------------------------------------------------------------- vigilancia
  function spark(arr) {
    if (!arr || arr.length < 2) return "";
    const lo = Math.min(...arr), hi = Math.max(...arr), w = 54, h = 16;
    const pts = arr.map((v, i) => `${(i / (arr.length - 1) * w).toFixed(1)},${(h - (v - lo) / (hi - lo || 1) * h).toFixed(1)}`).join(" ");
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${arr[arr.length - 1] >= arr[0] ? css("--pos") : css("--neg")}" stroke-width="1"/></svg>`;
  }
  function filaLista(x, quitar) {
    const sel = x.ticker === st.ticker ? " sel" : "";
    if (x.error) return `<li class="t-item${sel}" data-t="${e(x.ticker)}"><span class="tk">${e(x.ticker)}</span><span class="tenue">no data</span>${quitar ? `<button class="t-x" data-quitar="${e(x.ticker)}" aria-label="Remove">×</button>` : ""}</li>`;
    return `<li class="t-item${sel}" data-t="${e(x.ticker)}"><span class="tk">${e(x.ticker)}<span class="nm">${e(x.nombre)}</span></span>${spark(x.spark)}<span class="pr">${P(x.precio)}<span class="${cls(x.d1)}">${PCT(x.d1)}</span></span>${quitar ? `<button class="t-x" data-quitar="${e(x.ticker)}" aria-label="Remove ${e(x.ticker)}">×</button>` : ""}</li>`;
  }
  function pintarLista() {
    const el = document.getElementById("t-lista"); if (!el || !st.lista) return;
    el.innerHTML = `<h3>Watchlist</h3><ul>${st.lista.mercado.map(x => filaLista(x, true)).join("")}</ul>`;
    el.querySelectorAll(".t-item").forEach(li => li.onclick = ev => { if (ev.target.dataset.quitar) return; abrir(li.dataset.t); });
    el.querySelectorAll("[data-quitar]").forEach(b => b.onclick = async ev => { ev.stopPropagation(); await api("/api/vigilancia", { quitar: b.dataset.quitar }); await cargarLista(); });
  }
  async function cargarLista() { st.lista = await api("/api/vigilancia"); pintarLista(); }

  // ---------------------------------------------------------------- carga y controles
  async function abrir(ticker, intervalo) {
    ticker = (ticker || "").trim().toUpperCase(); if (!ticker) return;
    const nuevoIv = intervalo || (["1D", "5D"].includes(st.rango) ? "5m" : "1d");
    st.ticker = ticker; st.intervalo = nuevoIv; st.cargando = true;
    history.replaceState(null, "", "#terminal/" + encodeURIComponent(ticker));
    cabecera(); pintarLista();
    const turno = st.turno = (st.turno || 0) + 1;
    try {
      const d = await api(`/api/terminal?ticker=${encodeURIComponent(ticker)}&intervalo=${nuevoIv}`);
      if (turno !== st.turno) return;
      st.d = d;
      calcular(); aplicarRango(); st.hover = -1;
      cabecera(); medir(); dibujar(); pintarEstadisticas(); pintarMensual(); pintarPosicion();
    } catch (err) { avisar(err.message, true); }
    finally { st.cargando = false; }
  }
  function cabecera() {
    const el = document.getElementById("t-cab"); if (!el) return;
    if (!st.d || st.d.serie.ticker !== st.ticker || st.d.serie.intervalo !== st.intervalo) { el.innerHTML = `<div class="t-titulo"><span class="tk">${e(st.ticker || "")}</span><span class="tenue">Loading…</span></div>`; return; }
    const s = st.d.serie, n = s.c.length, ult = s.c[n - 1];
    let ref = s.c[n - 2];
    if (st.intervalo !== "1d") { const dia = s.t[n - 1].slice(0, 10); let k = n - 1; while (k > 0 && s.t[k].startsWith(dia)) k--; ref = s.t[k].startsWith(dia) ? (s.cierre_previo || s.c[0]) : s.c[k]; }
    const ch = ult - ref, chp = ult / ref - 1, rg = s.c[st.i1] / s.c[st.i0] - 1;
    const pos = st.d.posicion;
    if (pos && pos.cantidad > 0) {
      const valor = pos.cantidad * ult, coste = pos.cantidad * pos.coste_medio, res = valor - coste, hoyEur = pos.cantidad * ch;
      el.innerHTML = `<div class="t-yo">
        <div class="t-titulo"><span class="tk">${e(s.ticker)}</span><span class="nm">${e(s.nombre)}</span><span class="chip">${e(s.mercado || "")}${s.moneda ? " · " + e(s.moneda) : ""}</span></div>
        <div class="t-cifra ${cls(res)}">${(res >= 0 ? "+" : "−") + N(Math.abs(res), 2)}<small>${e(s.moneda || "")}</small></div>
        <div class="t-sub"><b class="${cls(res)}">${PCT(coste ? res / coste : null)}</b> sobre ${N(coste, 2)} invertidos · ${N(pos.cantidad, pos.cantidad % 1 ? 4 : 0)} part. · vale ${N(valor, 2)} · hoy <b class="${cls(hoyEur)}">${(hoyEur >= 0 ? "+" : "−") + N(Math.abs(hoyEur), 2)}</b></div></div>
        <div class="t-precio t-precio-2"><b>${P(ult)}</b><span class="${cls(chp)}">${PCT(chp)} today</span><span class="${cls(rg)}">${PCT(rg)} in ${RL(st.rango)}</span><span class="tenue">${e(fechaLarga(s.t[n - 1]))}</span></div>`;
      return;
    }
    el.innerHTML = `<div class="t-titulo"><span class="tk">${e(s.ticker)}</span><span class="nm">${e(s.nombre)}</span><span class="chip">${e(s.mercado || "")}${s.moneda ? " · " + e(s.moneda) : ""}</span></div>
      <div class="t-precio"><b>${P(ult)}</b><span class="${cls(ch)}">${(ch >= 0 ? "+" : "−") + P(Math.abs(ch))} (${PCT(chp)})</span><span class="tenue">today</span><span class="${cls(rg)}">${PCT(rg)}</span><span class="tenue">in ${RL(st.rango)}</span><span class="tenue">· ${e(fechaLarga(s.t[n - 1]))}</span></div>`;
  }
  function chips(lista, activos, attr) { return lista.map(([k, n]) => `<button class="t-chip${activos.has ? (activos.has(k) ? " on" : "") : activos.includes(k) ? " on" : ""}" data-${attr}="${k}">${n}</button>`).join(""); }

  function montar(V, ticker) {
    V.innerHTML = `
    <div class="t-raiz">
      <aside class="t-lado">
        <form id="t-busca"><input id="t-q" placeholder="Ticker (e.g. AAPL, SAN.MC)  /" autocomplete="off" spellcheck="false" aria-label="Search ticker"></form>
        <p class="t-ayuda">Enter opens · Shift+Enter adds it to the list</p>
        <div id="t-lista"><p class="tenue">Loading…</p></div>
      </aside>
      <section class="t-main">
        <div id="t-cab" class="t-cab"></div>
        <div class="t-barra">
          <div class="t-grupo">${RANGOS.map(r => `<button class="t-chip${r === st.rango ? " on" : ""}" data-rango="${r}">${RL(r)}</button>`).join("")}</div>
          <div class="t-grupo"><button class="t-chip${st.tipo === "velas" ? " on" : ""}" data-tipo="velas">Candles</button><button class="t-chip${st.tipo === "linea" ? " on" : ""}" data-tipo="linea">Line</button></div>
          <div class="t-grupo">${chips(OVERLAYS, st.ov, "ov")}</div>
        </div>
        <div class="t-barra"><div class="t-grupo"><span class="t-lbl">Panes</span>${chips(PANES, st.panes, "pane")}</div></div>
        <div id="t-lectura" class="t-lectura"></div>
        <div class="t-lienzo"><canvas id="t-cv" aria-label="Price and indicator chart"></canvas></div>
        <p class="t-ayuda">⌘ + wheel or pinch: zoom · Drag: pan · Double-click: reset range · / search</p>
        <div class="t-rejilla">
          <div class="panel"><h2>Range statistics</h2><div id="t-stats"></div></div>
          <div class="panel"><h2>Return distribution</h2><canvas id="t-hist"></canvas><p class="pie-panel">Bars: how many days fell in each bucket. Line: what a normal curve would give. In red, the worst 5% of days. If the bars beat the line at the edges, there is more risk than volatility suggests.</p></div>
          <div class="panel"><h2>Position</h2><div id="t-pos"></div></div>
        </div>
        <div class="panel" style="margin-top:1px"><h2>Monthly returns (%)</h2><div id="t-mensual"></div></div>
      </section>
    </div>`;
    cv = document.getElementById("t-cv"); ctx = cv.getContext("2d");
    conectar();
    cargarLista().then(() => {
      const ini = ticker || st.ticker || (st.lista.cartera[0] || st.lista.mercado[0] || {}).ticker || "^GSPC";
      abrir(ini);
    }).catch(err => avisar(err.message, true));
  }

  function conectar() {
    document.querySelectorAll("[data-rango]").forEach(b => b.onclick = () => {
      const antes = st.intervalo; st.rango = b.dataset.rango;
      document.querySelectorAll("[data-rango]").forEach(x => x.classList.toggle("on", x === b));
      const iv = ["1D", "5D"].includes(st.rango) ? "5m" : "1d";
      if (iv !== antes) abrir(st.ticker, iv); else { aplicarRango(); cabecera(); dibujar(); pintarEstadisticas(); }
    });
    document.querySelectorAll("[data-tipo]").forEach(b => b.onclick = () => { st.tipo = b.dataset.tipo; document.querySelectorAll("[data-tipo]").forEach(x => x.classList.toggle("on", x === b)); dibujar(); });
    document.querySelectorAll("[data-ov]").forEach(b => b.onclick = () => { const k = b.dataset.ov; st.ov.has(k) ? st.ov.delete(k) : st.ov.add(k); b.classList.toggle("on"); dibujar(); });
    document.querySelectorAll("[data-pane]").forEach(b => b.onclick = () => { const k = b.dataset.pane, i = st.panes.indexOf(k); i >= 0 ? st.panes.splice(i, 1) : st.panes.push(k); b.classList.toggle("on"); medir(); dibujar(); });
    const q = document.getElementById("t-q");
    document.getElementById("t-busca").onsubmit = ev => ev.preventDefault();
    q.onkeydown = async ev => {
      if (ev.key !== "Enter") return;
      ev.preventDefault(); const t = q.value.trim().toUpperCase(); if (!t) return;
      if (ev.shiftKey) { try { await api("/api/vigilancia", { añadir: t }); await cargarLista(); avisar(t + " added to the list"); } catch (err) { avisar(err.message, true); } }
      q.value = ""; abrir(t);
    };
    cv.onmousemove = ev => {
      if (!st.d) return;
      const r = cv.getBoundingClientRect(), x = ev.clientX - r.left;
      st.mouseY = ev.clientY - r.top;
      if (st.arrastre) {
        const dx = x - st.arrastre.x, bw = anchoBarra(), mov = Math.round(-dx / bw);
        if (mov) { const n = st.d.serie.c.length, ancho = st.arrastre.i1 - st.arrastre.i0; let a = Math.max(0, Math.min(n - 1 - ancho, st.arrastre.i0 + mov)); st.i0 = a; st.i1 = a + ancho; }
      }
      st.hover = Math.max(st.i0, Math.min(st.i1, st.i0 + Math.floor(x / anchoBarra())));
      if (x > W - EJE) st.hover = -1;
      dibujar();
    };
    cv.onmouseleave = () => { st.hover = -1; st.mouseY = null; st.arrastre = null; dibujar(); };
    cv.onmousedown = ev => { const r = cv.getBoundingClientRect(); st.arrastre = { x: ev.clientX - r.left, i0: st.i0, i1: st.i1 }; cv.style.cursor = "grabbing"; };
    window.onmouseup = () => { if (st.arrastre) { st.arrastre = null; if (cv) cv.style.cursor = "crosshair"; pintarEstadisticas(); cabecera(); } };
    cv.ondblclick = () => { aplicarRango(); dibujar(); pintarEstadisticas(); cabecera(); };
    cv.onwheel = ev => {
      if (!st.d || !(ev.ctrlKey || ev.metaKey)) return; ev.preventDefault();
      const n = st.d.serie.c.length, ancho = st.i1 - st.i0 + 1, r = cv.getBoundingClientRect();
      const fx = Math.min(1, Math.max(0, (ev.clientX - r.left) / (W - EJE))), centro = st.i0 + fx * ancho;
      const nuevo = Math.max(15, Math.min(n, Math.round(ancho * (ev.deltaY > 0 ? 1.15 : 0.87))));
      let a = Math.round(centro - fx * nuevo); a = Math.max(0, Math.min(n - nuevo, a));
      st.i0 = a; st.i1 = a + nuevo - 1; dibujar(); clearTimeout(st.tw); st.tw = setTimeout(() => { pintarEstadisticas(); cabecera(); }, 200);
    };
    document.onkeydown = ev => { if (ev.key === "/" && document.activeElement !== q && location.hash.startsWith("#terminal")) { ev.preventDefault(); q.focus(); } };
  }

  function redimensionar() { if (cv && st.d && document.body.contains(cv)) { medir(); dibujar(); pintarEstadisticas(); } }
  return { montar, redimensionar, estado: st };
})();

VISTAS.terminal = (arg) => TERM.montar(V, arg ? decodeURIComponent(arg) : null);
