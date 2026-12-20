"""Pruebas del motor 0.8: ejecución realista, reparto, barrido vectorizado, robustez y factores."""
import math
import os
import tempfile
import unittest

import numpy as np

from motor import CuentaPaper, Reglas, SIN_COSTES, backtest, construir_panel
from motor import estrategias as E
from motor import factores as FA
from motor import robustez as RB
from motor.cartera import Reparto, construir, hrp, ledoit_wolf, paridad_riesgo
from motor.rapido import barrido, rendimientos
from test_motor import sintetico


def caida(n=60, c0=100.0, dia_caida=30, salto=0.8):
    """Un activo plano que cae un 20 % de golpe dentro de la vela `dia_caida`."""
    fechas = [f"2021-{1 + i // 28:02d}-{1 + i % 28:02d}" for i in range(n)]
    c = np.full(n, c0)
    c[dia_caida:] = c0 * salto
    o = c.copy()
    o[dia_caida] = c0  # abre arriba, cae durante la sesión
    h = np.maximum(o, c) * 1.001
    l = np.minimum(o, c) * 0.999
    return construir_panel([{"ticker": "X", "t": fechas, "o": list(o), "h": list(h), "l": list(l), "c": list(c), "v": [1e6] * n}])


class TestEjecucion(unittest.TestCase):
    def test_sin_reglas_igual_que_antes(self):
        p = sintetico()
        a = backtest(p, E.CruceMedias(rapida=20, lenta=80), frecuencia="semanal")
        b = backtest(p, E.CruceMedias(rapida=20, lenta=80), frecuencia="semanal", reglas=Reglas())
        np.testing.assert_allclose(a.capital, b.capital)

    def test_stop_ejecuta_en_su_nivel(self):
        p = caida()
        r = backtest(p, E.CompraMantener(), costes=SIN_COSTES, reglas=Reglas(stop=0.05))
        salidas = [o for o in r.operaciones if o[2] < 0]
        self.assertEqual(len(salidas), 1)
        self.assertAlmostEqual(salidas[0][3], 95.0, places=6)  # vende en el nivel, no al cierre (80)
        self.assertEqual(r.salidas[0][2], "stop")
        self.assertAlmostEqual(r.capital[-1] / r.capital[0], 0.95, places=3)
        # y no vuelve a entrar mientras la señal siga siendo la misma
        self.assertEqual(len([o for o in r.operaciones if o[2] > 0]), 1)

    def test_stop_con_hueco_ejecuta_en_la_apertura(self):
        p = caida()
        p.o[30, 0] = 70.0
        p.l[30, 0] = 69.0
        r = backtest(p, E.CompraMantener(), costes=SIN_COSTES, reglas=Reglas(stop=0.05))
        self.assertAlmostEqual([o for o in r.operaciones if o[2] < 0][0][3], 70.0)

    def test_stops_no_miran_el_futuro(self):
        p = sintetico(n=500, cripto=True)
        est = E.Tendencia(ventana=60, ventana_vol=30)
        R = Reglas(stop=0.04, trailing=0.06, impacto=0.8, participacion_max=0.5)
        full = backtest(p, est, frecuencia="semanal", reglas=R, inicio=100)
        corto = backtest(p.recortar(350), est, frecuencia="semanal", reglas=R, inicio=100)
        np.testing.assert_allclose(full.capital[:len(corto.capital)], corto.capital, rtol=1e-12)

    def test_tope_de_volumen_reparte_la_orden(self):
        p = sintetico(n=300)
        r = backtest(p, E.CompraMantener(), capital=1e7, frecuencia="mensual", reglas=Reglas(participacion_max=0.1), inicio=60)
        adv = 1000
        for o in r.operaciones:
            self.assertLessEqual(abs(o[2]), 0.1 * adv + 1e-9)
        # sin tope compra todo el primer día; con tope, en varias velas seguidas
        self.assertGreater(len({o[0] for o in r.operaciones}), 3)

    def test_impacto_encarece(self):
        p = sintetico(n=300)
        a = backtest(p, E.CruceMedias(rapida=20, lenta=80), capital=1e7, frecuencia="semanal")
        b = backtest(p, E.CruceMedias(rapida=20, lenta=80), capital=1e7, frecuencia="semanal", reglas=Reglas(impacto=1.0))
        self.assertGreater(b.costes, a.costes)

    def test_financiacion(self):
        p = sintetico(n=300)
        r = backtest(p, E.Tendencia(ventana=60, vol_objetivo=0.02), frecuencia="semanal", reglas=Reglas(tipo_efectivo=0.05))
        self.assertLess(r.financiacion, 0)  # con mucho efectivo, la financiación es un ingreso

    def test_paper_igual_que_backtest_con_reglas_y_reparto(self):
        p = sintetico(n=420, cripto=True)
        spec = {"estrategia": "momento_relativo", "parametros": {"ventana": 120, "saltar": 10, "top": 2},
                "reparto": {"metodo": "paridad_riesgo", "ventana": 60}, "vol_cartera": {"vol_objetivo": 0.15}}
        est = construir(spec)
        R = {"stop": 0.05, "trailing": 0.08, "impacto": 0.5, "participacion_max": 0.5, "tipo_efectivo": 0.02}
        k = 200
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "c.json")
            CuentaPaper.crear(ruta, est, p.tickers, p.recortar(k), frecuencia="semanal", reglas=R)
            for corte in (260, 261, 333, p.T):
                CuentaPaper.abrir(ruta).avanzar(p.recortar(corte))
            c = CuentaPaper.abrir(ruta)
            self.assertEqual(c.d["reparto"]["metodo"], "paridad_riesgo")
            res = backtest(p, est, frecuencia="semanal", inicio=k, reglas=R)
            np.testing.assert_allclose([v for _, v in c.d["curva"][1:]], res.capital, rtol=1e-9)


