"""Backtest: decide al cierre de t, ejecuta en la apertura de t+1, con costes.

El mismo paso (`paso`) lo usa el paper trading, así que backtest y paper no pueden divergir.

Ejecución (`Reglas`), opcional y desactivada por defecto:
- impacto de mercado con la ley de la raíz cuadrada: Y · σ_diaria · √(cantidad / volumen medio),
  sumado al deslizamiento fijo de `ModeloCostes`;
- tope de participación: no se negocia más de una fracción del volumen medio de los 20 días
  anteriores; lo que no entra se intenta en la vela siguiente;
- stop de pérdida, objetivo de beneficio y stop dinámico, comprobados dentro de la vela con el
  máximo y el mínimo; si la apertura ya salta el nivel se ejecuta a la apertura (hueco);
- financiación: interés del efectivo, coste del apalancamiento y del préstamo de cortos.
Volumen medio y volatilidad se calculan solo con velas anteriores: tampoco miran el futuro.
"""
import math
from dataclasses import asdict, dataclass, field
from datetime import date

import numpy as np

from .costes import ModeloCostes
from .metricas import metricas as _metricas


def cambia_periodo(a, b, frecuencia):
    """¿Empieza un periodo nuevo entre las fechas a y b? Se rebalancea en la primera vela del periodo."""
    if frecuencia == "diaria":
        return True
    if frecuencia == "mensual":
        return a[:7] != b[:7]
    if frecuencia == "semanal":
        return date.fromisoformat(a[:10]).isocalendar()[:2] != date.fromisoformat(b[:10]).isocalendar()[:2]
    raise ValueError("frequency must be diaria, semanal or mensual")


def limitar(w, apalancamiento_max):
    w = np.where(np.isnan(w), 0.0, w)
    bruto = np.abs(w).sum()
    return w * (apalancamiento_max / bruto) if bruto > apalancamiento_max else w


@dataclass
class Reglas:
    impacto: float = 0.0               # coeficiente Y de la raíz cuadrada (0,5–1 es lo habitual)
    participacion_max: float = 0.0     # fracción del volumen medio diario; 0 = sin tope
    stop: float = 0.0                  # pérdida desde el precio medio de entrada que cierra la posición
    objetivo: float = 0.0              # beneficio desde la entrada que cierra la posición
    trailing: float = 0.0              # caída desde el mejor precio desde la entrada
    tipo_efectivo: float = 0.0         # interés anual del efectivo
    diferencial_prestamo: float = 0.02 # sobre tipo_efectivo, cuando el efectivo es negativo
    prestamo_cortos: float = 0.0       # coste anual sobre el valor de los cortos

    @classmethod
    def de(cls, d):
        if isinstance(d, Reglas) or d is None:
            return d or cls()
        return cls(**{k: float(v) for k, v in d.items() if k in cls.__dataclass_fields__})

    def dict(self):
        return asdict(self)

    def activas(self):
        return self != Reglas()


REGLAS_BASE = Reglas()


@dataclass
class Estado:
    efectivo: float
    unidades: np.ndarray
    operaciones: list = field(default_factory=list)  # (fecha, ticker, cantidad, precio, comision)
    costes: float = 0.0
    entrada: np.ndarray = None     # precio medio de entrada de cada posición
    extremo: np.ndarray = None     # mejor precio desde la entrada (para el stop dinámico)
    bloqueado: np.ndarray = None   # lado cerrado por un stop: no se reabre hasta el siguiente rebalanceo
                                   # (en diaria, hasta que la señal cambie)
    pendiente: bool = False        # quedó parte de una orden sin ejecutar por el tope de volumen
    financiacion: float = 0.0
    salidas: list = field(default_factory=list)      # (fecha, ticker, motivo)

    def preparar(self, n):
        if self.entrada is None:
            self.entrada = np.full(n, np.nan)
        if self.extremo is None:
            self.extremo = np.full(n, np.nan)
        if self.bloqueado is None:
            self.bloqueado = np.zeros(n)

    def extra(self):
        """Estado de riesgo serializable (para el paper trading)."""
        f = lambda a: [None if (x is None or not np.isfinite(x)) else float(x) for x in a]
        return {"entrada": f(self.entrada), "extremo": f(self.extremo), "bloqueado": f(self.bloqueado),
                "pendiente": self.pendiente, "financiacion": self.financiacion}

    def cargar_extra(self, d, n):
        g = lambda k, x0: np.array([x0 if v is None else v for v in d.get(k, [x0] * n)], float)
        self.entrada, self.extremo, self.bloqueado = g("entrada", np.nan), g("extremo", np.nan), g("bloqueado", 0.0)
        self.pendiente, self.financiacion = bool(d.get("pendiente", False)), float(d.get("financiacion", 0.0))


