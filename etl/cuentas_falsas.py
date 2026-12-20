"""
Detecta CUENTAS FALSAS entre los que comentaron (criterio por perfil, no por cuanto comentan).

  FALSA      = la cuenta ya no existe, o tiene <10 seguidores Y <10 seguidos Y 0 posts
  SOSPECHOSA = cumple 2 de esos 3
  real       = el resto

Uso:
    python cuentas_falsas.py acajose_09

Revisa el perfil de TODOS los usuarios que aparecen en comentarios*.csv.
Guarda cada perfil revisado en perfiles.csv (no los vuelve a pedir la proxima vez).
Salidas: cuentas.csv (una fila por usuario) y resumen_falsas.txt
"""
import csv
import glob
import os
import re
import sys
import time

import pandas as pd

import sesion

CARPETA = sesion.DATOS
CACHE = os.path.join(CARPETA, "perfiles.csv")
COLS_CACHE = ["username", "seguidores", "seguidos", "posts", "privada", "existe", "revisado"]


def cargar_comentarios():
    archivos = glob.glob(os.path.join(CARPETA, "comentarios*.csv"))
    df = pd.concat([pd.read_csv(a, dtype=str) for a in archivos]).drop_duplicates("comment_id")
    df["created_at_utc"] = pd.to_datetime(df["created_at_utc"])
    return df


REALES = sesion.REALES


def reales_confirmadas():
    """Cuentas que el usuario confirmo como personas reales (una por linea en reales.txt)."""
    if not os.path.exists(REALES):
        return set()
    with open(REALES, encoding="utf-8") as f:
        return {l.strip().lstrip("@").lower() for l in f if l.strip() and not l.startswith("#")}


def ids_por_usuario():
    df = cargar_comentarios()
    return df.dropna(subset=["user_id"]).drop_duplicates("username").set_index("username")["user_id"].to_dict()


def revisar_suave(maximo=10, pausa=10):
    """Revisa hasta `maximo` perfiles nuevos (los mas recientes primero), con pausa,
    y se detiene al primer aviso de Instagram."""
    import instaloader
    hechos = set(pd.read_csv(CACHE, dtype=str)["username"]) if os.path.exists(CACHE) else set()
    faltan = [u for u in cargar_comentarios()["username"].unique().tolist()[::-1] if u not in hechos][:maximo]
    print(f"Perfiles ya revisados: {len(hechos)} | se revisan ahora: {len(faltan)}")
    if not faltan:
        return
    ctx = sesion.suave().context
    ids = ids_por_usuario()
    with open(CACHE, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS_CACHE)
        for u in faltan:
            time.sleep(pausa)
            fila = {"username": u, "revisado": pd.Timestamp.now().isoformat()}
            try:
                try:
                    p = instaloader.Profile.from_username(ctx, u)
                except instaloader.exceptions.ProfileNotExistsException:
                    if u not in ids:
                        raise
                    time.sleep(pausa)
                    p = instaloader.Profile.from_id(ctx, int(ids[u]))
                fila.update(seguidores=p.followers, seguidos=p.followees, posts=p.mediacount,
                            privada=p.is_private, existe=True)
            except instaloader.exceptions.ProfileNotExistsException:
                fila.update(existe=False)
            except Exception as e:
                print(f"  Instagram freno la revision en {u} ({type(e).__name__}); sigue la proxima hora")
                return
            w.writerow(fila)
            f.flush()
    print(f"  revisados {len(faltan)}")


