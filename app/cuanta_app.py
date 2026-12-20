#!/usr/bin/env python3
"""Cuanta: investigación cuantitativa, backtesting y paper trading en local.

Uso:
    python3 cuanta_app.py --sin-abrir --puerto 8767
    python3 cuanta_app.py --datos ~/ruta/datos    # carpeta con precios/ y paper/

Solo escucha en 127.0.0.1. Lo único que sale a internet es la descarga de precios del proveedor.
"""
import argparse
import json
import math
import os
import re
import secrets
import sys
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

AQUI = os.path.dirname(os.path.abspath(__file__))


def _buscar_cuanta():
    d = AQUI
    while d != os.path.dirname(d):
        if os.path.isdir(os.path.join(d, "motor")):
            return d
        d = os.path.dirname(d)
    raise ImportError("Cannot find the Cuanta engine")


sys.path.insert(0, os.environ.get("CUANTA_DIR") or _buscar_cuanta())
import numpy as np  # noqa: E402

import motor  # noqa: E402
from motor import CuentaPaper, ModeloCostes, ProveedorYahoo, backtest, cargar_panel, walk_forward  # noqa: E402
from motor import estrategias as E  # noqa: E402
from motor import yahoo as Y  # noqa: E402
from motor import factores as FA  # noqa: E402
from motor import robustez as RB  # noqa: E402
from motor.backtest import Reglas  # noqa: E402
from motor.cartera import METODOS, Reparto, construir  # noqa: E402
from motor.metricas import caidas, periodos_por_anio, riesgo  # noqa: E402
from motor.rapido import barrido  # noqa: E402

VERSION = "0.8.0"
WEB = os.path.join(AQUI, "web")
TIPOS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8"}

PERFILES = {  # costes: ajustes por clase de activo para ModeloCostes
    "minorista": {},
    "institucional": {c: {"comision_pb": v["comision_pb"] / 5, "deslizamiento_pb": v["deslizamiento_pb"] / 2}
                      for c, v in motor.costes.DEFECTO.items()},
    "sin_costes": {c: {"comision_pb": 0.0, "deslizamiento_pb": 0.0} for c in motor.costes.DEFECTO},
}
FRECUENCIAS = ("diaria", "semanal", "mensual")


class Estado:
    datos = None
    token = None
    lock = threading.Lock()

    @classmethod
    def proveedor(cls):
        return ProveedorYahoo(os.path.join(cls.datos, "precios"))

    @classmethod
    def config(cls):
        p = os.path.join(cls.datos, "config.json")
        return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {}

    @classmethod
    def guardar_config(cls, c):
        with open(os.path.join(cls.datos, "config.json"), "w", encoding="utf-8") as f:
            json.dump(c, f, ensure_ascii=False, indent=1)


