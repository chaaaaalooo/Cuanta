/* Gráficos SVG sin dependencias: línea/área, barras agrupadas, abanico, mapa de calor.
   Marcas finas, rejilla tenue, una sola escala, tooltip en hover. */
"use strict";
const G = (() => {
  const NS = "http://www.w3.org/2000/svg";
  const tip = () => document.getElementById("tip");
  const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();

  function el(tag, attrs, padre) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (padre) padre.appendChild(e);
    return e;
  }
  function mostrarTip(html, ev) {
    const t = tip();
    t.innerHTML = html;
    t.hidden = false;
    const w = t.offsetWidth, h = t.offsetHeight;
    let x = ev.clientX + 14, y = ev.clientY - h - 10;
    if (x + w > innerWidth - 8) x = ev.clientX - w - 14;
    if (y < 8) y = ev.clientY + 16;
    t.style.left = x + "px";
    t.style.top = y + "px";
  }
  function ocultarTip() { tip().hidden = true; }

  function escalaBonita(min, max, n = 4) {
    if (min === max) { min -= 1; max += 1; }
    const paso0 = (max - min) / n;
    const mag = Math.pow(10, Math.floor(Math.log10(paso0)));
    const paso = [1, 2, 2.5, 5, 10].map(m => m * mag).find(p => p >= paso0);
    const a = Math.floor(min / paso) * paso, b = Math.ceil(max / paso) * paso;
    const ticks = [];
    for (let v = a; v <= b + paso / 2; v += paso) ticks.push(+v.toFixed(10));
    return { min: a, max: b, ticks };
  }
  const compacto = v => {
    const a = Math.abs(v);
    if (a >= 1e6) return (v / 1e6).toLocaleString("en-US", { maximumFractionDigits: 1 }) + " M";
    if (a >= 1e4) return (v / 1e3).toLocaleString("en-US", { maximumFractionDigits: 0 }) + " k";
    if (a >= 1e3) return (v / 1e3).toLocaleString("en-US", { maximumFractionDigits: 1 }) + " k";
    return v.toLocaleString("en-US", { maximumFractionDigits: 0, useGrouping: "always" });
  };

  function marco(cont, alto, padIzq = 52) {
    cont.innerHTML = "";
    const ancho = Math.max(cont.clientWidth || 600, 280);
    const svg = el("svg", { viewBox: `0 0 ${ancho} ${alto}`, role: "img" }, cont);
    return { svg, ancho, alto, x0: padIzq, x1: ancho - 8, y0: 10, y1: alto - 26 };
  }
  function ejeY(m, esc, fmt) {
    const g = el("g", { class: "rej" }, m.svg), ge = el("g", { class: "eje" }, m.svg);
    const y = v => m.y1 - (v - esc.min) / (esc.max - esc.min) * (m.y1 - m.y0);
    esc.ticks.forEach(t => {
      el("line", { x1: m.x0, x2: m.x1, y1: y(t), y2: y(t), class: t === 0 ? "base" : "" }, g);
      const tx = el("text", { x: m.x0 - 8, y: y(t) + 4, "text-anchor": "end" }, ge);
      tx.textContent = fmt(t);
    });
    return y;
  }
  function ejeX(m, etiquetas, x, cada) {
    const ge = el("g", { class: "eje" }, m.svg);
    etiquetas.forEach((e, i) => {
      if (i % cada !== 0 && i !== etiquetas.length - 1) return;
      if (i !== etiquetas.length - 1 && etiquetas.length - 1 - i < cada * 0.6) return;
      const tx = el("text", { x: x(i), y: m.alto - 6, "text-anchor": i === 0 ? "start" : i === etiquetas.length - 1 ? "end" : "middle" }, ge);
      tx.textContent = e;
    });
  }

  /* Línea estilo terminal: eje de precios a la derecha, marca del último valor por serie,
     cabecera con el valor de cada serie bajo el cursor. series: [{nombre, valores, color, discontinua}] */
  function linea(cont, { etiquetas, series, alto = 240, fmt = compacto, fmtTip, area = true, desde0 = false, titulos, cabecera, relleno }) {
    cont.innerHTML = "";
    let cab = null;
    if (cabecera != null) {
      cab = document.createElement("div"); cab.className = "g-cab";
      cab.innerHTML = `<span class="g-tit">${cabecera}</span><span class="g-fecha"></span>` +
        series.map((s, k) => `<span class="g-s"><i style="background:${s.color}"></i>${s.nombre} <b data-k="${k}"></b></span>`).join("");
      cont.appendChild(cab);
    }
    const hueco = document.createElement("div"); cont.appendChild(hueco);
    const ancho = Math.max(cont.clientWidth || 600, 280), DER = 70;
    const svg = el("svg", { viewBox: `0 0 ${ancho} ${alto}`, role: "img" }, hueco);
    const m = { svg, ancho, alto, x0: 0, x1: ancho - DER, y0: cab ? 0.5 : 8, y1: alto - 22 };
    const todos = series.flatMap(s => s.valores).filter(v => v != null);
    let lo = Math.min(...todos), hi = Math.max(...todos);
    if (desde0) { lo = Math.min(0, lo); hi = Math.max(0, hi); }
    else { const pad = (hi - lo) * 0.08 || Math.abs(hi) * 0.05; lo -= pad; hi += pad; }
    const esc = escalaBonita(lo, hi, 5);
    const y = v => m.y1 - (v - esc.min) / (esc.max - esc.min) * (m.y1 - m.y0);
    const g = el("g", { class: "rej" }, svg), ge = el("g", { class: "eje" }, svg);
    esc.ticks.forEach(t => {
      if (y(t) < m.y0 - 1 || y(t) > m.y1 + 1) return;
      el("line", { x1: m.x0, x2: m.x1, y1: y(t), y2: y(t), class: t === 0 ? "base" : "" }, g);
      const tx = el("text", { x: m.x1 + 8, y: y(t) + 4, "text-anchor": "start" }, ge); tx.textContent = fmt(t);
    });
    el("rect", { x: m.x0 + .5, y: m.y0 + .5, width: m.x1 - m.x0 - 1, height: m.y1 - m.y0, class: "g-borde" }, svg);
    const n = etiquetas.length;
    const x = i => m.x0 + (n === 1 ? 0 : i / (n - 1) * (m.x1 - m.x0));
    const cada = Math.max(1, Math.ceil(n / 8));
    etiquetas.forEach((e, i) => {
      if (i % cada !== 0 || i === 0 || n - 1 - i < cada * 0.6) return;
      el("line", { x1: x(i), x2: x(i), y1: m.y0, y2: m.y1, class: "g-vert" }, g);
      const tx = el("text", { x: x(i), y: m.alto - 6, "text-anchor": "middle" }, ge); tx.textContent = e;
    });
    series.forEach((s, si) => {
      const pts = s.valores.map((v, i) => v == null ? null : [x(i), y(v)]).filter(Boolean);
      if (!pts.length) return;
      const d = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join("");
      if (relleno && si === 0) {
        const base = desde0 ? y(0) : m.y1;
        el("path", { d: d + `L${pts[pts.length - 1][0]} ${base}L${pts[0][0]} ${base}Z`, fill: s.color, "fill-opacity": relleno }, svg);
      }
      el("path", { d, fill: "none", stroke: s.color, "stroke-width": s.ancho || 1.5, "stroke-linejoin": "round", "stroke-dasharray": s.discontinua ? "4 3" : "" }, svg);
    });
    // marcas del último valor en el eje, sin solaparse
    const ult = series.map((s, k) => { let i = s.valores.length - 1; while (i >= 0 && s.valores[i] == null) i--; return i < 0 ? null : { k, v: s.valores[i], Y: y(s.valores[i]) }; })
      .filter(Boolean).sort((a, b) => a.Y - b.Y);
    for (let i = 1; i < ult.length; i++) if (ult[i].Y - ult[i - 1].Y < 16) ult[i].Y = ult[i - 1].Y + 16;
    ge.querySelectorAll("text").forEach(t => { const ty = +t.getAttribute("y") - 4; if (t.getAttribute("x") > m.x1 && ult.some(u => Math.abs(u.Y - ty) < 13)) t.remove(); });
    ult.forEach(u => {
      el("rect", { x: m.x1 + 1, y: u.Y - 8, width: DER - 2, height: 16, fill: series[u.k].color }, svg);
      const t = el("text", { x: m.x1 + 6, y: u.Y + 4, class: "g-ult" }, svg); t.textContent = fmt(u.v);
    });
    // cursor: retícula, fecha en el eje y valores en la cabecera
    const cruz = el("line", { y1: m.y0, y2: m.y1, class: "g-cruz", visibility: "hidden" }, svg);
    const cruzH = el("line", { x1: m.x0, x2: m.x1, class: "g-cruz", visibility: "hidden" }, svg);
    const fBox = el("rect", { y: m.y1 + 2, height: 16, class: "g-fbox", visibility: "hidden" }, svg);
    const fTxt = el("text", { y: m.y1 + 14, "text-anchor": "middle", class: "g-ftxt", visibility: "hidden" }, svg);
    const vBox = el("rect", { x: m.x1 + 1, width: DER - 2, height: 16, class: "g-fbox", visibility: "hidden" }, svg);
    const vTxt = el("text", { x: m.x1 + 6, class: "g-ftxt", visibility: "hidden" }, svg);
    const puntos = series.map(s => el("circle", { r: 3, fill: s.color, visibility: "hidden" }, svg));
    const ver = (els, v) => els.forEach(e => e.setAttribute("visibility", v ? "visible" : "hidden"));
    const fv = fmtTip || fmt;
    const rellenar = i => {
      if (!cab) return;
      cab.querySelector(".g-fecha").textContent = i == null ? "" : ((titulos && titulos[i]) || etiquetas[i]);
      cab.querySelectorAll("b[data-k]").forEach(b => {
        const s = series[+b.dataset.k]; let j = i == null ? s.valores.length - 1 : i;
        if (i == null) while (j > 0 && s.valores[j] == null) j--;
        b.textContent = s.valores[j] == null ? "—" : fv(s.valores[j]);
      });
    };
    rellenar(null);
    const capa = el("rect", { x: m.x0, y: m.y0, width: m.x1 - m.x0, height: m.y1 - m.y0, fill: "transparent" }, svg);
    capa.addEventListener("mousemove", ev => {
      const r = svg.getBoundingClientRect(), k = m.ancho / r.width;
      const px = (ev.clientX - r.left) * k, py = (ev.clientY - r.top) * k;
      const i = Math.max(0, Math.min(n - 1, Math.round((px - m.x0) / (m.x1 - m.x0) * (n - 1))));
      const X = x(i);
      cruz.setAttribute("x1", X); cruz.setAttribute("x2", X); cruzH.setAttribute("y1", py); cruzH.setAttribute("y2", py);
      const txt = (titulos && titulos[i]) || etiquetas[i]; fTxt.textContent = txt;
      const w = txt.length * 6.6 + 12, fx = Math.max(m.x0 + w / 2, Math.min(m.x1 - w / 2, X));
      fBox.setAttribute("x", fx - w / 2); fBox.setAttribute("width", w); fTxt.setAttribute("x", fx);
      const val = esc.min + (m.y1 - py) / (m.y1 - m.y0) * (esc.max - esc.min);
      vBox.setAttribute("y", py - 8); vTxt.setAttribute("y", py + 4); vTxt.textContent = fmt(val);
      ver([cruz, cruzH, fBox, fTxt, vBox, vTxt], true);
      series.forEach((s, si) => { const v = s.valores[i]; if (v == null) return ver([puntos[si]], false); puntos[si].setAttribute("cx", X); puntos[si].setAttribute("cy", y(v)); ver([puntos[si]], true); });
      if (cab) rellenar(i);
      else { let html = `<b>${txt}</b>`; series.forEach(s => { if (s.valores[i] != null) html += `<br>${series.length > 1 ? s.nombre + ": " : ""}${fv(s.valores[i])}`; }); mostrarTip(html, ev); }
    });
    capa.addEventListener("mouseleave", () => { ver([cruz, cruzH, fBox, fTxt, vBox, vTxt, ...puntos], false); rellenar(null); ocultarTip(); });
  }

  /* Barras agrupadas verticales. series: [{nombre, valores, color}] */
  function barras(cont, { etiquetas, series, alto = 240, fmt = compacto, fmtTip, titulos }) {
    const m = marco(cont, alto);
    const todos = series.flatMap(s => s.valores).filter(v => v != null);
    const esc = escalaBonita(Math.min(0, ...todos), Math.max(0, ...todos));
    const y = ejeY(m, esc, fmt);
    const n = etiquetas.length, k = series.length;
    const banda = (m.x1 - m.x0) / n, hueco = 2;
    const anchoB = Math.max(3, Math.min(22, (banda * 0.7 - hueco * (k - 1)) / k));
    const grupo = anchoB * k + hueco * (k - 1);
    const xc = i => m.x0 + banda * (i + 0.5);
    ejeX(m, etiquetas, xc, Math.max(1, Math.ceil(n / 8)));
    etiquetas.forEach((e, i) => {
      series.forEach((s, si) => {
        const v = s.valores[i];
        if (v == null) return;
        const bx = xc(i) - grupo / 2 + si * (anchoB + hueco);
        const ya = y(Math.max(v, 0)), yb = y(Math.min(v, 0));
        const h = Math.max(1, yb - ya), r = Math.min(4, anchoB / 2, h);
        // extremo de datos redondeado, anclado a la base
        const d = v >= 0
          ? `M${bx} ${yb}V${ya + r}Q${bx} ${ya} ${bx + r} ${ya}H${bx + anchoB - r}Q${bx + anchoB} ${ya} ${bx + anchoB} ${ya + r}V${yb}Z`
          : `M${bx} ${ya}V${yb - r}Q${bx} ${yb} ${bx + r} ${yb}H${bx + anchoB - r}Q${bx + anchoB} ${yb} ${bx + anchoB} ${yb - r}V${ya}Z`;
        el("path", { d, fill: s.color }, m.svg);
      });
      const hit = el("rect", { x: xc(i) - banda / 2, y: m.y0, width: banda, height: m.y1 - m.y0, fill: "transparent" }, m.svg);
      hit.addEventListener("mousemove", ev => {
        let html = `<b>${(titulos && titulos[i]) || e}</b>`;
        series.forEach(s => { if (s.valores[i] != null) html += `<br>${s.nombre}: ${(fmtTip || fmt)(s.valores[i])}`; });
        mostrarTip(html, ev);
        hit.setAttribute("fill", css("--graf-hover"));
      });
      hit.addEventListener("mouseleave", () => { ocultarTip(); hit.setAttribute("fill", "transparent"); });
    });
  }

  /* Abanico de percentiles (Monte Carlo) con línea de objetivo opcional */
  function abanico(cont, { etiquetas, p10, p25, p50, p75, p90, objetivo, alto = 280, fmt = compacto, fmtTip, titulos }) {
    const m = marco(cont, alto);
    const hi = Math.max(...p90, objetivo || 0);
    const esc = escalaBonita(0, hi);
    const y = ejeY(m, esc, fmt);
    const n = etiquetas.length;
    const x = i => m.x0 + i / (n - 1) * (m.x1 - m.x0);
    ejeX(m, etiquetas, x, Math.max(1, Math.ceil(n / 6)));
    const banda = (a, b, op) => {
      const d = a.map((v, i) => (i ? "L" : "M") + x(i) + " " + y(v)).join("") + b.map((v, i) => "L" + x(b.length - 1 - i) + " " + y(b[b.length - 1 - i])).join("") + "Z";
      el("path", { d, fill: css("--graf-banda"), "fill-opacity": op }, m.svg);
    };
    banda(p10, p90, 0.10);
    banda(p25, p75, 0.16);
    el("path", { d: p50.map((v, i) => (i ? "L" : "M") + x(i) + " " + y(v)).join(""), fill: "none", stroke: css("--graf-1"), "stroke-width": 2 }, m.svg);
    if (objetivo) {
      el("line", { x1: m.x0, x2: m.x1, y1: y(objetivo), y2: y(objetivo), stroke: css("--graf-objetivo"), "stroke-width": 1.5, "stroke-dasharray": "5 4" }, m.svg);
      const t = el("text", { x: m.x1 - 4, y: y(objetivo) - 6, "text-anchor": "end", class: "eje", fill: css("--graf-objetivo"), "font-size": 11 }, m.svg);
      t.textContent = "Independence target";
    }
    const cruz = el("line", { y1: m.y0, y2: m.y1, stroke: css("--graf-cruz"), visibility: "hidden" }, m.svg);
    const capa = el("rect", { x: m.x0, y: m.y0, width: m.x1 - m.x0, height: m.y1 - m.y0, fill: "transparent" }, m.svg);
    capa.addEventListener("mousemove", ev => {
      const r = m.svg.getBoundingClientRect();
      const px = (ev.clientX - r.left) * m.ancho / r.width;
      const i = Math.max(0, Math.min(n - 1, Math.round((px - m.x0) / (m.x1 - m.x0) * (n - 1))));
      cruz.setAttribute("x1", x(i)); cruz.setAttribute("x2", x(i)); cruz.setAttribute("visibility", "visible");
      const f = fmtTip || fmt;
      mostrarTip(`<b>${(titulos && titulos[i]) || etiquetas[i]}</b><br>Escenario favorable (p90): ${f(p90[i])}<br>Mediana: ${f(p50[i])}<br>Escenario adverso (p10): ${f(p10[i])}`, ev);
    });
    capa.addEventListener("mouseleave", () => { cruz.setAttribute("visibility", "hidden"); ocultarTip(); });
  }

  /* Mapa de calor divergente (correlaciones -1..1): azul negativo, gris neutro, naranja positivo */
  function calor(cont, { etiquetas, matriz }) {
    const n = etiquetas.length, celda = 46, izq = 92, arr = 20;
    cont.innerHTML = "";
    const ancho = izq + n * celda, alto = arr + n * celda + 4;
    const svg = el("svg", { viewBox: `0 0 ${ancho} ${alto}`, role: "img", style: `max-width:${ancho}px` }, cont);
    const mezcla = (a, b, t) => a.map((c, i) => Math.round(c + (b[i] - c) * t));
    const trip = n => css(n).split(",").map(Number);
    const gris = trip("--calor-0"), pos = trip("--calor-pos"), neg = trip("--calor-neg");
    matriz.forEach((fila, i) => {
      const t = el("text", { x: izq - 8, y: arr + i * celda + celda / 2 + 4, "text-anchor": "end", class: "eje", "font-size": 11, fill: css("--tinta-2") }, svg);
      t.textContent = etiquetas[i];
      const th = el("text", { x: izq + i * celda + celda / 2, y: 13, "text-anchor": "middle", "font-size": 10, fill: css("--tinta-2") }, svg);
      th.textContent = etiquetas[i].split(".")[0].slice(0, 6);
      fila.forEach((v, j) => {
        const c = v >= 0 ? mezcla(gris, pos, Math.min(v, 1)) : mezcla(gris, neg, Math.min(-v, 1));
        const r = el("rect", { x: izq + j * celda + 1, y: arr + i * celda + 1, width: celda - 2, height: celda - 2, fill: `rgb(${c})` }, svg);
        const tx = el("text", { x: izq + j * celda + celda / 2, y: arr + i * celda + celda / 2 + 4, "text-anchor": "middle", "font-size": 11, fill: Math.abs(v) > 0.55 ? css("--calor-texto-fuerte") : css("--tinta") }, svg);
        tx.textContent = v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
        r.addEventListener("mousemove", ev => mostrarTip(`<b>${etiquetas[i]} · ${etiquetas[j]}</b><br>Correlation ${tx.textContent}`, ev));
        r.addEventListener("mouseleave", ocultarTip);
      });
    });
  }

  return { linea, barras, abanico, calor, compacto, mostrarTip, ocultarTip };
})();