def revisar_faltantes(usuarios, usuario_ig, ids=None, minutos=None):
    limite = time.time() + minutos * 60 if minutos else None
    import instaloader
    hechos = set()
    if os.path.exists(CACHE):
        hechos = set(pd.read_csv(CACHE, dtype=str)["username"])
    faltan = [u for u in usuarios if u not in hechos]
    print(f"Perfiles ya revisados: {len(hechos)} | por revisar: {len(faltan)}")
    if not faltan:
        return
    L = instaloader.Instaloader(quiet=True, max_connection_attempts=5)
    sesion.cargar(L, usuario_ig)
    nuevo = not os.path.exists(CACHE)
    with open(CACHE, "a", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS_CACHE)
        if nuevo:
            w.writeheader()
        for i, u in enumerate(faltan, 1):
            if limite and time.time() > limite:
                print(f"  tiempo agotado: quedan {len(faltan) - i + 1} perfiles para la proxima corrida")
                break
            fila ={"username": u, "revisado": pd.Timestamp.now().isoformat()}
            try:
                p = instaloader.Profile.from_username(L.context, u)
                fila.update(seguidores=p.followers, seguidos=p.followees, posts=p.mediacount,
                            privada=p.is_private, existe=True)
            except instaloader.exceptions.ProfileNotExistsException:
                # puede haber cambiado de nombre o ser un error pasajero: buscar por ID (no cambia)
                try:
                    if not ids or u not in ids:
                        raise instaloader.exceptions.ProfileNotExistsException(u)
                    p = instaloader.Profile.from_id(L.context, int(ids[u]))
                    fila.update(seguidores=p.followers, seguidos=p.followees, posts=p.mediacount,
                                privada=p.is_private, existe=True)
                except instaloader.exceptions.ProfileNotExistsException:
                    fila.update(existe=False)
                except Exception as e:
                    print(f"  {u}: error {type(e).__name__}, se reintenta la proxima vez")
                    continue
            except Exception as e:
                print(f"  {u}: error {type(e).__name__}, se reintenta la proxima vez")
                continue
            w.writerow(fila)
            f.flush()
            if i % 20 == 0:
                print(f"  revisados {i}/{len(faltan)}")
            time.sleep(2)


def veredicto(r, reales=None):
    if reales and str(r.username).lower() in reales:
        return "real", "confirmada como real"
    if str(r.existe) == "False":
        return "FALSA", "la cuenta ya no existe"
    if pd.isna(r.seguidores):
        return "sin revisar", ""
    c = [r.seguidores < 10, r.seguidos < 10, r.posts == 0]
    detalle = f"{int(r.seguidores)} seguidores, {int(r.seguidos)} seguidos, {int(r.posts)} posts"
    if all(c):
        return "FALSA", detalle
    if sum(c) == 2:
        return "SOSPECHOSA", detalle
    return "real", detalle


def main():
    df = cargar_comentarios()
    usuarios = df["username"].unique().tolist()
    if len(sys.argv) >= 2:
        revisar_faltantes(usuarios, sys.argv[1], ids_por_usuario())

    g = df.groupby("username")
    u = pd.DataFrame({
        "comentarios": g.size(),
        "en_benjamin": g["post"].apply(lambda s: (s == "benjamin").sum()),
        "en_juda": g["post"].apply(lambda s: (s == "juda").sum()),
        "primero_utc": g["created_at_utc"].min(),
        "ultimo_utc": g["created_at_utc"].max(),
    }).reset_index()
    u["nombre_generado"] = u["username"].str.contains(r"^[a-z]+\.\d{6,}$", regex=True)

    if os.path.exists(CACHE):
        perf = pd.read_csv(CACHE).drop_duplicates("username", keep="last")
        u = u.merge(perf.drop(columns=["revisado"]), on="username", how="left")
    else:
        for c in ["seguidores", "seguidos", "posts", "privada", "existe"]:
            u[c] = None
    reales = reales_confirmadas()
    u[["veredicto", "detalle"]] = u.apply(lambda r: pd.Series(veredicto(r, reales)), axis=1)
    orden = {"FALSA": 0, "SOSPECHOSA": 1, "sin revisar": 2, "real": 3}
    u = u.sort_values(["veredicto", "comentarios"], key=lambda s: s.map(orden) if s.name == "veredicto" else -s)
    u.to_csv(os.path.join(CARPETA, "cuentas.csv"), index=False, encoding="utf-8-sig")

    lineas = []
    for post in ["benjamin", "juda"]:
        col = f"en_{post}"
        d = u[u[col] > 0]
        total = d[col].sum()
        lineas.append(f"=== Tribu {post.upper()} ===")
        lineas.append(f"Comentarios analizados: {total:,} | usuarios distintos: {len(d):,}")
        for v in ["FALSA", "SOSPECHOSA", "real", "sin revisar"]:
            x = d[d.veredicto == v]
            if len(x):
                lineas.append(f"  {v:<12} {len(x):>5} cuentas | {x[col].sum():>7,} comentarios ({x[col].sum() / total:.1%})")
        falsas = d[d.veredicto.isin(["FALSA", "SOSPECHOSA"])].sort_values(col, ascending=False)
        for _, r in falsas.iterrows():
            lineas.append(f"    - {r.username} [{r.veredicto}] {r[col]} comentarios; {r.detalle}")
        lineas.append("")
    texto = "\n".join(lineas)
    print(texto)
    with open(os.path.join(CARPETA, "resumen_falsas.txt"), "w", encoding="utf-8") as f:
        f.write(texto)


if __name__ == "__main__":
    main()
