"""Paper trading: la estrategia corre en tiempo real con dinero simulado.

Usa el mismo `paso` que el backtest. Cada vez que se llama a `avanzar` con datos nuevos, procesa
las velas que aún no había visto: ejecuta en la apertura lo decidido al cierre anterior y valora al
cierre. El estado se guarda en un JSON legible; nunca se envía ninguna orden a un bróker.
"""
import json
import os
from datetime import datetime

import numpy as np

from .backtest import Estado, Reglas, paso
from .costes import ModeloCostes
from .datos import cargar_panel
from . import estrategias as E


def _spec(e):
    """Describe la estrategia (con reparto y volatilidad de cartera si los hay) como dict serializable."""
    from .cartera import Reparto
    d = {}
    if isinstance(e, E.VolatilidadObjetivo):
        d["vol_cartera"] = {k: e.p[k] for k in ("vol_objetivo", "ventana", "maximo")}
        e = e.p["base"]
    if isinstance(e, Reparto):
        d["reparto"] = {k: e.p[k] for k in ("metodo", "ventana", "peso_max", "cada")}
        e = e.p["base"]
    return {"estrategia": e.nombre, "parametros": e.p, **d}


class CuentaPaper:
    def __init__(self, ruta, d):
        self.ruta, self.d = ruta, d

    # ------------------------------------------------------------ crear y guardar
    @classmethod
    def crear(cls, ruta, estrategia, tickers, panel, capital=100_000.0, frecuencia="diaria", umbral=0.01,
              apalancamiento_max=1.0, costes=None, intervalo="1d", reglas=None):
        """Abre la cuenta con efectivo al cierre de la última vela del panel. Opera desde la siguiente."""
        if os.path.exists(ruta):
            raise FileExistsError(ruta)
        d = {
            **_spec(estrategia), "tickers": list(tickers),
            "intervalo": intervalo, "frecuencia": frecuencia, "umbral": umbral,
            "apalancamiento_max": apalancamiento_max, "costes": costes or {}, "reglas": Reglas.de(reglas).dict(),
            "capital_inicial": capital, "efectivo": capital, "unidades": {t: 0.0 for t in tickers},
            "ultima_fecha": panel.fechas[-1], "invertida": False, "costes_acumulados": 0.0,
            "curva": [[panel.fechas[-1], capital]], "operaciones": [],
            "creada": datetime.now().isoformat(timespec="seconds"),
        }
        c = cls(ruta, d)
        c.guardar()
        return c

    @classmethod
    def abrir(cls, ruta):
        with open(ruta, encoding="utf-8") as f:
            return cls(ruta, json.load(f))

    def guardar(self):
        tmp = self.ruta + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.ruta)

    # ------------------------------------------------------------ avanzar
    def estrategia(self):
        from .cartera import construir
        return construir(self.d)

    def avanzar(self, panel=None, proveedor=None):
        """Procesa las velas nuevas. Devuelve cuántas ha procesado."""
        d = self.d
        if panel is None:
            panel = cargar_panel(proveedor, d["tickers"], d["intervalo"])
        if panel.tickers != d["tickers"]:
            raise ValueError("The panel does not hold the same assets as the account")
        nuevas = [t for t, f in enumerate(panel.fechas) if f > d["ultima_fecha"]]
        if not nuevas:
            return 0
        W = self.estrategia().pesos(panel)
        costes = ModeloCostes(d["costes"])
        est = Estado(d["efectivo"], np.array([d["unidades"][t] for t in d["tickers"]], float), [], d["costes_acumulados"])
        est.cargar_extra(d.get("riesgo", {}), len(d["tickers"]))
        reglas = Reglas.de(d.get("reglas"))
        for t in nuevas:
            v, _ = paso(est, panel, W, t, costes, d["frecuencia"], d["umbral"], d["apalancamiento_max"],
                        forzar=not d["invertida"], reglas=reglas)
            d["invertida"] = True
            d["curva"].append([panel.fechas[t], v])
        d["efectivo"] = est.efectivo
        d["unidades"] = {tk: float(u) for tk, u in zip(d["tickers"], est.unidades)}
        d["costes_acumulados"] = est.costes
        d["operaciones"] += [list(o) for o in est.operaciones]
        d["riesgo"] = est.extra()
        d["salidas"] = d.get("salidas", []) + [list(s) for s in est.salidas]
        d["ultima_fecha"] = panel.fechas[nuevas[-1]]
        self.guardar()
        return len(nuevas)

    def capital(self):
        return self.d["curva"][-1][1]
