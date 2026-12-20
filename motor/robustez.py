"""¿Es real o es suerte? Pruebas de robustez sobre un backtest y sobre un barrido de parámetros.

- PBO por CSCV (Bailey, Borwein, López de Prado y Zhu, 2015): parte la historia en S bloques, prueba
  todas las mitades posibles como "entrenamiento", elige la mejor combinación en esa mitad y mira
  en qué puesto queda en la otra. PBO = probabilidad de que la elegida quede por debajo de la mediana.
- CPCV (López de Prado, 2018): validación cruzada combinatoria con purga y embargo. En vez de un
  solo camino fuera de muestra (walk-forward) genera varios, y da una distribución del Sharpe.
- Bootstrap estacionario (Politis y Romano, 1994): remuestrea bloques de longitud aleatoria y da
  intervalos para CAGR, Sharpe y caída máxima, y un abanico de trayectorias.
- Meseta: si el mejor parámetro es un pico aislado o está rodeado de vecinos que también funcionan.
"""
import itertools
import math

import numpy as np


def _sharpe_cols(m, s):
    return np.where(s > 0, m / np.where(s > 0, s, 1), 0.0)


def pbo(R, bloques=16, ppa=252):
    """R: (T, K) rendimientos de K configuraciones. Devuelve PBO, logits y pares Sharpe dentro/fuera."""
    R = np.asarray(R, float)
    T, K = R.shape
    if K < 2:
        raise ValueError("PBO needs at least two configurations")
    S = bloques - bloques % 2
    n = T // S
    if n < 5:
        raise ValueError("History too short for that many blocks")
    R = R[T - n * S:]
    B = R.reshape(S, n, K)
    s1, s2 = B.sum(1), (B * B).sum(1)  # (S, K)
    logits, pares = [], []
    for c in itertools.combinations(range(S), S // 2):
        dentro = np.zeros(S, bool)
        dentro[list(c)] = True
        N = n * S // 2

        def sharpe(mask):
            m = s1[mask].sum(0) / N
            v = s2[mask].sum(0) / N - m * m
            return _sharpe_cols(m, np.sqrt(np.maximum(v, 0)))

        si, so = sharpe(dentro), sharpe(~dentro)
        k = int(np.argmax(si))
        rango = (so < so[k]).sum() + 0.5 * ((so == so[k]).sum() - 1) + 1  # 1..K
        w = rango / (K + 1)
        logits.append(math.log(w / (1 - w)))
        pares.append((si[k] * math.sqrt(ppa), so[k] * math.sqrt(ppa)))
    L = np.array(logits)
    P = np.array(pares)
    pendiente = float(np.polyfit(P[:, 0], P[:, 1], 1)[0]) if len(P) > 2 and P[:, 0].std() > 0 else float("nan")
    return {"pbo": float((L <= 0).mean()), "logits": L, "pares": P, "particiones": len(L), "bloques": S,
            "degradacion": pendiente, "prob_perdida": float((P[:, 1] < 0).mean())}


def cpcv(R, grupos=6, prueba=2, embargo=0.01, ppa=252):
    """Validación cruzada combinatoria purgada sobre un barrido. R: (T, K).

    Para cada partición elige la mejor configuración con los grupos de entrenamiento (sin las velas
    pegadas a los de prueba: purga + embargo) y guarda sus rendimientos en los de prueba. Con esos
    trozos reconstruye C(grupos-1, prueba-1) caminos completos fuera de muestra.
    """
    R = np.asarray(R, float)
    T, K = R.shape
    limites = np.linspace(0, T, grupos + 1).astype(int)
    emb = int(T * embargo)
    particiones = list(itertools.combinations(range(grupos), prueba))
    trozos = {}  # (partición, grupo) -> rendimientos
    elegidas = []
    for pi, c in enumerate(particiones):
        ent = np.ones(T, bool)
        for g in c:
            a, b = limites[g], limites[g + 1]
            ent[max(0, a - emb): min(T, b + emb)] = False
        r = R[ent]
        sh = _sharpe_cols(r.mean(0), r.std(0, ddof=1))
        k = int(np.argmax(sh))
        elegidas.append(k)
        for g in c:
            trozos[(pi, g)] = R[limites[g]:limites[g + 1], k]
    n_caminos = math.comb(grupos - 1, prueba - 1)
    caminos = []
    for j in range(n_caminos):
        partes = []
        for g in range(grupos):
            ps = [pi for pi, c in enumerate(particiones) if g in c]
            partes.append(trozos[(ps[j], g)])
        caminos.append(np.concatenate(partes))
    C = np.array(caminos)
    sh = _sharpe_cols(C.mean(1), C.std(1, ddof=1)) * math.sqrt(ppa)
    return {"caminos": C, "sharpe": sh, "elegidas": elegidas, "particiones": len(particiones),
            "sharpe_mediano": float(np.median(sh)), "sharpe_min": float(sh.min()), "sharpe_max": float(sh.max())}


def bootstrap(r, n=1000, bloque=None, ppa=252, semilla=7, puntos=60):
    """Bootstrap estacionario de los rendimientos r. Devuelve percentiles y un abanico de capital."""
    r = np.asarray(r, float)
    r = r[~np.isnan(r)]
    T = len(r)
    b = bloque or max(5, int(round(T ** (1 / 3))))
    g = np.random.default_rng(semilla)
    # índices: con prob. 1/b empieza bloque nuevo en un punto aleatorio, si no sigue
    nuevo = g.random((n, T)) < 1 / b
    nuevo[:, 0] = True
    inicio = g.integers(0, T, (n, T))
    idx = np.zeros((n, T), int)
    for t in range(T):
        idx[:, t] = np.where(nuevo[:, t], inicio[:, t], (idx[:, t - 1] + 1) % T if t else 0)
    M = r[idx]
    eq = np.cumprod(1 + M, 1)
    anios = T / ppa
    cagr = eq[:, -1] ** (1 / anios) - 1
    sd = M.std(1, ddof=1)
    sharpe = np.where(sd > 0, M.mean(1) / np.where(sd > 0, sd, 1), 0) * math.sqrt(ppa)
    dd = (eq / np.maximum.accumulate(eq, 1) - 1).min(1)
    q = [5, 25, 50, 75, 95]
    pc = lambda x: {f"p{k}": float(v) for k, v in zip(q, np.percentile(x, q))}
    sel = np.unique(np.linspace(0, T - 1, puntos).astype(int))
    return {"n": n, "bloque": b, "cagr": pc(cagr), "sharpe": pc(sharpe), "caida_maxima": pc(dd),
            "prob_perdida": float((eq[:, -1] < 1).mean()), "indices": sel.tolist(),
            "abanico": {f"p{k}": v.tolist() for k, v in zip(q, np.percentile(eq[:, sel], q, axis=0))}}


def meseta(combos, valores):
    """Para cada combinación, media de su valor y el de sus vecinos inmediatos en la rejilla.
    Devuelve (meseta por combo, ratio meseta_del_mejor / mejor)."""
    claves = list(combos[0])
    ejes = {k: sorted({c[k] for c in combos}, key=lambda x: (str(type(x)), x)) for k in claves}
    pos = [tuple(ejes[k].index(c[k]) for k in claves) for c in combos]
    v = np.asarray(valores, float)
    mapa = {p: i for i, p in enumerate(pos)}
    out = np.zeros(len(combos))
    for i, p in enumerate(pos):
        vec = [mapa[q] for q in itertools.product(*[(x - 1, x, x + 1) for x in p]) if q in mapa]
        out[i] = v[vec].mean()
    k = int(np.argmax(v))
    return out, (float(out[k] / v[k]) if v[k] > 0 else float("nan"))
