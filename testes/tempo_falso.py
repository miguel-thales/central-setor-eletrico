"""Campos meteorológicos desenhados à mão, em que se sabe que sistema há e onde. Tudo em sinotica.BRUTA, do sul para o norte, em m/s, m, °C, %, hPa e hPa por hora."""
import numpy as np

from central import sinotica

_lat, _lon = (np.arange(n) * d + a for a, d, n in (sinotica.BRUTA[:3], sinotica.BRUTA[3:]))
LAT, LON = np.meshgrid(_lat, _lon - 360, indexing="ij")
# Sem sistema nenhum: vento fraco de oeste em altitude, o resto igual em todo lugar e o chão baixo.
CALMO = {"u250": 8, "v250": 0, "z500": 5880, "u850": 0, "v850": 0, "t850": 18, "rh850": 60, "msl": 1013, "sp": 1000, "w500": 0}


def dia(**troca) -> dict:
    """Um instante calmo, menos no que `troca` diz."""
    return {n: np.broadcast_to(np.asarray(troca.get(n, v), float), LAT.shape) for n, v in CALMO.items()}


def volta(lon: float, lat: float, ms: float, raio: float = 5.0) -> tuple[np.ndarray, np.ndarray]:
    """Vento que gira em volta de um ponto, mais forte a `raio` graus dele: positivo, no sentido anti-horário, o da alta aqui no Sul; negativo, no horário."""
    x, y = (LON - lon) * np.cos(np.radians(LAT)), LAT - lat
    f = ms / raio * np.exp(0.5 * (1 - (x**2 + y**2) / raio**2))
    return -y * f, x * f


def monte(lon: float, lat: float, altura: float, raio: float = 4.0) -> np.ndarray:
    return altura * np.exp(-((((LON - lon) * np.cos(np.radians(LAT))) ** 2 + (LAT - lat) ** 2) / raio**2))


def faixa(a, de: float, ate: float, borda: float = 3.0) -> np.ndarray:
    """1 entre os dois limites e 0 fora, com a borda macia."""
    return 1 / (1 + np.exp(-(a - de) / borda * 4)) / (1 + np.exp((a - ate) / borda * 4))


def frente(v: float = 5, giro: float = 1, lat: float = -30, oeste: float = -58, leste: float = -20, quente: float = 14) -> dict:
    """Ar quente ao norte e frio ao sul de uma linha de oeste para leste. `v`: o vento de sul, que leva o frio; `giro`: 1 se ele gira no sentido do ciclone ao longo dela."""
    y, onde = np.tanh((LAT - lat) / 1.5), faixa(LON, oeste, leste)
    return {"t850": 12 + quente / 2 * y * onde, "u850": 7 * giro * y * onde, "v850": v * onde}


def banda(de=(-66, -9), ate=(-28, -28), mm: float = 20, largura: float = 2.5) -> np.ndarray:
    """Chuva em volta da linha entre dois pontos, em sinotica.GRADE."""
    s = sinotica
    y = de[1] + (s.LON - de[0]) * (ate[1] - de[1]) / (ate[0] - de[0])
    return mm * np.exp(-(((s.LAT - y) / largura) ** 2)) * ((s.LON >= de[0]) & (s.LON <= ate[0]))
