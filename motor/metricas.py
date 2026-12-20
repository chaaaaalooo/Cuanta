"""Métricas de una curva de capital, Sharpe probabilístico y Sharpe deflactado."""
import math
from datetime import date

import numpy as np


def periodos_por_anio(fechas):
    """Observaciones por año, deducidas del calendario (252 en bolsa, ~365 en cripto, más en intradía)."""
    a, b = date.fromisoformat(fechas[0][:10]), date.fromisoformat(fechas[-1][:10])
    anios = max((b - a).days / 365.25, 1 / 365.25)
    return max(len(fechas) - 1, 1) / anios


def caidas(equity):
    pico = np.maximum.accumulate(equity)
    return equity / pico - 1


def _phi(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def _phi_inv(p):
    # Acklam: error < 1e-9, suficiente aquí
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


def sharpe_probabilistico(r, sr_ref=0.0):
    """Probabilidad de que el Sharpe real (por periodo) supere sr_ref, corrigiendo asimetría y colas."""
    r = r[~np.isnan(r)]
    n = len(r)
    if n < 10 or r.std() == 0:
        return float("nan")
    sr = r.mean() / r.std(ddof=1)
    z = (r - r.mean()) / r.std()
    g3, g4 = (z ** 3).mean(), (z ** 4).mean()
    den = math.sqrt(max(1 - g3 * sr + (g4 - 1) / 4 * sr * sr, 1e-12))
    return _phi((sr - sr_ref) * math.sqrt(n - 1) / den)


def sharpe_deflactado(r, sharpes_probados):
    """Bailey y López de Prado (2014): ¿sobrevive el Sharpe al número de combinaciones probadas?

    sharpes_probados: Sharpe por periodo de cada combinación probada (incluida la elegida).
    """
    s = np.asarray([x for x in sharpes_probados if not np.isnan(x)])
    if len(s) < 2:
        return sharpe_probabilistico(r)
    g = 0.5772156649
    N = len(s)
    sr0 = s.std(ddof=1) * ((1 - g) * _phi_inv(1 - 1 / N) + g * _phi_inv(1 - 1 / (N * math.e)))
    return sharpe_probabilistico(r, sr0)


def metricas(equity, fechas, pesos=None, rotacion=None, costes=0.0, capital=None):
    eq = np.asarray(equity, float)
    ppa = periodos_por_anio(fechas)
    r = eq[1:] / eq[:-1] - 1
    anios = max(len(r) / ppa, 1e-9)
    total = eq[-1] / eq[0] - 1
    cagr = (eq[-1] / eq[0]) ** (1 / anios) - 1 if eq[-1] > 0 else -1.0
    vol = r.std(ddof=1) * math.sqrt(ppa) if len(r) > 1 else 0.0
    neg = r[r < 0]
    dd = caidas(eq)
    # Duración de la peor racha bajo el máximo, en periodos
    dur, act = 0, 0
    for x in dd:
        act = act + 1 if x < 0 else 0
        dur = max(dur, act)
    out = {
        "rentabilidad_total": total,
        "cagr": cagr,
        "volatilidad": vol,
        "sharpe": r.mean() / r.std(ddof=1) * math.sqrt(ppa) if len(r) > 1 and r.std() > 0 else 0.0,
        "sortino": r.mean() / math.sqrt((neg ** 2).sum() / len(r)) * math.sqrt(ppa) if len(neg) else float("inf"),
        "caida_maxima": dd.min(),
        "dias_bajo_maximo": round(dur / ppa * 365.25),
        "calmar": cagr / -dd.min() if dd.min() < 0 else float("inf"),
        "periodos_positivos": float((r > 0).mean()) if len(r) else 0.0,
        "sharpe_probabilistico": sharpe_probabilistico(r),
        "periodos_por_anio": ppa,
        "anios": anios,
    }
    if pesos is not None:
        out["exposicion_media"] = float(np.abs(pesos).sum(1).mean())
    if rotacion is not None:
        out["rotacion_anual"] = float(np.sum(rotacion) / anios)
    if costes:
        out["coste_anual"] = costes / float(eq.mean()) / anios  # lastre de los costes, en % del capital medio al año
    return out


def riesgo(r, ppa=252, referencia=None):
    """Métricas de cola y frente a una referencia. r y referencia: rendimientos por vela alineados."""
    r = np.asarray(r, float)
    r = r[~np.isnan(r)]
    out = {}
    if len(r) < 10:
        return out
    z = (r - r.mean()) / (r.std() or 1)
    q5, q95 = np.percentile(r, [5, 95])
    eq = np.cumprod(1 + r)
    dd = eq / np.maximum.accumulate(eq) - 1
    out.update({
        "asimetria": float((z ** 3).mean()),
        "curtosis": float((z ** 4).mean() - 3),
        "var_95": float(q5),
        "cvar_95": float(r[r <= q5].mean()),
        "ratio_colas": float(abs(q95 / q5)) if q5 else float("nan"),
        "ulcer": float(math.sqrt((dd ** 2).mean())),
        "mejor_periodo": float(r.max()),
        "peor_periodo": float(r.min()),
    })
    if referencia is not None:
        b = np.asarray(referencia, float)
        n = min(len(b), len(r))
        a, b = r[-n:], b[-n:]
        ok = ~np.isnan(b)
        a, b = a[ok], b[ok]
        if len(a) > 10 and b.var() > 0:
            beta = float(np.cov(a, b)[0, 1] / b.var(ddof=1))
            act = a - b
            out.update({
                "beta": beta,
                "alfa_anual": float((a.mean() - beta * b.mean()) * ppa),
                "correlacion": float(np.corrcoef(a, b)[0, 1]),
                "ratio_informacion": float(act.mean() / act.std(ddof=1) * math.sqrt(ppa)) if act.std() > 0 else float("nan"),
                "error_seguimiento": float(act.std(ddof=1) * math.sqrt(ppa)),
            })
    return out
