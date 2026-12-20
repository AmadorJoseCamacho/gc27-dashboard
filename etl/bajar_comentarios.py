"""
Baja los comentarios (y respuestas) de los posts de GC27 con Instaloader.

Uso:
    python bajar_comentarios.py [post] [--minutos N]

- Recorre las paginas en un bucle propio y guarda el cursor en retomar_<post>.json
  despues de cada pagina: si se corta, la proxima corrida sigue desde ahi.
- Cuando ya recorrio todo el post, cada corrida revisa solo las paginas mas nuevas
  y para cuando encuentra 3 paginas seguidas sin nada nuevo.
- --minutos N: para solo, con el cursor guardado, despues de N minutos (para GitHub Actions).
"""
import csv
import glob
import json
import os
import sys
import time
from datetime import datetime, timezone

import instaloader
from instaloader import Post

import sesion

POSTS = {"benjamin": "Dg8ZerOG-Tf", "juda": "Dg8ZReLmz_h"}
CARPETA = sesion.DATOS
COLUMNAS = ["post", "comment_id", "parent_id", "username", "user_id",
            "created_at_utc", "likes", "text"]


def ids_ya_bajados():
    vistos = set()
    for ruta in glob.glob(os.path.join(CARPETA, "comentarios*.csv")):
        with open(ruta, encoding="utf-8", newline="") as f:
            for fila in csv.DictReader(f):
                vistos.add(fila["comment_id"])
    return vistos


def fila(post, nodo, parent_id=""):
    u = nodo.get("user") or {}
    return {
        "post": post,
        "comment_id": str(nodo["pk"]),
        "parent_id": parent_id,
        "username": u.get("username", ""),
        "user_id": str(u.get("pk") or u.get("pk_id") or u.get("id") or ""),
        "created_at_utc": datetime.fromtimestamp(nodo["created_at"], timezone.utc)
                                  .replace(tzinfo=None).isoformat(),
        "likes": nodo.get("comment_like_count", ""),
        "text": (nodo.get("text") or "").replace("\r", " ").replace("\n", " "),
    }


def ruta_cursor(nombre):
    return os.path.join(CARPETA, f"retomar_{nombre}.json")


def leer_cursor(nombre):
    try:
        with open(ruta_cursor(nombre), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def guardar_cursor(nombre, datos):
    tmp = ruta_cursor(nombre) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f)
    os.replace(tmp, ruta_cursor(nombre))


def recorrer(ctx, w, f, vistos, nombre, shortcode, limite):
    cur = leer_cursor(nombre)
    post = Post.from_shortcode(ctx, shortcode)
    url = f"api/v1/media/{post.mediaid}/comments/"
    refresco = bool(cur.get("terminado"))
    min_id = None if refresco else cur.get("min_id")
    paginas, hilos = cur.get("paginas", 0), cur.get("hilos", 0)
    print(f"\n== {nombre}: {post.comments:,} comentarios segun Instagram | "
          + ("buscando comentarios nuevos" if refresco else f"retomando en la pagina {paginas:,}") + " ==")
    antes, vacias, pag_corrida = len(vistos), 0, 0

    while True:
        if limite and time.time() > limite:
            print(f"  {nombre}: tiempo de esta corrida agotado; sigue en la proxima.")
            return False
        params = {"can_support_threading": "true", "permalink_enabled": "false"}
        if min_id:
            params["min_id"] = min_id
        data = ctx.get_iphone_json(url, params)

        nuevos_pag = 0
        for nodo in data.get("comments", []):
            pk = str(nodo["pk"])
            ya_estaba = pk in vistos
            if not ya_estaba:
                w.writerow(fila(nombre, nodo))
                vistos.add(pk)
                nuevos_pag += 1
            hijos = nodo.get("child_comment_count", 0)
            previas = nodo.get("preview_child_comments", []) or []
            if hijos and len(previas) < hijos and not ya_estaba:
                resp = ctx.get_iphone_json(f"api/v1/media/{post.mediaid}/comments/{pk}/child_comments/", {"max_id": ""})
                previas = resp.get("child_comments", [])
            for r in previas:
                if str(r["pk"]) not in vistos:
                    w.writerow(fila(nombre, r, parent_id=pk))
                    vistos.add(str(r["pk"]))
                    nuevos_pag += 1
            if not refresco:
                hilos += 1
        f.flush()
        pag_corrida += 1
        min_id = data.get("next_min_id")

        if refresco:
            vacias = vacias + 1 if nuevos_pag == 0 else 0
            if vacias >= 3 or not min_id:
                print(f"  {nombre}: {len(vistos) - antes:,} comentarios nuevos ({pag_corrida} paginas revisadas).")
                return True
        else:
            paginas += 1
            guardar_cursor(nombre, {"min_id": min_id, "paginas": paginas, "hilos": hilos, "terminado": not min_id})
            if paginas % 15 == 0:
                print(f"  {nombre}: pagina {paginas:,} | {hilos:,} hilos | {len(vistos) - antes:,} nuevos en esta corrida")
            if not min_id:
                print(f"  {nombre}: recorrido completo.")
                return True


