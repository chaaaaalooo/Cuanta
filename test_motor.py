"""Pruebas del motor cuant. Sin red: datos sintéticos y la caché de precios de la demo."""
import os
import tempfile
import unittest
from datetime import date, timedelta

import numpy as np

from motor import (SIN_COSTES, CuentaPaper, ModeloCostes, ProveedorCache, backtest, cargar_panel, clase_de,
                   construir_panel, walk_forward)
from motor import estrategias as E

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "datos", "precios")


def sintetico(n=900, activos=4, semilla=3, cripto=False):
    """Paseos aleatorios con tendencia; el último activo cotiza también fines de semana si cripto."""
    rng = np.random.default_rng(semilla)
    d0 = date(2020, 1, 1)
    series = []
    for j in range(activos):
        es_cripto = cripto and j == activos - 1
        fechas = [d0 + timedelta(days=i) for i in range(int(n * 1.4))]
        fechas = [f for f in fechas if es_cripto or f.weekday() < 5][:n]
        r = rng.normal(0.0004 * (j - 1), 0.012 + 0.004 * j, len(fechas))
        c = 100 * np.exp(np.cumsum(r))
        o = c * np.exp(rng.normal(0, 0.003, len(c)))
        series.append({"ticker": f"A{j}" + ("-USD" if es_cripto else ""), "t": [f.isoformat() for f in fechas],
                       "o": list(o), "h": list(np.maximum(o, c) * 1.002), "l": list(np.minimum(o, c) * 0.998),
                       "c": list(c), "v": [1000] * len(c)})
    return construir_panel(series)


TODAS = [E.CompraMantener(), E.Tendencia(ventana=120, ventana_vol=40), E.Tendencia(ventana=60, largo_corto=True),
         E.CruceMedias(rapida=20, lenta=80), E.ReversionRSI(), E.MomentoRelativo(ventana=120, saltar=10, top=2),
         E.VolatilidadObjetivo(base=E.CruceMedias(rapida=20, lenta=80))]


class TestDatos(unittest.TestCase):
    def test_calendario_mixto(self):
        p = sintetico(cripto=True)
        self.assertGreater(p.T, 900)  # la unión incluye los fines de semana del cripto
        sab = [i for i, f in enumerate(p.fechas) if date.fromisoformat(f).weekday() == 5][3]
        self.assertFalse(p.hay[sab, 0])  # la acción no se puede operar en sábado
        self.assertTrue(p.hay[sab, -1])
        self.assertEqual(p.cf[sab, 0], p.c[sab - 1, 0])  # pero se valora con el cierre del viernes

    def test_clases(self):
        self.assertEqual([clase_de(t) for t in ("AAPL", "BTC-USD", "ES=F", "EURUSD=X", "^GSPC")],
                         ["accion", "cripto", "futuro", "divisa", "indice"])

    @unittest.skipUnless(os.path.isfile(os.path.join(CACHE, "VWCE.DE.csv")), "sin caché local de precios")
    def test_cache_demo(self):
        p = cargar_panel(ProveedorCache(CACHE), ["VWCE.DE", "BTC-EUR"])
        self.assertEqual(p.tickers, ["VWCE.DE", "BTC-EUR"])
        self.assertGreater(p.T, 1000)


class TestSinFuturo(unittest.TestCase):
    def test_pesos_no_cambian_al_recortar(self):
        """W[t] calculado con todo el panel = W[t] calculado solo con datos hasta t."""
        p = sintetico(n=500, cripto=True)
        for est in TODAS:
            W = est.pesos(p)
            for t in (150, 260, 499):
                Wt = est.pesos(p.recortar(t + 1))
                np.testing.assert_allclose(W[t], Wt[t], atol=1e-12, err_msg=repr(est))

    def test_ejecuta_en_la_apertura_siguiente(self):
        p = sintetico(n=50, activos=1)
        W = np.ones((p.T, 1))
        res = backtest(p, None, W=W, costes=SIN_COSTES, umbral=0)
        fecha, _, cant, precio, _ = res.operaciones[0]
        self.assertEqual(fecha, p.fechas[1])
        self.assertAlmostEqual(precio, p.o[1, 0])


