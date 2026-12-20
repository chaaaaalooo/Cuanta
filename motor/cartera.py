"""Construcción de cartera: separa *qué* activos quiere la estrategia de *cuánto* poner en cada uno.

La estrategia base decide la selección y el lado (el signo de sus pesos). El reparto decide el
tamaño con la covarianza de las últimas `ventana` velas, encogida con Ledoit-Wolf:
- igual: mismo peso a cada activo elegido;
- inversa_vol: peso proporcional a 1/volatilidad;
- paridad_riesgo: cada activo aporta el mismo riesgo a la cartera (ERC);
- hrp: Hierarchical Risk Parity (López de Prado), agrupa por correlación y reparte en bisección;
- min_varianza: la combinación de menor varianza, sin cortos y con tope por activo.
La exposición bruta total la sigue marcando la estrategia base, así que un filtro de tendencia que
pasa a liquidez sigue pasando a liquidez. Todo usa solo datos hasta el cierre de t.
"""
import numpy as np

from .estrategias import CATALOGO, Estrategia, VolatilidadObjetivo, _limpio, _periodos_por_anio

METODOS = ("estrategia", "igual", "inversa_vol", "paridad_riesgo", "hrp", "min_varianza")


def ledoit_wolf(X):
    """Covarianza encogida hacia la diagonal escalada (Ledoit y Wolf 2004). X: (n, k) sin NaN."""
    n, k = X.shape
    X = X - X.mean(0)
    S = X.T @ X / n
    mu = np.trace(S) / k
    F = mu * np.eye(k)
    d2 = ((S - F) ** 2).sum()
    b2 = ((X * X).sum(1) ** 2).sum() / n ** 2 - (S * S).sum() / n  # = Σ‖x xᵀ − S‖² / n², sin bucles
    delta = min(b2, d2) / d2 if d2 > 0 else 1.0
    return delta * F + (1 - delta) * S


def paridad_riesgo(S, iters=300):
    k = len(S)
    w = np.ones(k) / k
    for _ in range(iters):
        mrc = S @ w
        rc = w * mrc
        objetivo = rc.sum() / k
        w_nuevo = w * np.sqrt(objetivo / np.maximum(rc, 1e-18))
        w_nuevo /= w_nuevo.sum()
        if np.abs(w_nuevo - w).max() < 1e-10:
            w = w_nuevo
            break
        w = w_nuevo
    return w


def _orden_hrp(C):
    """Orden cuasi-diagonal por enlace simple sobre la distancia de correlación."""
    k = len(C)
    D = np.sqrt(np.clip((1 - C) / 2, 0, 1))
    grupos = {i: [i] for i in range(k)}
    dist = {(i, j): D[i, j] for i in range(k) for j in range(i + 1, k)}
    sig = k
    while len(grupos) > 1:
        (a, b) = min(dist, key=dist.get)
        nuevo = grupos.pop(a) + grupos.pop(b)
        dist = {p: v for p, v in dist.items() if a not in p and b not in p}
        for c in grupos:
            dist[(c, sig)] = min(D[x, y] for x in grupos[c] for y in nuevo)
        grupos[sig] = nuevo
        sig += 1
    return next(iter(grupos.values()))


