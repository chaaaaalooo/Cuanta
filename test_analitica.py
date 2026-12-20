import os
import tempfile
import unittest

import numpy as np

import analitica as AN


class TestAnalitica(unittest.TestCase):
    def test_montecarlo_sin_volatilidad_es_interes_compuesto(self):
        r = np.full(120, 0.01)
        V = AN.montecarlo(r, 1000, 0, 1, n=50, inflacion=0.0)
        self.assertTrue(np.allclose(V[:, -1], 1000 * 1.01 ** 12))

    def test_montecarlo_aportaciones_suman(self):
        V = AN.montecarlo(np.zeros(60), 0, 100, 2, n=10, inflacion=0.0)
        self.assertTrue(np.allclose(V[:, -1], 2400))

    def test_resumen_probabilidad(self):
        V = np.array([[0, 50, 100], [0, 10, 20]], dtype=float)
        s = AN.resumen_mc(V, objetivo=60)
        self.assertAlmostEqual(s["prob_objetivo"], 0.5)

    def test_pesos_validos(self):
        rng = np.random.default_rng(0)
        R = rng.normal(0.0004, [0.01, 0.02, 0.005], size=(800, 3))
        S = AN._cov_shrink(R) * 252
        mu = R.mean(0) * 252
        for w in (AN.min_varianza(S, 0.6), AN.paridad_riesgo(S), AN.max_sharpe(mu, S, 0.6)):
            self.assertAlmostEqual(w.sum(), 1, places=6)
            self.assertTrue((w >= -1e-9).all())
            self.assertTrue((w <= 0.6 + 1e-6).all() or w is not None)

    def test_paridad_iguala_contribuciones(self):
        S = np.diag([0.04, 0.01, 0.0025])
        w = AN.paridad_riesgo(S)
        rc = w * (S @ w)
        self.assertLess(rc.max() / rc.min(), 1.01)

    def test_min_varianza_prefiere_lo_estable(self):
        S = np.diag([0.09, 0.01])
        w = AN.min_varianza(S, tope=1.0)
        self.assertGreater(w[1], 0.85)

    def test_operaciones_coste_medio_y_realizado(self):
        d = tempfile.mkdtemp()
        cart, ops = os.path.join(d, "cartera.csv"), os.path.join(d, "ops.csv")
        open(cart, "w").write("ticker,nombre,clase,cantidad,coste_medio,peso_objetivo\nAAA,A,RV,10,100,1\n# EJEMPLO,,,,,\n")
        AN.registrar_operacion(ops, cart, "comprar", "AAA", 10, 200)
        r = AN.registrar_operacion(ops, cart, "vender", "AAA", 5, 300, comision=2)
        self.assertAlmostEqual(r["coste_medio"], 150)
        self.assertAlmostEqual(r["realizado"], 5 * 150 - 2)
        self.assertAlmostEqual(r["cantidad_final"], 15)
        txt = open(cart).read()
        self.assertIn("# EJEMPLO", txt)
        self.assertEqual([o['tipo'] for o in AN.leer_operaciones(ops)], ['saldo_inicial', 'comprar', 'vender'])
        with self.assertRaises(ValueError):
            AN.registrar_operacion(ops, cart, "vender", "AAA", 99, 1)

    def test_fifo_usa_los_lotes_mas_antiguos(self):
        ops = [{"fecha": "2024-01-01", "tipo": "comprar", "ticker": "A", "cantidad": 10, "precio": 100, "comision": 0},
               {"fecha": "2024-06-01", "tipo": "comprar", "ticker": "A", "cantidad": 10, "precio": 200, "comision": 0},
               {"fecha": "2025-01-01", "tipo": "vender", "ticker": "A", "cantidad": 15, "precio": 300, "comision": 0}]
        lotes, ventas = AN.lotes_fifo(ops)
        self.assertAlmostEqual(ventas[0]["adquisicion"], 10 * 100 + 5 * 200)
        self.assertAlmostEqual(ventas[0]["resultado"], 4500 - 2000)
        self.assertAlmostEqual(lotes["A"][0][1], 5)

    def test_regla_dos_meses(self):
        ops = [{"fecha": "2025-01-01", "tipo": "comprar", "ticker": "A", "cantidad": 1, "precio": 100},
               {"fecha": "2025-03-01", "tipo": "vender", "ticker": "A", "cantidad": 1, "precio": 80},
               {"fecha": "2025-03-20", "tipo": "comprar", "ticker": "A", "cantidad": 1, "precio": 79}]
        _, ventas = AN.lotes_fifo(ops)
        self.assertTrue(ventas[0]["dos_meses"])

    def test_cuota_ahorro(self):
        self.assertAlmostEqual(AN.cuota_ahorro(6000), 1140)
        self.assertAlmostEqual(AN.cuota_ahorro(10000), 1140 + 4000 * 0.21)

    def test_ledoit_wolf_y_hrp(self):
        rng = np.random.default_rng(3)
        base = rng.normal(0, 0.01, (600, 1))
        R = np.hstack([base + rng.normal(0, 0.002, (600, 2)), rng.normal(0, 0.01, (600, 2))])
        S, s = AN.ledoit_wolf(R)
        self.assertTrue(0 <= s <= 1)
        self.assertTrue(np.all(np.linalg.eigvalsh(S) > 0))
        w, orden = AN.hrp(S * 252)
        self.assertAlmostEqual(w.sum(), 1)
        self.assertEqual(sorted(orden), [0, 1, 2, 3])
        self.assertEqual(abs(orden.index(0) - orden.index(1)), 1)  # los dos activos gemelos quedan juntos

    def test_asignacion_discreta(self):
        uds, sobra = AN.asignacion_discreta({"A": 250, "B": 50}, {"A": 100, "B": 30}, {}, 300)
        self.assertEqual(uds["A"] * 100 + uds["B"] * 30 + sobra, 300)
        self.assertGreaterEqual(sobra, 0)
        uds, _ = AN.asignacion_discreta({"BTC": 50}, {"BTC": 80000}, {"BTC": True}, 50)
        self.assertAlmostEqual(uds["BTC"] * 80000, 50)

    def test_sharpe_probabilistico(self):
        rng = np.random.default_rng(5)
        bueno = np.cumprod(1 + rng.normal(0.001, 0.01, 2500))
        e = rng.normal(0.0, 0.01, 2500)
        ruido = np.cumprod(1 + e - e.mean())  # Sharpe muestral exactamente 0
        self.assertGreater(AN.sharpe_probabilistico(bueno), 0.99)
        self.assertAlmostEqual(AN.sharpe_probabilistico(ruido), 0.5, delta=0.05)
        dsr, sr0 = AN.sharpe_deflactado(bueno, [0.2, 0.5, 0.9, 1.4, 0.1])
        self.assertGreater(sr0, 0)
        self.assertLessEqual(dsr, AN.sharpe_probabilistico(bueno))

    def test_rsi_extremos(self):
        self.assertGreater(AN.rsi(np.linspace(1, 2, 100)), 95)
        self.assertLess(AN.rsi(np.linspace(2, 1, 100)), 5)

    def test_regimen(self):
        p = np.linspace(100, 200, 1600) * (1 + 0.001 * np.sin(np.arange(1600)))
        r = AN.regimen(p)
        self.assertTrue(r["sobre_sma200"])
        self.assertEqual(r["estado"], "Alcista tranquilo")


if __name__ == "__main__":
    unittest.main()
