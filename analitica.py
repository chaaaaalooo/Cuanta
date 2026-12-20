"""Analítica avanzada de Cuanta: proyección Monte Carlo, optimización de cartera, robustez de
estrategias, régimen de mercado y registro de operaciones. Solo numpy.

Todo es descriptivo/educativo: calcula escenarios a partir de datos históricos y de las reglas
que fija el usuario; no recomienda productos concretos.
"""
import csv
import math
import os
from datetime import date

import numpy as np

DIAS_ANIO = 252


# ===================================================================== retornos
def retornos_mensuales(fechas, P):
    """P: n×k precios diarios alineados -> m×k retornos mensuales (fin de mes)."""
    m = fechas.astype("datetime64[M]")
    fin = np.r_[m[1:] != m[:-1], True]
    Pm = P[fin]
    return Pm[1:] / Pm[:-1] - 1


# ===================================================================== Monte Carlo
def montecarlo(rm_cartera, valor0, aporte_mes, anios, n=5000, bloque=6, inflacion=0.02, semilla=42,
               crecimiento_aporte=0.0):
    """Bootstrap por bloques de los retornos mensuales históricos de la cartera (conserva rachas).
    Devuelve matriz (n, meses+1) de patrimonio en euros de HOY (descontada la inflación)."""
    rng = np.random.default_rng(semilla)
    r = np.asarray(rm_cartera, dtype=float)
    meses = int(anios * 12)
    L = len(r)
    if L < bloque * 2:
        raise ValueError("Historia mensual demasiado corta para simular")
    nb = math.ceil(meses / bloque)
    inicios = rng.integers(0, L - bloque + 1, size=(n, nb))
    idx = (inicios[:, :, None] + np.arange(bloque)[None, None, :]).reshape(n, -1)[:, :meses]
    R = r[idx]
    infl_m = (1 + inflacion) ** (1 / 12) - 1
    V = np.empty((n, meses + 1))
    V[:, 0] = valor0
    ap = aporte_mes
    for t in range(meses):
        if t and t % 12 == 0:
            ap *= 1 + crecimiento_aporte
        V[:, t + 1] = (V[:, t] * (1 + R[:, t]) + ap) / (1 + infl_m)
    return V


def resumen_mc(V, objetivo=None):
    pct = np.percentile(V, [10, 25, 50, 75, 90], axis=0)
    out = {"p10": pct[0], "p25": pct[1], "p50": pct[2], "p75": pct[3], "p90": pct[4]}
    if objetivo:
        alcanza = (V >= objetivo)
        out["prob_objetivo"] = float(alcanza[:, -1].mean())
        primero = np.where(alcanza.any(axis=1), alcanza.argmax(axis=1), -1)
        ok = primero[primero >= 0]
        out["meses_mediana"] = float(np.median(ok)) if len(ok) > len(V) / 2 else None
    # peor caída dentro de cada camino (sin aportaciones no se puede separar; aproximación)
    pico = np.maximum.accumulate(V, axis=1)
    out["dd_mediana"] = float(np.median((V / pico - 1).min(axis=1)))
    return out


# ===================================================================== optimización
def _cov_shrink(R):
    """Covarianza con contracción hacia la diagonal (Ledoit-Wolf simplificado, delta fija 0.3)."""
    S = np.cov(R.T)
    if S.ndim == 0:
        return np.array([[float(S)]])
    D = np.diag(np.diag(S))
    return 0.7 * S + 0.3 * D


def paridad_riesgo(S, iters=500):
    k = len(S)
    w = np.ones(k) / k
    for _ in range(iters):
        rc = w * (S @ w)
        objetivo = rc.sum() / k
        w = w * (objetivo / np.maximum(rc, 1e-12)) ** 0.5
        w /= w.sum()
    return w


def proyectar_simplex(v, tope):
    """Proyección a {w >= 0, sum w = 1, w <= tope} (iterativa)."""
    k = len(v)
    w = np.clip(v, 0, tope)
    for _ in range(100):
        s = w.sum()
        if abs(s - 1) < 1e-10:
            break
        libres = (w > 0) & (w < tope) if s < 1 else (w > 0)
        if not libres.any():
            libres = np.ones(k, bool)
        w[libres] += (1 - s) / libres.sum()
        w = np.clip(w, 0, tope)
    return w / w.sum()