def liquidez(panel, n=20):
    """(volumen medio, volatilidad diaria) por vela con datos hasta la vela anterior. Se cachea en el panel."""
    clave = ("_liq", panel.T, n)
    if getattr(panel, "_liq_clave", None) == clave:
        return panel._liq
    v = np.where(panel.hay, panel.v, np.nan).astype(float)
    v[v <= 0] = np.nan
    lr = np.full_like(panel.cf, np.nan)
    lr[1:] = np.log(panel.cf[1:] / panel.cf[:-1])
    lr[~panel.hay] = np.nan
    adv = np.full_like(v, np.nan)
    sig = np.full_like(v, np.nan)
    with np.errstate(invalid="ignore"):
        adv[1:] = _media_valida(v, n)[:-1]
        sig[1:] = _desv_valida(lr, n)[:-1]
    panel._liq, panel._liq_clave = (adv, sig), clave
    return panel._liq


def _media_valida(x, n):
    """Media de las últimas n observaciones válidas (ignora huecos, p. ej. fines de semana)."""
    out = np.full_like(x, np.nan)
    for j in range(x.shape[1]):
        col = x[:, j]
        idx = np.where(~np.isnan(col))[0]
        if len(idx) < n:
            continue
        cs = np.concatenate([[0.0], np.cumsum(col[idx])])
        m = (cs[n:] - cs[:-n]) / n
        out[idx[n - 1:], j] = m
    # arrastra el último valor conocido a los días sin vela
    for j in range(x.shape[1]):
        ult = np.nan
        for t in range(x.shape[0]):
            if np.isnan(out[t, j]):
                out[t, j] = ult
            else:
                ult = out[t, j]
    return out


def _desv_valida(x, n):
    m = _media_valida(x, n)
    m2 = _media_valida(x * x, n)
    return np.sqrt(np.maximum(m2 - m * m, 0) * n / max(n - 1, 1))


def _dias(panel):
    if getattr(panel, "_dias_T", None) != panel.T:
        panel._dias = np.array([date.fromisoformat(f[:10]).toordinal() + (int(f[11:13]) / 24 if len(f) > 12 else 0)
                                for f in panel.fechas], float)
        panel._dias_T = panel.T
    return panel._dias


def _ejecutar(estado, panel, t, i, delta, px, costes, R, sig, adv, motivo=None):
    tk = panel.tickers[i]
    pe = costes.precio(tk, px, delta)
    if R.impacto and adv and adv > 0 and sig and sig > 0:
        imp = R.impacto * sig * math.sqrt(abs(delta) / adv)
        pe = pe * (1 + imp) if delta > 0 else pe * (1 - imp)
    com = costes.comision(tk, delta * pe)
    u0 = estado.unidades[i]
    u1 = u0 + delta
    if abs(u1) < 1e-12:
        u1 = 0.0
        estado.entrada[i] = estado.extremo[i] = np.nan
    elif u0 == 0 or np.sign(u0) != np.sign(u1) or np.isnan(estado.entrada[i]):
        estado.entrada[i] = estado.extremo[i] = pe
    elif abs(u1) > abs(u0):
        estado.entrada[i] = (estado.entrada[i] * abs(u0) + pe * abs(delta)) / abs(u1)
    estado.efectivo -= delta * pe + com
    estado.unidades[i] = u1
    estado.costes += com + abs(delta) * abs(pe - px)
    estado.operaciones.append((panel.fechas[t], tk, float(delta), float(pe), float(com)))
    if motivo:
        estado.salidas.append((panel.fechas[t], tk, motivo))
    return abs(delta * px)