def limpio(x):
    """JSON sin NaN ni infinitos, con arrays de numpy como listas."""
    if isinstance(x, dict):
        return {k: limpio(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [limpio(v) for v in x]
    if isinstance(x, np.ndarray):
        return limpio(x.tolist())
    if isinstance(x, (np.floating, float)):
        return float(x) if math.isfinite(x) else None
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.bool_):
        return bool(x)
    return x


# ------------------------------------------------------------------ investigación (Terminal)
def terminal(ticker, intervalo, forzar=False):
    if not ticker:
        raise ValueError("ticker missing")
    cache = os.path.join(Estado.datos, "precios")
    s = Y.ohlc(cache, ticker, intervalo, forzar)
    out = {"serie": s, "bench": None, "posicion": None, "operaciones": []}
    ref = Estado.config().get("referencia", "^GSPC")
    if intervalo == "1d" and ref.upper() != s["ticker"]:
        try:
            b = Y.ohlc(cache, ref, "1d")
            out["bench"] = {"ticker": ref, "nombre": b.get("nombre", ref), "t": b["t"], "c": b["c"]}
        except Exception:
            pass
    return out


def vigilancia(cambio=None):
    c = Estado.config()
    lista = c.get("vigilar", ["SPY", "QQQ", "TLT", "GLD", "EURUSD=X", "ES=F", "GC=F", "BTC-USD", "ETH-USD", "^VIX"])
    if cambio:
        if cambio.get("añadir"):
            t = cambio["añadir"].strip().upper()
            if t and t not in lista:
                lista.append(t)
        if cambio.get("quitar"):
            lista = [t for t in lista if t != cambio["quitar"]]
        c["vigilar"] = lista
        Estado.guardar_config(c)
    return {"cartera": [], "mercado": Y.resumen_lista(os.path.join(Estado.datos, "precios"), lista)}


# ------------------------------------------------------------------ backtest
def catalogo():
    out = []
    for n, c in E.CATALOGO.items():
        out.append({"nombre": n, "descripcion": c.descripcion, "parametros": c.parametros, "rejilla": c.rejilla})
    return {"estrategias": out, "frecuencias": FRECUENCIAS, "costes": list(PERFILES), "repartos": list(METODOS),
            "reglas": Reglas().dict(), "factores": {k: {"nombre": n, "descripcion": d} for k, (n, d, _) in FA.FACTORES.items()}}


def _config(b):
    tickers = []
    for t in re.split(r"[\s,;]+", b.get("tickers", "") if isinstance(b.get("tickers"), str) else " ".join(b.get("tickers", []))):
        t = t.strip().upper()
        if t and t not in tickers:
            tickers.append(t)
    if not tickers:
        raise ValueError("Enter at least one asset")
    if len(tickers) > 30:
        raise ValueError("30 assets at most")
    nombre = b.get("estrategia", "tendencia")
    if nombre not in E.CATALOGO:
        raise ValueError("Unknown strategy")
    clase = E.CATALOGO[nombre]
    params = {}
    for k, defecto in clase.parametros.items():
        v = (b.get("parametros") or {}).get(k, defecto)
        params[k] = (v in (True, "true", "1", 1)) if isinstance(defecto, bool) else type(defecto)(v)
    frec = b.get("frecuencia", "semanal")
    if frec not in FRECUENCIAS:
        raise ValueError("Invalid frequency")
    perfil = b.get("costes", "minorista")
    if perfil not in PERFILES:
        raise ValueError("Invalid cost profile")
    rep = b.get("reparto") or {}
    metodo = rep.get("metodo", "estrategia") if isinstance(rep, dict) else str(rep)
    if metodo not in METODOS:
        raise ValueError("Invalid weighting")
    reparto = {"metodo": metodo, "ventana": int((rep if isinstance(rep, dict) else {}).get("ventana", 126)),
               "peso_max": float((rep if isinstance(rep, dict) else {}).get("peso_max", 1.0))}
    vc = b.get("vol_cartera") or {}
    vol_cartera = {"vol_objetivo": float(vc.get("vol_objetivo") or 0)} if vc else {}
    reglas = Reglas.de({k: v for k, v in (b.get("reglas") or {}).items() if v not in (None, "")})
    for k, v in reglas.dict().items():
        if v < 0 or v > 5:
            raise ValueError("Rule out of range: " + k)
    capital = float(b.get("capital") or 100_000)
    if not 1_000 <= capital <= 1e11:
        raise ValueError("Capital must be between 1,000 and 100 billion")
    return {"tickers": tickers, "estrategia": nombre, "parametros": params, "frecuencia": frec,
            "costes": perfil, "desde": b.get("desde") or None, "reparto": reparto, "vol_cartera": vol_cartera,
            "reglas": reglas.dict(), "capital": capital, "robustez": b.get("robustez", True) is not False}


def _panel(cfg):
    errores, ok = [], []
    for t in cfg["tickers"]:
        try:
            Estado.proveedor().velas(t)
            ok.append(t)
        except Exception:
            errores.append(t)
    if errores:
        raise ValueError("No data for " + ", ".join(errores))
    return cargar_panel(Estado.proveedor(), ok)


def mensual(fechas, capital):
    """Rentabilidad de cada mes: {año: [12 valores o None]}."""
    fin = {}
    for f, v in zip(fechas, capital):
        fin[f[:7]] = v
    meses = sorted(fin)
    out = {}
    for i in range(1, len(meses)):
        a, m = meses[i][:4], int(meses[i][5:7])
        out.setdefault(a, [None] * 12)[m - 1] = fin[meses[i]] / fin[meses[i - 1]] - 1
    return out


def _envolver(cfg):
    def f(e):
        return construir({"estrategia": e.nombre, "parametros": e.p, "reparto": cfg["reparto"], "vol_cartera": cfg["vol_cartera"]})
    return f


def _robustez(panel, clase, cfg, inicio, kw, r_estrategia, ppa_cal):
    """Mapa de parámetros, PBO, CPCV y bootstrap. Todo sobre la rejilla amplia de la estrategia."""
    out = {"bootstrap": RB.bootstrap(r_estrategia, n=1000, ppa=ppa_cal)}
    esp = dict(clase.exploracion)
    if not esp:
        return out
    fijos = {k: v for k, v in cfg["parametros"].items() if k not in esp}
    b = barrido(panel, clase, esp, fijos=fijos, frecuencia=cfg["frecuencia"], costes=kw["costes"], inicio=inicio,
                envolver=_envolver(cfg))
    R = b["R"][:, b["inicio"]:].T
    meseta, ratio = RB.meseta(b["combos"], b["sharpe"])
    tuyo = {k: cfg["parametros"][k] for k in esp}
    claves = list(esp)
    out["mapa"] = {"ejes": {k: esp[k] for k in claves}, "claves": claves, "combos": b["combos"],
                   "sharpe": b["sharpe"], "cagr": b["cagr"], "caida_maxima": b["caida_maxima"], "meseta": meseta,
                   "ratio_meseta": ratio, "tuyo": tuyo if tuyo in b["combos"] else None,
                   "mejor": b["combos"][int(np.argmax(b["sharpe"]))]}
    if len(b["combos"]) >= 4 and R.shape[0] >= 16 * 20:
        p = RB.pbo(R, 16, b["ppa"])
        out["pbo"] = {k: p[k] for k in ("pbo", "particiones", "bloques", "degradacion", "prob_perdida")}
        out["pbo"]["pares"] = p["pares"][:: max(1, len(p["pares"]) // 600)]
        out["pbo"]["logits"] = np.histogram(p["logits"], bins=24, range=(-4, 4))[0]
        c = RB.cpcv(R, 6, 2, ppa=b["ppa"])
        out["cpcv"] = {k: c[k] for k in ("sharpe", "sharpe_mediano", "sharpe_min", "sharpe_max", "particiones")}
        out["cpcv"]["elegidas"] = [b["combos"][k] for k in c["elegidas"]]
    return out


def ejecutar_backtest(b):
    cfg = _config(b)
    panel = _panel(cfg)
    ppa = 365 if any(motor.clase_de(t) == "cripto" for t in panel.tickers) else 252
    inicio = 1
    if cfg["desde"]:
        inicio = next((i for i, f in enumerate(panel.fechas) if f >= cfg["desde"]), panel.T - 1)
    inicio = max(inicio, 1)
    if panel.T - inicio < ppa:
        raise ValueError("At least one year of history is needed after the start date")
    costes = ModeloCostes(PERFILES[cfg["costes"]])
    clase = E.CATALOGO[cfg["estrategia"]]
    envolver = _envolver(cfg)
    est = envolver(clase(**cfg["parametros"]))
    reglas = Reglas.de(cfg["reglas"])
    kw = {"costes": costes, "frecuencia": cfg["frecuencia"], "umbral": 0.01}
    res = backtest(panel, est, capital=cfg["capital"], inicio=inicio, reglas=reglas, **kw)
    ref = backtest(panel, E.CompraMantener(), capital=cfg["capital"], inicio=inicio, costes=costes, frecuencia="mensual", umbral=0.01)
    m, mr = res.metricas(), ref.metricas()
    ppa_cal = m["periodos_por_anio"]
    m.update(riesgo(res.rendimientos(), ppa_cal, ref.rendimientos()))
    mr.update(riesgo(ref.rendimientos(), ppa_cal))

    # Gemelo fuera de muestra: walk-forward sobre la rejilla de la estrategia, resto de parámetros los tuyos.
    wf = None
    rej = {k: v for k, v in clase.rejilla.items()}
    fijos = {k: v for k, v in cfg["parametros"].items() if k not in rej}
    entreno, prueba = 3 * ppa, ppa // 2
    if rej and panel.T - inicio > entreno + prueba:
        w = walk_forward(panel, clase, rej, entreno=entreno, prueba=prueba, fijos=fijos, desde_fila=inicio,
                         envolver=envolver, capital=cfg["capital"], reglas=reglas, **kw)
        k0 = panel.fechas.index(w["fechas"][0])
        mismo = backtest(panel, est, capital=cfg["capital"], inicio=k0, reglas=reglas, **kw)
        wf = {"fechas": w["fechas"], "capital": w["capital"], "metricas": w["metricas"], "tramos": w["tramos"],
              "tus_parametros": mismo.metricas(), "entreno_anios": 3, "prueba_meses": 6}

    rob = _robustez(panel, clase, cfg, inicio, kw, res.rendimientos(), ppa_cal) if cfg["robustez"] else None
    dd = caidas(res.capital)
    ops = [{"fecha": f, "ticker": t, "cantidad": q, "precio": p, "comision": c} for f, t, q, p, c in res.operaciones[-80:]][::-1]
    return limpio({
        "config": cfg, "descripcion": clase.descripcion, "estrategia_completa": repr(est), "fechas": res.fechas,
        "capital": res.capital, "referencia": ref.capital, "caida": dd, "metricas": m, "metricas_ref": mr,
        "walk_forward": wf, "robustez": rob, "salidas": [list(x) for x in res.salidas[-40:]][::-1],
        "financiacion": res.financiacion,
        "mensual": mensual(res.fechas, res.capital), "pesos_finales": dict(zip(panel.tickers, res.pesos[-1])),
        "operaciones": ops, "n_operaciones": len(res.operaciones), "costes_totales": res.costes,
        "nombres": {t: panel.info[t]["nombre"] for t in panel.tickers},
    })


def ejecutar_factor(b):
    cfg = _config({**b, "estrategia": "compra_mantener"})
    f = b.get("factor", "momento_12_1")
    if f not in FA.FACTORES:
        raise ValueError("Unknown factor")
    if len(cfg["tickers"]) < 4:
        raise ValueError("A factor compares assets with each other: enter at least 4")
    panel = _panel(cfg)
    desde = 0
    if cfg["desde"]:
        desde = next((i for i, x in enumerate(panel.fechas) if x >= cfg["desde"]), 0)
    a = FA.analizar(panel, FA.FACTORES[f][2](panel), desde=desde)
    for h in a["horizontes"].values():  # serie de IC: media móvil de 63 para dibujarla
        ic = np.array(h.pop("ic"))
        fe = h.pop("ic_fechas")
        if len(ic) > 63:
            mm = np.convolve(ic, np.ones(63) / 63, "valid")
            k = max(1, len(mm) // 600)
            h["ic_movil"] = {"fechas": fe[62:][::k], "valores": mm[::k]}
    k = max(1, len(a["largo_corto"]) // 700)
    a["largo_corto"] = {"fechas": panel.fechas[::k], "valores": a["largo_corto"][::k]}
    a["factor"] = {"clave": f, "nombre": FA.FACTORES[f][0], "descripcion": FA.FACTORES[f][1]}
    a["tickers"] = panel.tickers
    return limpio(a)


# ------------------------------------------------------------------ paper
def _ruta_paper(id_):
    if not re.fullmatch(r"[a-z0-9\-]{1,60}", id_ or ""):
        raise ValueError("invalid account")
    return os.path.join(Estado.datos, "paper", id_ + ".json")


def _resumen_cuenta(id_, c):
    d = c.d
    cur = d["curva"]
    return {"id": id_, "nombre": d.get("nombre", id_), "estrategia": d["estrategia"], "parametros": d["parametros"],
            "tickers": d["tickers"], "frecuencia": d["frecuencia"], "capital_inicial": d["capital_inicial"],
            "capital": cur[-1][1], "rentabilidad": cur[-1][1] / d["capital_inicial"] - 1, "desde": cur[0][0],
            "ultima_fecha": d["ultima_fecha"], "operaciones": len(d["operaciones"]), "repeticion": d.get("repeticion"),
            "spark": [v for _, v in cur[-90:]]}


def paper_lista():
    carpeta = os.path.join(Estado.datos, "paper")
    os.makedirs(carpeta, exist_ok=True)
    out = []
    for f in sorted(os.listdir(carpeta)):
        if f.endswith(".json"):
            out.append(_resumen_cuenta(f[:-5], CuentaPaper.abrir(os.path.join(carpeta, f))))
    return limpio({"cuentas": sorted(out, key=lambda x: x["desde"])})


def paper_crear(b):
    cfg = _config(b)
    nombre = (b.get("nombre") or "").strip() or f"{cfg['estrategia']} {' '.join(cfg['tickers'][:3])}"
    id_ = re.sub(r"[^a-z0-9]+", "-", nombre.lower()).strip("-")[:40] or "cuenta"
    ruta, n = _ruta_paper(id_), 2
    while os.path.exists(ruta):
        ruta = _ruta_paper(f"{id_}-{n}")
        n += 1
    panel = _panel(cfg)
    est = _envolver(cfg)(E.CATALOGO[cfg["estrategia"]](**cfg["parametros"]))
    capital = cfg["capital"]
    corte = panel.T
    repeticion = None
    if b.get("empezar"):  # repetición: arranca en una fecha pasada y avanza con los datos ya conocidos
        corte = next((i for i, f in enumerate(panel.fechas) if f > b["empezar"]), panel.T)
        repeticion = panel.fechas[corte - 1]
    c = CuentaPaper.crear(ruta, est, cfg["tickers"], panel.recortar(corte), capital=capital,
                          frecuencia=cfg["frecuencia"], costes=PERFILES[cfg["costes"]], reglas=cfg["reglas"])
    c.d["nombre"], c.d["repeticion"], c.d["perfil_costes"] = nombre, repeticion, cfg["costes"]
    c.guardar()
    c.avanzar(panel)
    return {"id": os.path.basename(ruta)[:-5]}


def paper_avanzar():
    carpeta = os.path.join(Estado.datos, "paper")
    hechas = {}
    for f in sorted(os.listdir(carpeta)):
        if f.endswith(".json"):
            c = CuentaPaper.abrir(os.path.join(carpeta, f))
            hechas[f[:-5]] = c.avanzar(proveedor=Estado.proveedor())
    return {"velas_nuevas": hechas}


def paper_detalle(id_):
    c = CuentaPaper.abrir(_ruta_paper(id_))
    d = c.d
    precios = {}
    for t in d["tickers"]:
        v = Estado.proveedor().velas(t)
        precios[t] = (v["c"][-1], v.get("nombre", t))
    cap = d["curva"][-1][1]
    pos = []
    for t, u in d["unidades"].items():
        if abs(u) > 1e-12:
            p, n = precios[t]
            pos.append({"ticker": t, "nombre": n, "unidades": u, "precio": p, "valor": u * p, "peso": u * p / cap})
    ops = [{"fecha": f, "ticker": t, "cantidad": q, "precio": p, "comision": cm} for f, t, q, p, cm in d["operaciones"][-60:]][::-1]
    return limpio({**_resumen_cuenta(id_, c), "curva": d["curva"], "posiciones": sorted(pos, key=lambda x: -abs(x["valor"])),
                   "efectivo": d["efectivo"], "operaciones_recientes": ops, "costes": d["costes_acumulados"],
                   "perfil_costes": d.get("perfil_costes", "minorista")})


def paper_borrar(id_):
    os.remove(_ruta_paper(id_))
    return {}


# ------------------------------------------------------------------ servidor
class Manejador(BaseHTTPRequestHandler):
    server_version = "Cuanta/" + VERSION

    def log_message(self, fmt, *args):
        if os.environ.get("CUANTA_LOG"):
            sys.stderr.write("%s\n" % (fmt % args))

    def _enviar(self, codigo, cuerpo, tipo="application/json; charset=utf-8"):
        if isinstance(cuerpo, (dict, list)):
            cuerpo = json.dumps(cuerpo, ensure_ascii=False, allow_nan=False, default=str).encode()
        elif isinstance(cuerpo, str):
            cuerpo = cuerpo.encode()
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(cuerpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:")
        self.end_headers()
        self.wfile.write(cuerpo)

    def _cuerpo(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1024 * 1024:
            raise ValueError("request too large")
        return json.loads((self.rfile.read(n) if n else b"{}").decode("utf-8"))

    def _autorizado(self):
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost") and secrets.compare_digest(self.headers.get("X-Cuanta-Token") or "", Estado.token)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path.startswith("/api/"):
                if not self._autorizado():
                    return self._enviar(403, {"error": "unauthorized"})
                if u.path == "/api/catalogo":
                    return self._enviar(200, limpio(catalogo()))
                if u.path == "/api/terminal":
                    return self._enviar(200, terminal(q.get("ticker", [""])[0], q.get("intervalo", ["1d"])[0], q.get("forzar") == ["1"]))
                if u.path == "/api/vigilancia":
                    return self._enviar(200, vigilancia())
                if u.path == "/api/paper":
                    return self._enviar(200, paper_lista())
                if u.path.startswith("/api/paper/"):
                    return self._enviar(200, paper_detalle(u.path.rsplit("/", 1)[1]))
                return self._enviar(404, {"error": "not found"})
            ruta = "index.html" if u.path in ("/", "") else u.path.lstrip("/")
            real = os.path.realpath(os.path.join(WEB, ruta))
            if not real.startswith(os.path.realpath(WEB) + os.sep) or not os.path.isfile(real):
                return self._enviar(404, "not found", "text/plain")
            datos = open(real, "rb").read()
            if ruta == "index.html":
                datos = datos.replace(b"__TOKEN__", Estado.token.encode())
            return self._enviar(200, datos, TIPOS.get(os.path.splitext(real)[1], "application/octet-stream"))
        except ValueError as e:
            return self._enviar(400, {"error": str(e)})
        except Exception as e:
            traceback.print_exc()
            return self._enviar(500, {"error": str(e)})

    def do_POST(self):
        if not self._autorizado():
            return self._enviar(403, {"error": "unauthorized"})
        try:
            b = self._cuerpo()
            p = urlparse(self.path).path
            if p == "/api/backtest":
                return self._enviar(200, ejecutar_backtest(b))
            if p == "/api/factores":
                return self._enviar(200, ejecutar_factor(b))
            if p == "/api/vigilancia":
                return self._enviar(200, vigilancia(b))
            if p == "/api/paper/crear":
                with Estado.lock:
                    return self._enviar(200, paper_crear(b))
            if p == "/api/paper/avanzar":
                with Estado.lock:
                    return self._enviar(200, paper_avanzar())
            if p == "/api/paper/borrar":
                with Estado.lock:
                    return self._enviar(200, paper_borrar(b.get("id")))
            return self._enviar(404, {"error": "not found"})
        except (KeyError, ValueError, TypeError) as e:
            return self._enviar(400, {"error": str(e) or "invalid data"})
        except Exception as e:
            traceback.print_exc()
            return self._enviar(500, {"error": str(e)})


def main(argv=None):
    ap = argparse.ArgumentParser(description="Cuanta: quantitative research, backtesting and paper trading")
    ap.add_argument("--datos", default=os.environ.get("CUANTA_DATOS", os.path.join(os.path.dirname(AQUI), "datos")))
    ap.add_argument("--puerto", type=int, default=0)
    ap.add_argument("--sin-abrir", action="store_true")
    a = ap.parse_args(argv)
    Estado.datos = os.path.expanduser(a.datos)
    os.makedirs(os.path.join(Estado.datos, "paper"), exist_ok=True)
    Estado.token = secrets.token_urlsafe(24)
    srv = ThreadingHTTPServer(("127.0.0.1", a.puerto), Manejador)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"Cuanta {VERSION} at {url}  (data: {Estado.datos})", flush=True)
    if not a.sin_abrir:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