def min_varianza(S, tope=0.6, iters=3000):
    k = len(S)
    w = np.ones(k) / k
    lr = 0.5 / max(np.trace(S), 1e-9)
    for _ in range(iters):
        w = proyectar_simplex(w - lr * 2 * (S @ w), tope)
    return w


def max_sharpe(mu, S, tope=0.6, rf=0.0, iters=4000):
    """Máximo Sharpe por ascenso de gradiente sobre el simplex con tope por activo.
    mu se contrae hacia la media (los retornos esperados históricos son muy ruidosos)."""
    mu = 0.5 * mu + 0.5 * mu.mean()
    k = len(mu)
    w = np.ones(k) / k
    lr = 0.05
    for _ in range(iters):
        v = math.sqrt(max(w @ S @ w, 1e-12))
        ex = w @ mu - rf
        g = (mu * v - ex * (S @ w) / v) / v ** 2
        w = proyectar_simplex(w + lr * g, tope)
    return w


def stats_cartera(w, mu, S, rf):
    ret = float(w @ mu)
    vol = math.sqrt(max(float(w @ S @ w), 0))
    return {"ret": ret, "vol": vol, "sharpe": (ret - rf) / vol if vol > 0 else float("nan")}


def frontera(mu, S, n=3000, semilla=1):
    rng = np.random.default_rng(semilla)
    W = rng.dirichlet(np.ones(len(mu)) * 0.7, size=n)
    ret = (W * mu).sum(axis=1)
    vol = np.sqrt(np.einsum("ij,jk,ik->i", W, S, W))
    return vol, ret


# ===================================================================== robustez
def mitades(valor, fechas, metricas_fn, rf):
    """Métricas de la 1.ª mitad (dentro de muestra) y la 2.ª (fuera de muestra)."""
    h = len(valor) // 2
    a = metricas_fn(valor[:h] / valor[0], fechas[:h], rf)
    b = metricas_fn(valor[h:] / valor[h], fechas[h:], rf)
    return a, b


def rolling_sharpe(valor, ventana=756):
    r = valor[1:] / valor[:-1] - 1
    if len(r) < ventana + 10:
        return None
    c1 = np.cumsum(np.r_[0, r])
    c2 = np.cumsum(np.r_[0, r ** 2])
    m = (c1[ventana:] - c1[:-ventana]) / ventana
    v = (c2[ventana:] - c2[:-ventana]) / ventana - m ** 2
    return m / np.sqrt(np.maximum(v, 1e-12)) * math.sqrt(DIAS_ANIO)


# ===================================================================== régimen de mercado
def regimen(precio):
    """Clasifica el mercado con reglas simples y transparentes."""
    p = np.asarray(precio, dtype=float)
    sma200 = p[-200:].mean()
    r = p[1:] / p[:-1] - 1
    vol1m = r[-21:].std(ddof=1) * math.sqrt(DIAS_ANIO)
    vol_hist = np.array([r[i - 21:i].std(ddof=1) for i in range(len(r) - 252 * 5, len(r), 5) if i > 21]) * math.sqrt(DIAS_ANIO)
    pct_vol = float((vol_hist < vol1m).mean()) if len(vol_hist) else float("nan")
    dd = p[-1] / p[-252:].max() - 1
    mom12 = p[-1] / p[-253] - 1 if len(p) > 253 else float("nan")
    tend = p[-1] > sma200
    if tend and pct_vol < 0.7:
        estado, icono = "Alcista tranquilo", ""
    elif tend:
        estado, icono = "Alcista nervioso", ""
    elif pct_vol >= 0.85 and dd <= -0.15:
        estado, icono = "Bajista con pánico", ""
    else:
        estado, icono = "Bajo su media de 200 días", ""
    return {"estado": estado, "icono": icono, "sobre_sma200": bool(tend), "dist_sma200": p[-1] / sma200 - 1,
            "vol1m": vol1m, "pct_vol": pct_vol, "dd_52s": dd, "mom12": mom12}


# ===================================================================== operaciones
CAMPOS_OP = ["fecha", "tipo", "ticker", "cantidad", "precio", "comision", "nota"]


