"""Sesion de Instagram y carpeta de datos, iguales en el PC y en GitHub Actions.

En la nube la sesion viene de secretos de GitHub (IG_USER, IG_SESSIONID, IG_CSRFTOKEN);
en el PC, del archivo de sesion de Instaloader.
"""
import os

import instaloader

AQUI = os.path.dirname(os.path.abspath(__file__))
DATOS = os.environ.get("GC27_DATOS") or AQUI          # comentarios*.csv, perfiles.csv, retomar_*.json
REALES = os.path.join(AQUI, "reales.txt")             # cuentas que confirmaste como reales
USUARIO = os.environ.get("IG_USER") or "acajose_09"


class Frenado(Exception):
    """Instagram pidio esperar: se corta la corrida en vez de insistir."""


class SinEspera(instaloader.RateController):
    def sleep(self, secs):
        raise Frenado(f"Instagram pide esperar {secs:.0f}s")


def suave() -> instaloader.Instaloader:
    """Instaloader con sesion que se detiene al primer aviso de Instagram (no espera ni reintenta)."""
    L = instaloader.Instaloader(quiet=True, max_connection_attempts=1,
                                rate_controller=lambda ctx: SinEspera(ctx))
    return cargar(L)


def cargar(L: instaloader.Instaloader, usuario: str = None) -> instaloader.Instaloader:
    sid = os.environ.get("IG_SESSIONID", "").strip()
    if sid:
        uid = sid.split("%3A")[0].split(":")[0]
        L.load_session(os.environ.get("IG_USER", "cuenta"),
                       {"sessionid": sid, "csrftoken": os.environ.get("IG_CSRFTOKEN", "").strip(), "ds_user_id": uid})
    else:
        L.load_session_from_file(usuario or USUARIO)
    return L
