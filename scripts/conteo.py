"""
Lee el conteo OFICIAL de comentarios (votos) de cada tribu y lo agrega a datos/historial.csv.
Lo corre GitHub Actions cada ~5 minutos.

Con la sesion de la cuenta secundaria (secretos IG_*) lee el mismo numero que ve una
persona logueada (fuente "sesion"). Si la sesion falla, lee sin iniciar sesion (fuente
"nube", ~1.500-2.000 votos menos). El grafico por hora nunca resta lecturas de fuentes distintas.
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


def leer(L):
    return {k: instaloader.Post.from_shortcode(L.context, sc).comments for k, sc in POSTS.items()}


votos, fuente = None, None
sid = os.environ.get("IG_SESSIONID", "").strip()
# Si la sesion falla una vez, no se vuelve a intentar en toda la corrida (no insistir con la cuenta).
SIN_SESION = os.environ.get("GC27_SIN_SESION", "/tmp/gc27_sin_sesion")
if sid and not os.path.exists(SIN_SESION):
    try:
        L = instaloader.Instaloader(quiet=True, max_connection_attempts=2)
        L.load_session(os.environ.get("IG_USER", "cuenta"), {
            "sessionid": sid,
            "csrftoken": os.environ.get("IG_CSRFTOKEN", "").strip(),
            "ds_user_id": sid.split("%3A")[0].split(":")[0],
        })
        votos, fuente = leer(L), "sesion"
    except Exception as e:
        print(f"Sesion fallo ({type(e).__name__}: {e}); leo sin sesion el resto de la corrida")
        open(SIN_SESION, "w").close()

if votos is None:
    try:
        votos, fuente = leer(instaloader.Instaloader(quiet=True, max_connection_attempts=3)), "nube"
    except Exception as e:
        sys.exit(f"No se pudo leer: {type(e).__name__}: {e}")

hora = datetime.now(ZoneInfo("America/Santiago")).isoformat(timespec="minutes")
os.makedirs(os.path.dirname(SALIDA), exist_ok=True)
nuevo = not os.path.exists(SALIDA)
with open(SALIDA, "a", encoding="utf-8", newline="") as f:
    w = csv.writer(f)
    if nuevo:
        w.writerow(["hora", "benjamin", "juda", "fuente"])
    w.writerow([hora, votos["benjamin"], votos["juda"], fuente])
print(hora, fuente, votos)
