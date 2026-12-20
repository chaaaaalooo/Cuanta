"""Clase de activo y costes de operar: comisión y deslizamiento por clase, sobreescribibles."""


def clase_de(ticker):
    t = ticker.upper()
    if t.endswith("=F"):
        return "futuro"
    if t.endswith("=X"):
        return "divisa"
    if t.startswith("^"):
        return "indice"
    if any(t.endswith(s) for s in ("-USD", "-EUR", "-USDT", "-USDC", "-BTC")):
        return "cripto"
    return "accion"


# Puntos básicos sobre el nocional (1 pb = 0,01 %). Conservadores para un minorista.
DEFECTO = {
    "accion": {"comision_pb": 5.0, "deslizamiento_pb": 5.0, "minimo": 0.0},
    "cripto": {"comision_pb": 10.0, "deslizamiento_pb": 10.0, "minimo": 0.0},
    "futuro": {"comision_pb": 1.0, "deslizamiento_pb": 2.0, "minimo": 0.0},
    "divisa": {"comision_pb": 0.5, "deslizamiento_pb": 1.0, "minimo": 0.0},
    "indice": {"comision_pb": 1.0, "deslizamiento_pb": 2.0, "minimo": 0.0},
}


class ModeloCostes:
    """costes = ModeloCostes({"cripto": {"comision_pb": 25}, "AAPL": {"minimo": 1}})

    Las claves pueden ser una clase de activo o un ticker concreto (el ticker manda).
    """

    def __init__(self, ajustes=None):
        self.ajustes = ajustes or {}

    def de(self, ticker):
        c = dict(DEFECTO[clase_de(ticker)])
        c.update(self.ajustes.get(clase_de(ticker), {}))
        c.update(self.ajustes.get(ticker.upper(), {}))
        return c

    def precio(self, ticker, precio, cantidad):
        """Precio de ejecución: peor que el de mercado en el sentido de la orden."""
        d = self.de(ticker)["deslizamiento_pb"] / 1e4
        return precio * (1 + d) if cantidad > 0 else precio * (1 - d)

    def comision(self, ticker, nocional):
        c = self.de(ticker)
        return max(abs(nocional) * c["comision_pb"] / 1e4, c["minimo"]) if nocional else 0.0


SIN_COSTES = ModeloCostes({k: {"comision_pb": 0.0, "deslizamiento_pb": 0.0, "minimo": 0.0} for k in DEFECTO})