def hrp(S):
    v = np.sqrt(np.diag(S))
    C = S / np.outer(v, v)
    orden = _orden_hrp(C)
    w = np.ones(len(S))
    pila = [orden]
    while pila:
        g = pila.pop()
        if len(g) < 2:
            continue
        a, b = g[: len(g) // 2], g[len(g) // 2:]

        def var_grupo(idx):
            s = S[np.ix_(idx, idx)]
            iv = 1 / np.diag(s)
            iv /= iv.sum()
            return iv @ s @ iv

        va, vb = var_grupo(a), var_grupo(b)
        alfa = 1 - va / (va + vb)
        w[a] *= alfa
        w[b] *= 1 - alfa
        pila += [a, b]
    return w / w.sum()


def _proyectar(v, tope):
    """Proyección sobre {w >= 0, sum w = 1, w <= tope}."""
    k = len(v)
    tope = max(tope, 1 / k)
    lo, hi = v.min() - 1, v.max()
    for _ in range(40):
        m = (lo + hi) / 2
        if np.clip(v - m, 0, tope).sum() > 1:
            lo = m
        else:
            hi = m
    return np.clip(v - hi, 0, tope)


def min_varianza(S, tope=1.0, iters=200):
    """Gradiente proyectado acelerado (FISTA) sobre el simplex con tope."""
    k = len(S)
    w = z = np.ones(k) / k
    paso = 1 / (np.linalg.eigvalsh(S).max() * 2 + 1e-12)
    a = 1.0
    for _ in range(iters):
        w_n = _proyectar(z - paso * 2 * S @ z, tope)
        a_n = (1 + np.sqrt(1 + 4 * a * a)) / 2
        z = w_n + (a - 1) / a_n * (w_n - w)
        if np.abs(w_n - w).max() < 1e-9:
            return w_n
        w, a = w_n, a_n
    return w


def repartir(metodo, S, tope=1.0):
    if metodo == "igual":
        w = np.ones(len(S)) / len(S)
    elif metodo == "inversa_vol":
        iv = 1 / np.sqrt(np.diag(S))
        w = iv / iv.sum()
    elif metodo == "paridad_riesgo":
        w = paridad_riesgo(S)
    elif metodo == "hrp":
        w = hrp(S)
    elif metodo == "min_varianza":
        return min_varianza(S, tope)
    else:
        raise ValueError("weighting: " + ", ".join(METODOS))
    if tope < 1:
        w = _proyectar(w, tope)
    return w


class Reparto(Estrategia):
    nombre = "reparto"
    descripcion = "Keeps another strategy's selection and side and allocates capital with a risk method."
    parametros = {"base": None, "metodo": "paridad_riesgo", "ventana": 126, "peso_max": 1.0, "cada": 5}

    def pesos(self, panel):
        p = self.p
        B = p["base"].pesos(panel)
        if p["metodo"] == "estrategia":
            return B
        lr = np.full_like(panel.cf, np.nan)
        lr[1:] = np.log(panel.cf[1:] / panel.cf[:-1])
        lr[~panel.hay] = np.nan  # los días sin vela no cuentan como rentabilidad cero
        W = np.zeros_like(B)
        ultimo, ult_sel = None, None
        for t in range(panel.T):
            sel = np.where(np.abs(B[t]) > 1e-12)[0]
            if not len(sel):
                ultimo = None
                continue
            bruto = np.abs(B[t]).sum()
            clave = tuple(sel)
            if ultimo is not None and clave == ult_sel and t - ultimo[0] < p["cada"]:
                W[t, sel] = ultimo[1] * np.sign(B[t, sel]) * bruto
                continue
            ventana = lr[max(0, t - p["ventana"] + 1): t + 1][:, sel]
            ventana = ventana[~np.isnan(ventana).any(1)]
            if len(ventana) < max(20, len(sel) + 2):
                w = np.ones(len(sel)) / len(sel)
            else:
                w = repartir(p["metodo"], ledoit_wolf(ventana) + np.eye(len(sel)) * 1e-12, p["peso_max"])
            W[t, sel] = w * np.sign(B[t, sel]) * bruto
            ultimo, ult_sel = (t, w), clave
        return _limpio(W, panel)

    def __repr__(self):
        return f"{self.p['base']!r} · {self.p['metodo']}"


class Combinacion(Estrategia):
    """Media ponderada de los pesos de varias estrategias: diversifica entre ideas, no solo entre activos."""
    nombre = "combinacion"
    descripcion = "Weighted sum of several strategies' weights."
    parametros = {"estrategias": (), "pesos": None}

    def pesos(self, panel):
        e = list(self.p["estrategias"])
        k = np.asarray(self.p["pesos"] or [1 / len(e)] * len(e), float)
        return sum(ki * s.pesos(panel) for ki, s in zip(k, e))

    def __repr__(self):
        return " + ".join(repr(s) for s in self.p["estrategias"])


def construir(spec):
    """Estrategia completa a partir de un dict serializable (lo guarda el paper trading).

    {"estrategia": "tendencia", "parametros": {...},
     "reparto": {"metodo": "hrp", "ventana": 126, "peso_max": 0.4},     # opcional
     "vol_cartera": {"vol_objetivo": 0.12, "ventana": 60, "maximo": 1.5}}  # opcional
    """
    e = CATALOGO[spec["estrategia"]](**(spec.get("parametros") or {}))
    rep = spec.get("reparto") or {}
    if rep.get("metodo", "estrategia") != "estrategia":
        e = Reparto(base=e, **{k: rep[k] for k in ("metodo", "ventana", "peso_max", "cada") if k in rep})
    vc = spec.get("vol_cartera") or {}
    if vc.get("vol_objetivo"):
        e = VolatilidadObjetivo(base=e, **{k: vc[k] for k in ("vol_objetivo", "ventana", "maximo") if k in vc})
    return e


__all__ = ["METODOS", "Reparto", "Combinacion", "construir", "ledoit_wolf", "paridad_riesgo", "hrp", "min_varianza",
           "_periodos_por_anio"]
