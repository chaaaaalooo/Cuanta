"""Tests del motor (sin red). python3 -m unittest test_cuanta.py"""
import math
import unittest

import numpy as np

import cuanta as C


def fechas(n):
    return np.arange(np.datetime64("2010-01-01"), np.datetime64("2010-01-01") + n).astype("datetime64[D]")


class Motor(unittest.TestCase):
    def test_metricas_crecimiento_constante(self):
        f = fechas(366 * 2)
        v = 1.1 ** ((f - f[0]).astype(int) / 365.25)
        m = C.metricas(v, f)
        self.assertAlmostEqual(m["cagr"], 0.10, places=3)
        self.assertAlmostEqual(m["maxdd"], 0.0)

    def test_drawdown(self):
        v = np.array([1, 2, 1, 1.5, 3.0])
        m = C.metricas(v, fechas(5))
        self.assertAlmostEqual(m["maxdd"], -0.5)

    def test_comprar_mantener_iguala_precio_menos_coste(self):
        n = 400
        P = np.column_stack([np.linspace(100, 200, n)])
        O = np.full((n, 1), np.nan)
        O[0] = [1.0]
        valor, rot, ini = C.simular(P, O, 0.001)
        self.assertEqual(ini, 1)  # se ejecuta al día siguiente de la señal
        self.assertAlmostEqual(valor[-1] / valor[ini], P[-1, 0] / P[ini, 0], places=9)
        self.assertAlmostEqual(valor[ini], 0.999, places=9)

    def test_sin_mirar_al_futuro(self):
        # Un salto del +50 % el día de la señal no debe capturarse.
        n = 60
        p = np.ones(n) * 100
        p[30:] = 150
        P = np.column_stack([p, np.ones(n)])
        O = np.full((n, 2), np.nan)
        O[0] = [0, 1]
        O[30] = [1, 0]  # decido al cierre del día del salto
        valor, _, ini = C.simular(P, O, 0.0)
        self.assertAlmostEqual(valor[-1], 1.0)

    def test_tendencia_va_a_refugio_en_caida(self):
        n = 500
        f = fechas(n)
        a = np.r_[np.linspace(100, 200, 300), np.linspace(200, 80, 200)]
        P = np.column_stack([a, np.ones(n)])
        O = C.construir({"estrategia": "tendencia", "activos": ["A"], "refugio": "B", "sma": 50}, P, f, ["A", "B"])
        ultimo = O[~np.isnan(O).any(axis=1)][-1]
        self.assertEqual(list(ultimo), [0.0, 1.0])

    def test_aportacion_va_a_infraponderados(self):
        pos = [{"ticker": "A", "objetivo": 0.5, "valor": 900}, {"ticker": "B", "objetivo": 0.5, "valor": 100}]
        ap = C.plan_aportacion(pos, 1000, 300)
        self.assertEqual(list(ap), ["B"])
        self.assertAlmostEqual(ap["B"], 300)

    def test_formatos(self):
        self.assertEqual(C.eur(1234.5), "1.234,50 €")
        self.assertEqual(C.pct(-0.123), "−12,3 %")
        self.assertTrue(math.isnan(float("nan")))


if __name__ == "__main__":
    unittest.main()
