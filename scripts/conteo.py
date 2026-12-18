"""
Lee el conteo OFICIAL de comentarios (votos) de cada tribu, SIN iniciar sesion,
y lo agrega a datos/historial.csv. Lo corre GitHub Actions cada ~5 minutos.
"""
import csv
import os
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

import instaloader

POSTS = {"benjamin": "Dg8ZerOG-Tf", "juda": "Dg8ZReLmz_h"}
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SALIDA = os.path.join(RAIZ, "datos", "historial.csv")

L = instaloader.Instaloader(quiet=True, max_connection_attempts=3)
votos = {}
for k, sc in POSTS.items():
    try:
        votos[k] = instaloader.Post.from_shortcode(L.context, sc).comments
    except Exception as e:
        sys.exit(f"No se pudo leer {k}: {type(e).__name__}: {e}")

hora = datetime.now(ZoneInfo("America/Santiago")).isoformat(timespec="minutes")
os.makedirs(os.path.dirname(SALIDA), exist_ok=True)
nuevo = not os.path.exists(SALIDA)
with open(SALIDA, "a", encoding="utf-8", newline="") as f:
    w = csv.writer(f)
    if nuevo:
        w.writerow(["hora", "benjamin", "juda", "fuente"])
    w.writerow([hora, votos["benjamin"], votos["juda"], "nube"])
print(hora, votos)