def leer_operaciones(ruta):
    if not os.path.exists(ruta):
        return []
    with open(ruta, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def registrar_operacion(ruta_ops, ruta_cartera, tipo, ticker, cantidad, precio, comision=0.0, nota="", fecha=None,
                        nombre=None, clase=None):
    """Añade la operación al diario CSV y actualiza la cartera (coste medio ponderado).
    Devuelve dict con el resultado realizado (en ventas)."""
    tipo = tipo.lower()
    if tipo not in ("comprar", "vender"):
        raise ValueError("tipo debe ser comprar o vender")
    if cantidad <= 0 or precio <= 0:
        raise ValueError("cantidad y precio deben ser positivos")
    fecha = fecha or date.today().isoformat()
    with open(ruta_cartera, encoding="utf-8") as f:
        lineas = f.read().splitlines()
    cab = lineas[0].split(",")
    filas = [l for l in lineas[1:] if l.strip()]
    datos, comentarios = [], []
    for l in filas:
        (comentarios if l.startswith("#") else datos).append(l)
    reg = list(csv.DictReader([lineas[0]] + datos))
    pos = next((r for r in reg if r["ticker"].strip().upper() == ticker.upper()), None)
    realizado = 0.0
    if tipo == "comprar":
        if pos is None:
            pos = {c: "" for c in cab}
            pos.update({"ticker": ticker, "nombre": nombre or ticker, "clase": clase or "", "cantidad": "0",
                        "coste_medio": "0", "peso_objetivo": "0"})
            reg.append(pos)
        q0, c0 = float(pos["cantidad"] or 0), float(pos["coste_medio"] or 0)
        q1 = q0 + cantidad
        pos["coste_medio"] = f"{(q0 * c0 + cantidad * precio + comision) / q1:.6g}"
        pos["cantidad"] = f"{q1:.10g}"
    else:
        if pos is None or float(pos["cantidad"] or 0) + 1e-12 < cantidad:
            raise ValueError(f"No tienes suficientes {ticker} para vender {cantidad}")
        q0, c0 = float(pos["cantidad"]), float(pos["coste_medio"] or 0)
        realizado = cantidad * (precio - c0) - comision
        pos["cantidad"] = f"{q0 - cantidad:.10g}"
    previas = leer_operaciones(ruta_ops)
    nuevo = os.path.exists(ruta_ops)
    with open(ruta_ops, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CAMPOS_OP)
        if not nuevo:
            w.writeheader()
        if q0 > 0 and not any(o["ticker"].upper() == ticker.upper() for o in previas):
            # lo que ya tenías antes de usar el diario, como un lote al coste medio
            w.writerow({"fecha": "1900-01-01", "tipo": "saldo_inicial", "ticker": ticker, "cantidad": q0,
                        "precio": c0, "comision": 0, "nota": "posición previa (fecha real desconocida)"})
        w.writerow({"fecha": fecha, "tipo": tipo, "ticker": ticker, "cantidad": cantidad, "precio": precio,
                    "comision": comision, "nota": nota})
    import io
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cab, lineterminator="\n")
    w.writeheader()
    for r in reg:
        w.writerow({c: r.get(c, "") for c in cab})
    texto = buf.getvalue() + "".join(c + "\n" for c in comentarios)
    tmp = ruta_cartera + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(texto)
    os.replace(tmp, ruta_cartera)
    return {"fecha": fecha, "realizado": realizado, "cantidad_final": float(pos["cantidad"]),
            "coste_medio": float(pos["coste_medio"])}