def _financiar(estado, panel, t, R):
    if not (R.tipo_efectivo or R.prestamo_cortos or R.diferencial_prestamo and estado.efectivo < 0):
        return
    d = _dias(panel)
    dt = max(d[t] - d[t - 1], 0) / 365.25
    if estado.efectivo >= 0:
        inc = estado.efectivo * R.tipo_efectivo * dt
    else:
        inc = estado.efectivo * (R.tipo_efectivo + R.diferencial_prestamo) * dt
    cf = np.where(np.isnan(panel.cf[t - 1]), 0.0, panel.cf[t - 1])
    cortos = float((np.maximum(-estado.unidades, 0) * cf).sum())
    inc -= cortos * R.prestamo_cortos * dt
    estado.efectivo += inc
    estado.financiacion -= inc  # positivo = coste


def _vigilar(estado, panel, t, costes, R, sig, adv):
    """Stops y objetivos dentro de la vela t (después de ejecutar en su apertura)."""
    for i in np.where((estado.unidades != 0) & panel.hay[t])[0]:
        u, e = estado.unidades[i], estado.entrada[i]
        if np.isnan(e):
            continue
        o, h, l = panel.o[t, i], panel.h[t, i], panel.l[t, i]
        ex = estado.extremo[i] if not np.isnan(estado.extremo[i]) else e
        largo = u > 0
        s = 1 if largo else -1
        niveles = []
        if R.stop:
            niveles.append(e * (1 - s * R.stop))
        if R.trailing:
            niveles.append(ex * (1 - s * R.trailing))
        nivel = (max(niveles) if largo else min(niveles)) if niveles else None
        tp = e * (1 + s * R.objetivo) if R.objetivo else None
        fill = motivo = None
        if nivel is not None and (o <= nivel if largo else o >= nivel):
            fill, motivo = o, "stop"
        elif nivel is not None and (l <= nivel if largo else h >= nivel):
            fill, motivo = nivel, "stop"
        elif tp is not None and (o >= tp if largo else o <= tp):
            fill, motivo = o, "objetivo"
        elif tp is not None and (h >= tp if largo else l <= tp):
            fill, motivo = tp, "objetivo"
        if fill is not None:
            if motivo == "stop" and R.trailing and not (R.stop and nivel == e * (1 - s * R.stop)):
                motivo = "stop dinámico"
            _ejecutar(estado, panel, t, i, -u, fill, costes, R, sig[t, i], adv[t, i], motivo)
            estado.bloqueado[i] = s
        else:
            estado.extremo[i] = max(ex, h) if largo else min(ex, l)


