"""
Guarda/recupera los datos del ETL CIFRADOS (el repo es publico).

    python boveda.py cerrar <carpeta> <archivo.enc>   # empaqueta y cifra
    python boveda.py abrir  <archivo.enc> <carpeta>   # descifra y desempaqueta

La clave viene de la variable de entorno DATA_KEY (secreto de GitHub).
Se guardan: comentarios*.csv, perfiles.csv, retomar_*.json, conteo_oficial.json
"""
import glob
import io
import os
import sys
import tarfile

from cryptography.fernet import Fernet

PATRONES = ["comentarios*.csv", "perfiles.csv", "retomar_*.json", "conteo_oficial.json"]


def clave():
    k = os.environ.get("DATA_KEY", "").strip()
    if not k:
        sys.exit("Falta DATA_KEY")
    return Fernet(k.encode())


def cerrar(carpeta, destino):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for patron in PATRONES:
            for ruta in sorted(glob.glob(os.path.join(carpeta, patron))):
                tar.add(ruta, arcname=os.path.basename(ruta))
    with open(destino, "wb") as f:
        f.write(clave().encrypt(buf.getvalue()))
    print(f"cifrado {destino}: {os.path.getsize(destino) / 1e6:.1f} MB")


def abrir(origen, carpeta):
    os.makedirs(carpeta, exist_ok=True)
    with open(origen, "rb") as f:
        datos = clave().decrypt(f.read())
    with tarfile.open(fileobj=io.BytesIO(datos), mode="r:gz") as tar:
        for m in tar.getmembers():
            if not m.isfile() or os.path.basename(m.name) != m.name:
                continue  # solo archivos planos, sin rutas
            tar.extract(m, carpeta, filter="data")
    print(f"descifrado en {carpeta}: {len(os.listdir(carpeta))} archivos")


if __name__ == "__main__":
    accion, a, b = sys.argv[1:4]
    cerrar(a, b) if accion == "cerrar" else abrir(a, b)