# ===================================================================== SVG
def svg_abanico(meses, bandas, titulo, objetivo=None, ancho=760, alto=330, fmt=lambda x: f"{x:,.0f}"):
    izq, der, arr, abj = 78, 20, 40, 30
    hi = float(np.max(bandas["p90"])) * 1.05
    if objetivo:
        hi = max(hi, objetivo * 1.1)
    lo = 0.0
    n = len(bandas["p50"])
    X = lambda i: izq + (ancho - izq - der) * i / max(n - 1, 1)
    Y = lambda y: arr + (alto - arr - abj) * (1 - (y - lo) / (hi - lo))
    paso = max(1, n // 300)
    rango = list(range(0, n, paso)) + ([n - 1] if (n - 1) % paso else [])

    def area(a, b):
        sup = " ".join(f"{X(i):.1f},{Y(bandas[a][i]):.1f}" for i in rango)
        inf = " ".join(f"{X(i):.1f},{Y(bandas[b][i]):.1f}" for i in reversed(rango))
        return sup + " " + inf

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ancho} {alto}" font-family="-apple-system,Segoe UI,sans-serif" font-size="12">',
           f'<text x="0" y="18" font-size="15" font-weight="600" fill="#888">{titulo}</text>']
    for j in range(5):
        yv = lo + (hi - lo) * j / 4
        out.append(f'<line x1="{izq}" x2="{ancho - der}" y1="{Y(yv):.1f}" y2="{Y(yv):.1f}" stroke="#8884"/>')
        out.append(f'<text x="{izq - 6}" y="{Y(yv) + 4:.1f}" text-anchor="end" fill="#888">{fmt(yv)}</text>')
    for a in range(0, n, 60):
        out.append(f'<text x="{X(a):.1f}" y="{alto - 8}" text-anchor="middle" fill="#888">{a // 12} a</text>')
    out.append(f'<polygon points="{area("p90", "p10")}" fill="#3ee6a822"/>')
    out.append(f'<polygon points="{area("p75", "p25")}" fill="#3ee6a844"/>')
    pts = " ".join(f"{X(i):.1f},{Y(bandas['p50'][i]):.1f}" for i in rango)
    out.append(f'<polyline points="{pts}" fill="none" stroke="#3ee6a8" stroke-width="2.4"/>')
    if objetivo:
        out.append(f'<line x1="{izq}" x2="{ancho - der}" y1="{Y(objetivo):.1f}" y2="{Y(objetivo):.1f}" stroke="#e0c33b" stroke-dasharray="6 4"/>')
        out.append(f'<text x="{ancho - der}" y="{Y(objetivo) - 6:.1f}" text-anchor="end" fill="#e0c33b">objetivo</text>')
    out.append(f'<rect x="{ancho - 300}" y="8" width="10" height="10" fill="#3ee6a8"/><text x="{ancho - 285}" y="17" fill="#888">mediana</text>'
               f'<rect x="{ancho - 220}" y="8" width="10" height="10" fill="#3ee6a866"/><text x="{ancho - 205}" y="17" fill="#888">50 % central</text>'
               f'<rect x="{ancho - 120}" y="8" width="10" height="10" fill="#3ee6a833"/><text x="{ancho - 105}" y="17" fill="#888">80 %</text>')
    out.append("</svg>")
    return "\n".join(out)


def svg_frontera(vol, ret, puntos, titulo, ancho=760, alto=360):
    """puntos: [(nombre, vol, ret, color)]"""
    izq, der, arr, abj = 60, 20, 40, 34
    allv = np.r_[vol, [p[1] for p in puntos]]
    allr = np.r_[ret, [p[2] for p in puntos]]
    v0, v1 = float(allv.min()) * 0.9, float(allv.max()) * 1.05
    r0, r1 = float(allr.min()) - 0.01, float(allr.max()) + 0.01
    X = lambda v: izq + (ancho - izq - der) * (v - v0) / (v1 - v0)
    Y = lambda r: arr + (alto - arr - abj) * (1 - (r - r0) / (r1 - r0))
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ancho} {alto}" font-family="-apple-system,Segoe UI,sans-serif" font-size="12">',
           f'<text x="0" y="18" font-size="15" font-weight="600" fill="#888">{titulo}</text>']
    for j in range(5):
        vv = v0 + (v1 - v0) * j / 4
        rr = r0 + (r1 - r0) * j / 4
        out.append(f'<text x="{X(vv):.1f}" y="{alto - 12}" text-anchor="middle" fill="#888">{vv * 100:.0f} %</text>')
        out.append(f'<text x="{izq - 6}" y="{Y(rr) + 4:.1f}" text-anchor="end" fill="#888">{rr * 100:.0f} %</text>')
        out.append(f'<line x1="{izq}" x2="{ancho - der}" y1="{Y(rr):.1f}" y2="{Y(rr):.1f}" stroke="#8882"/>')
    out.append(f'<text x="{ancho / 2}" y="{alto}" text-anchor="middle" fill="#888">volatilidad anual →</text>')
    for v, r in zip(vol[::3], ret[::3]):
        out.append(f'<circle cx="{X(v):.1f}" cy="{Y(r):.1f}" r="1.6" fill="#8b7bff55"/>')
    for i, (nombre, v, r, c) in enumerate(puntos):
        out.append(f'<circle cx="{X(v):.1f}" cy="{Y(r):.1f}" r="7" fill="{c}" stroke="#fff" stroke-width="1.5"/>')
        out.append(f'<text x="{X(v) + 11:.1f}" y="{Y(r) + 4 + (i % 2) * 2:.1f}" fill="{c}" font-weight="700">{nombre}</text>')
    out.append("</svg>")
    return "\n".join(out)