def paso(estado, panel, W, t, costes, frecuencia="diaria", umbral=0.01, apalancamiento_max=1.0, forzar=False, reglas=None):
    """Procesa la vela t: ejecuta en su apertura los pesos decididos en t-1 (si toca), vigila stops y
    devuelve (capital al cierre, rotación de la vela)."""
    R = reglas or REGLAS_BASE
    estado.preparar(panel.N)
    rot = 0.0
    if t > 0:
        _financiar(estado, panel, t, R)
    usa_liq = R.impacto or R.participacion_max or R.stop or R.objetivo or R.trailing
    adv, sig = liquidez(panel) if usa_liq else (None, None)
    nuevo_periodo = t > 0 and cambia_periodo(panel.fechas[t - 1], panel.fechas[t], frecuencia)
    if t > 0 and (forzar or estado.pendiente or nuevo_periodo):
        estado.pendiente = False
        if nuevo_periodo and frecuencia != "diaria":
            estado.bloqueado[:] = 0  # tras un stop, se vuelve a decidir en el siguiente rebalanceo
        hay = panel.hay[t]
        px = np.where(hay, panel.o[t], panel.cf[t])
        px_val = np.where(np.isnan(px), 0.0, px)
        capital = estado.efectivo + float((estado.unidades * px_val).sum())
        if capital > 0:
            w = limitar(W[t - 1], apalancamiento_max)
            for i in np.where(hay)[0]:
                wi = w[i]
                if estado.bloqueado[i]:
                    if np.sign(wi) == estado.bloqueado[i]:
                        wi = 0.0
                    else:
                        estado.bloqueado[i] = 0
                obj = wi * capital / px[i]
                delta = obj - estado.unidades[i]
                if abs(delta * px[i]) < umbral * capital and wi != 0:
                    continue
                if delta == 0 or abs(delta * px[i]) < 1e-9:
                    continue
                a = adv[t, i] if adv is not None else None
                if R.participacion_max and a and a > 0 and abs(delta) > R.participacion_max * a:
                    delta = math.copysign(R.participacion_max * a, delta)
                    estado.pendiente = True
                s = sig[t, i] if sig is not None else None
                rot += _ejecutar(estado, panel, t, i, delta, px[i], costes, R, s, a) / capital
    if R.stop or R.objetivo or R.trailing:
        _vigilar(estado, panel, t, costes, R, sig, adv)
    cf = np.where(np.isnan(panel.cf[t]), 0.0, panel.cf[t])
    return estado.efectivo + float((estado.unidades * cf).sum()), rot


@dataclass
class Resultado:
    estrategia: str
    fechas: list
    tickers: list
    capital: np.ndarray
    pesos: np.ndarray
    rotacion: np.ndarray
    operaciones: list
    costes: float
    capital_inicial: float
    financiacion: float = 0.0
    salidas: list = field(default_factory=list)

    def metricas(self):
        m = _metricas(self.capital, self.fechas, self.pesos, self.rotacion, self.costes, self.capital_inicial)
        if self.financiacion:
            m["financiacion_anual"] = self.financiacion / float(np.mean(self.capital)) / m["anios"]
        m["salidas_por_stop"] = len(self.salidas)
        return m

    def rendimientos(self):
        return self.capital[1:] / self.capital[:-1] - 1


def backtest(panel, estrategia, capital=100_000.0, costes=None, frecuencia="diaria", umbral=0.01,
             apalancamiento_max=1.0, inicio=0, fin=None, W=None, reglas=None):
    """Simula la estrategia entre las filas [inicio, fin) del panel.

    Los pesos se calculan con todo el panel (la estrategia no puede mirar el futuro), así que la
    ventana empieza ya con historia para sus indicadores. En la primera vela de la ventana se
    ejecutan los pesos del día anterior: la cartera arranca invertida.
    """
    costes = costes or ModeloCostes()
    R = Reglas.de(reglas)
    W = estrategia.pesos(panel) if W is None else W
    fin = panel.T if fin is None else fin
    est = Estado(capital, np.zeros(panel.N))
    eq, rot, P = [], [], []
    for t in range(inicio, fin):
        v, r = paso(est, panel, W, t, costes, frecuencia, umbral, apalancamiento_max, forzar=(t == inicio), reglas=R)
        eq.append(v)
        rot.append(r)
        cf = np.where(np.isnan(panel.cf[t]), 0.0, panel.cf[t])
        P.append(est.unidades * cf / v if v else np.zeros(panel.N))
    return Resultado(repr(estrategia), panel.fechas[inicio:fin], panel.tickers, np.array(eq), np.array(P),
                     np.array(rot), est.operaciones, est.costes, capital, est.financiacion, est.salidas)