def muestra(paginas, pausa=10):
    """Muestra horaria: las `paginas` mas recientes de cada tribu, con pausa entre consultas.
    No toca el cursor del recorrido completo. Se detiene al primer aviso de Instagram."""
    L = sesion.suave()
    ctx = L.context
    vistos = ids_ya_bajados()
    print(f"Comentarios ya bajados: {len(vistos):,} | muestra de {paginas} paginas por tribu")
    for nombre, sc in POSTS.items():
        salida = os.path.join(CARPETA, f"comentarios_{nombre}.csv")
        nuevo = not os.path.exists(salida)
        antes = len(vistos)
        with open(salida, "a", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNAS)
            if nuevo:
                w.writeheader()
            try:
                post = Post.from_shortcode(ctx, sc)
                url = f"api/v1/media/{post.mediaid}/comments/"
                min_id = None
                for _ in range(paginas):
                    time.sleep(pausa)
                    params = {"can_support_threading": "true", "permalink_enabled": "false"}
                    if min_id:
                        params["min_id"] = min_id
                    data = ctx.get_iphone_json(url, params)
                    for nodo in data.get("comments", []):
                        pk = str(nodo["pk"])
                        if pk not in vistos:
                            w.writerow(fila(nombre, nodo))
                            vistos.add(pk)
                        for r in nodo.get("preview_child_comments", []) or []:
                            if str(r["pk"]) not in vistos:
                                w.writerow(fila(nombre, r, parent_id=pk))
                                vistos.add(str(r["pk"]))
                    f.flush()
                    min_id = data.get("next_min_id")
                    if not min_id:
                        break
            except Exception as e:
                print(f"  {nombre}: Instagram freno la muestra ({type(e).__name__}: {e}); se detiene hasta la proxima hora")
                print(f"  {nombre}: {len(vistos) - antes:,} comentarios nuevos")
                return
        print(f"  {nombre}: {len(vistos) - antes:,} comentarios nuevos")
    print(f"Total: {len(vistos):,} comentarios.")


def main():
    if "--muestra" in sys.argv:
        return muestra(int(sys.argv[sys.argv.index("--muestra") + 1]))
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    minutos = float(sys.argv[sys.argv.index("--minutos") + 1]) if "--minutos" in sys.argv else None
    if minutos:
        args = [a for a in args if a != sys.argv[sys.argv.index("--minutos") + 1]]
    posts = {a: POSTS[a] for a in args if a in POSTS} or POSTS
    limite = time.time() + minutos * 60 if minutos else None

    L = sesion.cargar(instaloader.Instaloader(quiet=False, max_connection_attempts=10))
    vistos = ids_ya_bajados()
    print(f"Comentarios ya bajados: {len(vistos):,}")
    for nombre, sc in posts.items():
        salida = os.path.join(CARPETA, f"comentarios_{nombre}.csv")
        nuevo = not os.path.exists(salida)
        with open(salida, "a", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=COLUMNAS)
            if nuevo:
                w.writeheader()
            recorrer(L.context, w, f, vistos, nombre, sc, limite)
    print(f"\nTotal: {len(vistos):,} comentarios.")


if __name__ == "__main__":
    main()