def svg_barras_param(etiquetas, valores, titulo, marcado=None, ancho=760, alto=220):
    izq, der, arr, abj = 50, 20, 36, 30
    mx = max(max(valores), 0.01) * 1.15
    mn = min(min(valores), 0)
    n = len(valores)
    bw = (ancho - izq - der) / n
    Y = lambda y: arr + (alto - arr - abj) * (1 - (y - mn) / (mx - mn))
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ancho} {alto}" font-family="-apple-system,Segoe UI,sans-serif" font-size="12">',
           f'<text x="0" y="18" font-size="14" font-weight="600" fill="#888">{titulo}</text>']
    for i, (e, v) in enumerate(zip(etiquetas, valores)):
        x = izq + i * bw + bw * 0.18
        c = "#e0c33b" if e == marcado else "#8b7bff"
        out.append(f'<rect x="{x:.1f}" y="{min(Y(v), Y(0)):.1f}" width="{bw * 0.64:.1f}" height="{abs(Y(0) - Y(v)):.1f}" rx="4" fill="{c}"/>')
        out.append(f'<text x="{x + bw * 0.32:.1f}" y="{min(Y(v), Y(0)) - 5:.1f}" text-anchor="middle" fill="#aaa">{v:.2f}</text>')
        out.append(f'<text x="{x + bw * 0.32:.1f}" y="{alto - 10}" text-anchor="middle" fill="#888">{e}</text>')
    out.append("</svg>")
    return "\n".join(out)


def svg_sparkline(valores, ancho=360, alto=70, color="#3ee6a8"):
    v = np.asarray(valores, dtype=float)
    lo, hi = float(v.min()), float(v.max())
    hi = hi if hi > lo else lo + 1
    n = len(v)
    paso = max(1, n // 200)
    X = lambda i: 4 + (ancho - 8) * i / max(n - 1, 1)
    Y = lambda y: 6 + (alto - 12) * (1 - (y - lo) / (hi - lo))
    pts = " ".join(f"{X(i):.1f},{Y(v[i]):.1f}" for i in range(0, n, paso))
    area = f"{X(0):.1f},{alto} " + pts + f" {X(n - 1):.1f},{alto}"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ancho} {alto}">'
            f'<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{color}" stop-opacity=".45"/>'
            f'<stop offset="1" stop-color="{color}" stop-opacity="0"/></linearGradient></defs>'
            f'<polygon points="{area}" fill="url(#g)"/><polyline points="{pts}" fill="none" stroke="{color}" stroke-width="2"/></svg>')


# =====================================================================
# Algoritmos portados de proyectos open source con licencia permisiva (ver CREDITOS.md)
# =====================================================================

# ---------- Ledoit-Wolf (scikit-learn, BSD-3; usado por PyPortfolioOpt, MIT)
def ledoit_wolf(R):
    """Covarianza contraída hacia mu·I con la intensidad óptima de Ledoit y Wolf (2004).
    R: T×N retornos. Devuelve (cov, intensidad)."""
    X = R - R.mean(axis=0)
    n, p = X.shape
    X2 = X ** 2
    emp = X.T @ X / n
    traza = X2.sum(axis=0) / n
    mu = traza.sum() / p
    beta_ = float((X2.T @ X2).sum())
    delta_ = float(((X.T @ X) ** 2).sum()) / n ** 2
    beta = (beta_ / n - delta_) / (p * n)
    delta = (delta_ - 2 * mu * traza.sum() + p * mu ** 2) / p
    beta = min(beta, delta)
    s = 0.0 if beta == 0 else beta / delta
    return (1 - s) * emp + s * mu * np.eye(p), s