class TestReparto(unittest.TestCase):
    def test_paridad_riesgo_iguala_contribuciones(self):
        rng = np.random.default_rng(1)
        S = ledoit_wolf(rng.normal(0, 1, (300, 5)) * np.array([1, 2, 3, 4, 5]))
        w = paridad_riesgo(S)
        rc = w * (S @ w)
        self.assertLess(rc.std() / rc.mean(), 1e-5)
        self.assertAlmostEqual(hrp(S).sum(), 1.0)

    def test_reparto_respeta_seleccion_y_exposicion(self):
        p = sintetico(n=500)
        base = E.MomentoRelativo(ventana=120, saltar=10, top=2)
        B = base.pesos(p)
        for m in ("igual", "inversa_vol", "paridad_riesgo", "hrp", "min_varianza"):
            W = Reparto(base=base, metodo=m, ventana=60).pesos(p)
            np.testing.assert_array_equal(np.abs(W) > 1e-12, np.abs(B) > 1e-12)
            np.testing.assert_allclose(np.abs(W).sum(1), np.abs(B).sum(1), atol=1e-9)

    def test_reparto_sin_futuro(self):
        p = sintetico(n=500)
        e = Reparto(base=E.MomentoRelativo(ventana=120, saltar=10, top=2), metodo="hrp", ventana=60)
        np.testing.assert_allclose(e.pesos(p)[:300], e.pesos(p.recortar(300)), atol=1e-12)


class TestBarrido(unittest.TestCase):
    def test_rapido_coincide_con_el_motor(self):
        p = sintetico(n=900, cripto=True)
        b = barrido(p, E.CruceMedias, {"rapida": [10, 20], "lenta": [60, 80]}, frecuencia="semanal", inicio=100)
        for c in b["combos"]:
            m = backtest(p, E.CruceMedias(**c), frecuencia="semanal", inicio=100).metricas()
            k = b["combos"].index(c)
            self.assertAlmostEqual(b["sharpe"][k], m["sharpe"], delta=0.03)
            self.assertAlmostEqual(b["cagr"][k], m["cagr"], delta=0.003)


class TestRobustez(unittest.TestCase):
    def test_pbo_ruido_cerca_de_la_mitad(self):
        rng = np.random.default_rng(5)
        R = rng.normal(0, 0.01, (2000, 40))
        self.assertTrue(0.3 < RB.pbo(R, 10)["pbo"] < 0.7)

    def test_pbo_bajo_con_una_buena(self):
        rng = np.random.default_rng(5)
        R = rng.normal(0, 0.01, (2000, 20))
        R[:, 3] += 0.002
        self.assertLess(RB.pbo(R, 10)["pbo"], 0.05)

    def test_cpcv_caminos(self):
        rng = np.random.default_rng(2)
        R = rng.normal(0.0005, 0.01, (1200, 8))
        c = RB.cpcv(R, grupos=6, prueba=2)
        self.assertEqual(c["particiones"], 15)
        self.assertEqual(c["caminos"].shape, (5, 1200))

    def test_bootstrap_ordenado(self):
        rng = np.random.default_rng(3)
        b = RB.bootstrap(rng.normal(0.0004, 0.01, 1500), n=300)
        for k in ("cagr", "sharpe", "caida_maxima"):
            v = [b[k][f"p{q}"] for q in (5, 25, 50, 75, 95)]
            self.assertEqual(v, sorted(v))

    def test_meseta(self):
        combos = [{"a": a, "b": b} for a in (1, 2, 3) for b in (1, 2, 3)]
        pico = [0, 0, 0, 0, 2, 0, 0, 0, 0]
        llano = [1, 1, 1, 1, 1.1, 1, 1, 1, 1]
        self.assertLess(RB.meseta(combos, pico)[1], 0.3)
        self.assertGreater(RB.meseta(combos, llano)[1], 0.9)


class TestFactores(unittest.TestCase):
    def test_ic_perfecto(self):
        p = sintetico(n=300, activos=8)
        fut = np.full_like(p.cf, np.nan)
        fut[:-1] = p.cf[1:] / p.cf[:-1] - 1  # trampa a propósito: el factor ES el futuro
        a = FA.analizar(p, fut, horizontes=(1,), cuantiles=4)
        self.assertGreater(a["horizontes"][1]["ic_medio"], 0.99)
        q = a["horizontes"][1]["por_cuantil"]
        self.assertEqual(q, sorted(q))

    def test_factores_de_serie_sin_futuro(self):
        p = sintetico(n=400, activos=6)
        for k, (_, _, f) in FA.FACTORES.items():
            np.testing.assert_allclose(f(p)[:250], f(p.recortar(250)), equal_nan=True, err_msg=k)


if __name__ == "__main__":
    unittest.main()