class TestBacktest(unittest.TestCase):
    def test_compra_mantener_un_activo_sigue_al_precio(self):
        p = sintetico(n=300, activos=1)
        res = backtest(p, E.CompraMantener(), costes=SIN_COSTES, umbral=1.0)
        esperado = p.c[-1, 0] / p.o[1, 0]
        self.assertAlmostEqual(res.capital[-1] / res.capital_inicial, esperado, places=9)

    def test_costes_restan(self):
        p = sintetico()
        a = backtest(p, E.Tendencia(ventana=60), costes=SIN_COSTES)
        b = backtest(p, E.Tendencia(ventana=60), costes=ModeloCostes({"accion": {"comision_pb": 20}}))
        self.assertLess(b.capital[-1], a.capital[-1])
        self.assertGreater(b.costes, 0)
        self.assertAlmostEqual(a.costes, 0)

    def test_apalancamiento_limitado(self):
        p = sintetico()
        W = np.full((p.T, p.N), 2.0)
        res = backtest(p, None, W=W, apalancamiento_max=1.0, umbral=0)
        self.assertLessEqual(np.abs(res.pesos[5:]).sum(1).max(), 1.05)

    def test_mensual_opera_menos(self):
        p = sintetico()
        d = backtest(p, E.Tendencia(ventana=60), frecuencia="diaria", umbral=0)
        m = backtest(p, E.Tendencia(ventana=60), frecuencia="mensual", umbral=0)
        self.assertLess(len(m.operaciones), len(d.operaciones) / 5)

    def test_metricas(self):
        res = backtest(sintetico(), E.CruceMedias(rapida=20, lenta=80))
        m = res.metricas()
        for k in ("cagr", "volatilidad", "sharpe", "sortino", "caida_maxima", "calmar", "rotacion_anual",
                  "exposicion_media", "sharpe_probabilistico"):
            self.assertIn(k, m)
        self.assertLessEqual(m["caida_maxima"], 0)
        self.assertAlmostEqual(m["periodos_por_anio"], 252, delta=15)


class TestValidacion(unittest.TestCase):
    def test_walk_forward(self):
        p = sintetico(n=900)
        wf = walk_forward(p, E.Tendencia, {"ventana": [40, 120, 200]}, entreno=300, prueba=150, fijos={"ventana_vol": 40})
        self.assertEqual(len(wf["tramos"]), 4)
        self.assertEqual(wf["fechas"][0], p.fechas[300])
        self.assertEqual(len(wf["capital"]), p.T - 300)
        self.assertEqual(wf["metricas"]["combinaciones"], 3)
        self.assertTrue(0 <= wf["metricas"]["sharpe_deflactado"] <= 1)


class TestPaper(unittest.TestCase):
    def test_paper_igual_que_backtest(self):
        """Paper avanzando a trozos con solo el pasado = backtest sobre el mismo periodo."""
        p = sintetico(n=400, cripto=True)
        est = E.MomentoRelativo(ventana=120, saltar=10, top=2)
        k = 200
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "cuenta.json")
            c = CuentaPaper.crear(ruta, est, p.tickers, p.recortar(k), frecuencia="semanal")
            for corte in (260, 261, 330, p.T):
                CuentaPaper.abrir(ruta).avanzar(p.recortar(corte))
            c = CuentaPaper.abrir(ruta)
            res = backtest(p, est, frecuencia="semanal", inicio=k)
            np.testing.assert_allclose([v for _, v in c.d["curva"][1:]], res.capital, rtol=1e-10)
            self.assertEqual(len(c.d["operaciones"]), len(res.operaciones))
            self.assertEqual(CuentaPaper.abrir(ruta).avanzar(p), 0)  # nada nuevo


if __name__ == "__main__":
    unittest.main()