# ---------- Hierarchical Risk Parity (López de Prado 2016; implementación de PyPortfolioOpt, MIT)
def _orden_cuasi_diagonal(D):
    """Clustering jerárquico de enlace simple y orden de hojas (sin scipy)."""
    n = len(D)
    grupos = {i: [i] for i in range(n)}
    dist = {(i, j): D[i, j] for i in range(n) for j in range(i + 1, n)}
    sig = n
    while len(grupos) > 1:
        (a, b), _ = min(dist.items(), key=lambda kv: kv[1])
        nuevo = grupos.pop(a) + grupos.pop(b)
        dist = {k: v for k, v in dist.items() if a not in k and b not in k}
        for g, miembros in grupos.items():
            dist[(g, sig)] = min(D[i, j] for i in miembros for j in nuevo)
        grupos[sig] = nuevo
        sig += 1
    return next(iter(grupos.values()))


def hrp(S):
    """Pesos HRP a partir de la covarianza S: agrupa activos parecidos y reparte el riesgo entre grupos."""
    v = np.sqrt(np.diag(S))
    C = S / np.outer(v, v)
    D = np.sqrt(np.clip(0.5 * (1 - C), 0, None))
    orden = _orden_cuasi_diagonal(D)
    w = np.ones(len(S))
    pila = [orden]
    while pila:
        c = pila.pop()
        if len(c) < 2:
            continue
        izq, der = c[:len(c) // 2], c[len(c) // 2:]

        def var_cluster(ix):
            sub = S[np.ix_(ix, ix)]
            iv = 1 / np.diag(sub)
            iv /= iv.sum()
            return float(iv @ sub @ iv)

        vi, vd = var_cluster(izq), var_cluster(der)
        a = 1 - vi / (vi + vd)
        w[izq] *= a
        w[der] *= 1 - a
        pila += [izq, der]
    return w / w.sum(), orden


# ---------- Asignación discreta (DiscreteAllocation.greedy_portfolio de PyPortfolioOpt, MIT)
def asignacion_discreta(importes, precios, fraccionable, presupuesto):
    """Convierte euros por activo en participaciones enteras (salvo los fraccionables) sin pasarse del presupuesto.
    Devuelve ({ticker: unidades}, sobrante)."""
    uds, gastado = {}, 0.0
    for t, eur_ in importes.items():
        q = eur_ / precios[t] if fraccionable.get(t) else math.floor(eur_ / precios[t])
        uds[t] = q
        gastado += q * precios[t]
    resto = presupuesto - gastado
    while True:  # reparte lo que sobra al activo que más se queda corto y que cabe
        falta = {t: importes[t] - uds[t] * precios[t] for t in importes if not fraccionable.get(t) and precios[t] <= resto + 1e-9}
        if not falta:
            break
        t = max(falta, key=falta.get)
        if falta[t] <= 0:
            break
        uds[t] += 1
        resto -= precios[t]
    return uds, resto


# ---------- Métricas de informe (QuantStats / empyrical, Apache-2.0)
def metricas_extra(valor, fechas):
    r = valor[1:] / valor[:-1] - 1
    r = r[np.isfinite(r)]
    pico = np.maximum.accumulate(valor)
    dd = valor / pico - 1
    ganan, pierden = r[r > 0], r[r < 0]
    m = fechas.astype("datetime64[M]")
    fin = np.r_[m[1:] != m[:-1], True]
    vm = valor[fin]
    rm = vm[1:] / vm[:-1] - 1
    sd = r.std()
    asim = float(((r - r.mean()) ** 3).mean() / sd ** 3) if sd > 0 else float("nan")
    curt = float(((r - r.mean()) ** 4).mean() / sd ** 4) if sd > 0 else float("nan")
    win = len(ganan) / len(r) if len(r) else float("nan")
    payoff = ganan.mean() / -pierden.mean() if len(ganan) and len(pierden) else float("nan")
    return {"omega": float(ganan.sum() / -pierden.sum()) if len(pierden) else float("nan"),
            "tail_ratio": float(abs(np.percentile(r, 95)) / abs(np.percentile(r, 5))) if len(r) > 20 else float("nan"),
            "ulcer": float(math.sqrt((dd ** 2).mean())),
            "recovery": float((valor[-1] / valor[0] - 1) / abs(dd.min())) if dd.min() < 0 else float("nan"),
            "asimetria": asim, "curtosis": curt,
            "mejor_dia": float(r.max()), "peor_dia": float(r.min()),
            "mejor_mes": float(rm.max()) if len(rm) else float("nan"), "peor_mes": float(rm.min()) if len(rm) else float("nan"),
            "dias_ganadores": win, "payoff": float(payoff),
            "kelly": float(win - (1 - win) / payoff) if payoff and not math.isnan(payoff) else float("nan"),
            "dias_bajo_agua_max": int(max((len(x) for x in "".join("1" if d < 0 else "0" for d in dd).split("0")), default=0))}


def retornos_mes_a_mes(valor, fechas):
    """{año: [12 retornos o nan]} para el mapa de calor."""
    m = fechas.astype("datetime64[M]")
    fin = np.r_[m[1:] != m[:-1], True]
    vm, mm = valor[fin], m[fin]
    out = {}
    for i in range(1, len(vm)):
        y = int(str(mm[i])[:4])
        mes = int(str(mm[i])[5:7])
        out.setdefault(y, [float("nan")] * 12)[mes - 1] = vm[i] / vm[i - 1] - 1
    return out


def svg_mapa_calor(tabla, titulo, ancho=760):
    anios = sorted(tabla, reverse=True)[:25]
    fila = 20
    alto = 60 + fila * len(anios)
    izq = 50
    cw = (ancho - izq - 70) / 12
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {ancho} {alto}" font-family="-apple-system,Segoe UI,sans-serif" font-size="10">',
           f'<text x="0" y="16" font-size="14" font-weight="600" fill="#888">{titulo}</text>']
    for j, mes in enumerate("EFMAMJJASOND"):
        out.append(f'<text x="{izq + j * cw + cw / 2:.1f}" y="40" text-anchor="middle" fill="#888">{mes}</text>')
    out.append(f'<text x="{ancho - 35}" y="40" text-anchor="middle" fill="#888">Año</text>')
    for i, y in enumerate(anios):
        yy = 48 + i * fila
        out.append(f'<text x="{izq - 6}" y="{yy + 13}" text-anchor="end" fill="#888">{y}</text>')
        tot = 1.0
        for j, r in enumerate(tabla[y]):
            if math.isnan(r):
                continue
            tot *= 1 + r
            k = min(1.0, abs(r) / 0.08)
            col = f"rgba(62,230,168,{0.15 + 0.75 * k:.2f})" if r >= 0 else f"rgba(240,90,90,{0.15 + 0.75 * k:.2f})"
            out.append(f'<rect x="{izq + j * cw + 1:.1f}" y="{yy}" width="{cw - 2:.1f}" height="{fila - 2}" rx="3" fill="{col}"/>')
            out.append(f'<text x="{izq + j * cw + cw / 2:.1f}" y="{yy + 13}" text-anchor="middle" fill="#fff">{r * 100:.1f}</text>')
        out.append(f'<text x="{ancho - 35}" y="{yy + 13}" text-anchor="middle" fill="{"#3ee6a8" if tot >= 1 else "#f05a5a"}" font-weight="700">{(tot - 1) * 100:.0f}%</text>')
    out.append("</svg>")
    return "\n".join(out)


# ---------- Sharpe probabilístico y deflactado (Bailey y López de Prado 2012 y 2014)
def _phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _phi_inv(p):
    """Inversa de la normal (aproximación de Acklam, error < 1e-9)."""
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00]
    if p < 0.02425:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > 1 - 0.02425:
        return -_phi_inv(1 - p)
    q = p - 0.5
    r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def sharpe_probabilistico(valor, sr_ref=0.0, rf=0.0):
    """PSR: probabilidad de que el Sharpe verdadero supere sr_ref (por periodo), corrigiendo asimetría y colas."""
    r = valor[1:] / valor[:-1] - 1 - rf / DIAS_ANIO
    r = r[np.isfinite(r)]
    T = len(r)
    sd = r.std(ddof=1)
    if T < 30 or sd == 0:
        return float("nan")
    sr = r.mean() / sd
    g3 = ((r - r.mean()) ** 3).mean() / r.std() ** 3
    g4 = ((r - r.mean()) ** 4).mean() / r.std() ** 4
    den = math.sqrt(max(1 - g3 * sr + (g4 - 1) / 4 * sr ** 2, 1e-12))
    return _phi((sr - sr_ref) * math.sqrt(T - 1) / den)


def sharpe_deflactado(valor, sharpes_anuales_probados, rf=0.0):
    """DSR: PSR contra el Sharpe que cabría esperar por suerte habiendo probado N variantes."""
    srs = np.array([s for s in sharpes_anuales_probados if not math.isnan(s)]) / math.sqrt(DIAS_ANIO)
    N = len(srs)
    if N < 2:
        return sharpe_probabilistico(valor, 0.0, rf), 0.0
    g = 0.5772156649
    sr0 = srs.std(ddof=1) * ((1 - g) * _phi_inv(1 - 1 / N) + g * _phi_inv(1 - 1 / (N * math.e)))
    return sharpe_probabilistico(valor, sr0, rf), sr0 * math.sqrt(DIAS_ANIO)


# ---------- Indicadores técnicos (fórmulas de la librería «ta», MIT)
def rsi(p, n=14):
    d = np.diff(p)
    sube, baja = np.clip(d, 0, None), np.clip(-d, 0, None)
    a = 1 / n
    ms, mb = sube[:n].mean(), baja[:n].mean()
    for i in range(n, len(d)):
        ms = ms + a * (sube[i] - ms)
        mb = mb + a * (baja[i] - mb)
    return 100.0 if mb == 0 else 100 - 100 / (1 + ms / mb)


def ema(p, n):
    k = 2 / (n + 1)
    e = np.empty(len(p))
    e[0] = p[0]
    for i in range(1, len(p)):
        e[i] = p[i] * k + e[i - 1] * (1 - k)
    return e


def macd_hist(p):
    m = ema(p, 12) - ema(p, 26)
    return float(m[-1] - ema(m, 9)[-1])


# ---------- Lotes FIFO (lógica de rp2, Apache-2.0) y fiscalidad española
TRAMOS_AHORRO_ES = [(6000, 0.19), (50000, 0.21), (200000, 0.23), (300000, 0.27), (float("inf"), 0.30)]


def cuota_ahorro(base):
    cuota, prev = 0.0, 0.0
    for tope, tipo in TRAMOS_AHORRO_ES:
        if base <= prev:
            break
        cuota += (min(base, tope) - prev) * tipo
        prev = tope
    return cuota


def lotes_fifo(operaciones):
    """Recorre operaciones (dicts con fecha, tipo, ticker, cantidad, precio, comision) en orden y devuelve
    (lotes_abiertos {ticker: [[fecha, cantidad, coste_unitario]]}, ventas [dict]) con el método FIFO
    (el que exige Hacienda para valores homogéneos, art. 37.2 LIRPF)."""
    lotes, ventas = {}, []
    for o in sorted(operaciones, key=lambda o: o["fecha"]):
        t, q, p = o["ticker"], float(o["cantidad"]), float(o["precio"])
        com = float(o.get("comision") or 0)
        if o["tipo"] in ("comprar", "saldo_inicial"):
            lotes.setdefault(t, []).append([o["fecha"], q, p + com / q])
            continue
        coste, resto, consumidos = 0.0, q, []
        while resto > 1e-12 and lotes.get(t):
            lote = lotes[t][0]
            usa = min(resto, lote[1])
            coste += usa * lote[2]
            consumidos.append((lote[0], usa, lote[2]))
            lote[1] -= usa
            resto -= usa
            if lote[1] <= 1e-12:
                lotes[t].pop(0)
        ventas.append({"fecha": o["fecha"], "ticker": t, "cantidad": q, "transmision": q * p - com,
                       "adquisicion": coste, "resultado": q * p - com - coste, "lotes": consumidos,
                       "sin_lotes": resto > 1e-9})
    # regla de los 2 meses (art. 33.5 f LIRPF): pérdida no computable si recompras homogéneos ±2 meses
    compras = [(o["ticker"], o["fecha"]) for o in operaciones if o["tipo"] == "comprar"]
    for v in ventas:
        if v["resultado"] < 0:
            f = np.datetime64(v["fecha"])
            v["dos_meses"] = any(t == v["ticker"] and abs((np.datetime64(fc) - f).astype(int)) <= 61 and fc != v["fecha"]
                                 for t, fc in compras)
        else:
            v["dos_meses"] = False
    return lotes, ventas
