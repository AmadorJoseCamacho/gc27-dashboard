"""
Dashboard que se actualiza solo: GC27 - votos (comentarios) por tribu y cuentas falsas.

Uso:
    python dashboard.py acajose_09

- Regenera dashboard.html cada 2 minutos con lo que lleven las descargas.
- Cada 5 min pide a Instagram el conteo oficial de comentarios de cada post.
- En segundo plano revisa el perfil de los usuarios nuevos (para marcar falsas).
- Abre dashboard.html en Chrome: la pagina se recarga sola cada 60 s.
"""
import html
import json
import os
import sys
import threading
import time
from datetime import datetime
from zoneinfo import ZoneInfo

CL = ZoneInfo("America/Santiago")

import pandas as pd

import cuentas_falsas as cf

import sesion

CARPETA = sesion.DATOS
# la pagina publica es index.html en la raiz del repo
SALIDA = os.environ.get("GC27_SALIDA") or os.path.join(os.path.dirname(sesion.AQUI), "index.html")
OFICIAL = os.path.join(CARPETA, "conteo_oficial.json")
HISTORIAL = os.path.join(CARPETA, "historial_oficial.csv")  # una fila por lectura del conteo oficial
POSTS = {"benjamin": "Dg8ZerOG-Tf", "juda": "Dg8ZReLmz_h"}
NOMBRE = {"benjamin": "Benjamín", "juda": "Judá"}
USUARIO_IG = sesion.USUARIO


# ---------- conteo oficial (no espera si Instagram pone pausa) ----------
def contexto_sin_espera():
    import instaloader

    class SinEspera(instaloader.RateController):
        def sleep(self, secs):
            raise RuntimeError(f"Instagram pide esperar {secs:.0f}s")

    L = instaloader.Instaloader(quiet=True, max_connection_attempts=1,
                                rate_controller=lambda ctx: SinEspera(ctx))
    sesion.cargar(L, USUARIO_IG)
    return L


def actualizar_oficial():
    import instaloader
    datos = leer_oficial()
    try:
        L = contexto_sin_espera()
        for k, sc in POSTS.items():
            p = instaloader.Post.from_shortcode(L.context, sc)
            datos[k] = {"comentarios": p.comments, "likes": p.likes, "hora": datetime.now(CL).strftime("%Y-%m-%dT%H:%M")}
        with open(OFICIAL, "w") as f:
            json.dump(datos, f)
        # el historial por hora lo lleva GitHub Actions (datos/historial.csv en el repo)
    except Exception as e:
        print(f"[{datetime.now():%H:%M}] conteo oficial no disponible ahora ({e}); uso el ultimo")


def leer_oficial():
    if os.path.exists(OFICIAL):
        with open(OFICIAL) as f:
            return json.load(f)
    return {}


# ---------- revision de perfiles en segundo plano ----------
def bucle_perfiles():
    while True:
        try:
            usuarios = cf.cargar_comentarios()["username"].unique().tolist()
            cf.revisar_faltantes(usuarios, USUARIO_IG, cf.ids_por_usuario())
        except Exception as e:
            print(f"[perfiles] {type(e).__name__}: {e}")
        time.sleep(600)


# ---------- datos ----------
def calcular():
    df = cf.cargar_comentarios()
    g = df.groupby("username")
    u = pd.DataFrame({
        "comentarios": g.size(),
        "en_benjamin": g["post"].apply(lambda s: (s == "benjamin").sum()),
        "en_juda": g["post"].apply(lambda s: (s == "juda").sum()),
    }).reset_index()
    if os.path.exists(cf.CACHE):
        perf = pd.read_csv(cf.CACHE).drop_duplicates("username", keep="last")
        u = u.merge(perf.drop(columns=["revisado"]), on="username", how="left")
    else:
        for c in ["seguidores", "seguidos", "posts", "privada", "existe"]:
            u[c] = None
    reales = cf.reales_confirmadas()
    u[["veredicto", "detalle"]] = u.apply(lambda r: pd.Series(cf.veredicto(r, reales)), axis=1)
    u["tribu"] = u.apply(lambda r: "benjamin" if r.en_benjamin >= r.en_juda else "juda", axis=1)
    return df, u


# ---------- html ----------
def fmt(n):
    return f"{int(n):,}".replace(",", ".")


def pct(a, b):
    return f"{a / b:.1%}".replace(".", ",") if b else "–"


BADGE = {"FALSA": ("badge-falsa", "⚠ Falsa"), "SOSPECHOSA": ("badge-sosp", "◐ Sospechosa"),
         "real": ("badge-real", "✓ Real"), "sin revisar": ("badge-pend", "… Sin revisar")}


def votos_por_hora():
    """Seccion del grafico de votos oficiales por hora. Se dibuja en el navegador
    con datos/historial.csv, que GitHub Actions actualiza cada ~5 min (no depende del PC)."""
    return """
<section class="card">
  <h3>¿A qué hora votan más? Votos oficiales por hora (hora de Chile)</h3>
  <div class="legend"><span><span class="sw sw-benjamin"></span>Benjamín</span><span><span class="sw sw-juda"></span>Judá</span>
  <span><span class="sw sw-nodata"></span>sin datos</span><span>Pasa el mouse sobre una hora para ver los números</span></div>
  <div id="vh-picos" style="margin-bottom:8px">Cargando…</div>
  <svg id="vh-svg" viewBox="0 0 1000 290" class="horas" role="img" aria-label="Votos oficiales por hora"></svg>
  <details><summary class="muted">Ver tabla por hora</summary>
  <div class="tablewrap"><table><thead><tr><th>Hora</th><th class="r">Benjamín</th><th class="r">Judá</th></tr></thead>
  <tbody id="vh-tabla"></tbody></table></div></details>
  <div class="muted" style="font-size:12px;margin-top:6px">Sale del <b>conteo oficial</b> de Instagram (incluye los comentarios que Instagram esconde):
  diferencia entre lecturas que toma GitHub cada ~5 min, aunque el PC esté apagado. <span id="vh-nota"></span>
  Si Instagram borra comentarios en una hora, esa hora muestra menos.</div>
</section>
<script>
(async function () {
  var POSTS = ['benjamin', 'juda'], H = 3600e3, NS = 'http://www.w3.org/2000/svg';
  var DIAS = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];
  var nf = new Intl.NumberFormat('es-CL', {maximumFractionDigits: 0});
  var partes = function (ms) {
    var o = {};
    new Intl.DateTimeFormat('en-GB', {timeZone: 'America/Santiago', weekday: 'short', day: '2-digit', month: '2-digit',
      hour: '2-digit', minute: '2-digit', hourCycle: 'h23'}).formatToParts(new Date(ms)).forEach(function (p) { o[p.type] = p.value; });
    o.dia = DIAS[['Sun','Mon','Tue','Wed','Thu','Fri','Sat'].indexOf(o.weekday)];
    return o;
  };
  var txt;
  try { txt = await (await fetch('datos/historial.csv?t=' + Date.now(), {cache: 'no-store'})).text(); }
  catch (e) { document.getElementById('vh-picos').textContent = 'No se pudo cargar el historial.'; return; }
  var filas = txt.trim().split(/\\r?\\n/).slice(1).map(function (l) {
    var c = l.split(','); return {t: Date.parse(c[0]), benjamin: +c[1], juda: +c[2], fuente: c[3]};
  }).filter(function (r) { return !isNaN(r.t); }).sort(function (a, b) { return a.t - b.t; });
  if (filas.length < 2) return;

  // tarjetas: ultimo conteo oficial
  var ult = filas[filas.length - 1];
  POSTS.forEach(function (k) { var el = document.getElementById('hero-' + k); if (el) el.textContent = nf.format(ult[k]); });
  var lider = document.getElementById('lider');
  if (lider) {
    var g = ult.benjamin >= ult.juda ? 'Benjamín' : 'Judá';
    lider.innerHTML = 'Va ganando <b>' + g + '</b> por ' + nf.format(Math.abs(ult.benjamin - ult.juda)) + ' votos';
  }
  var hu = document.getElementById('hora-oficial'); if (hu) { var pu = partes(ult.t); hu.textContent = pu.day + '-' + pu.month + ' ' + pu.hour + ':' + pu.minute; }

  // repartir la diferencia entre lecturas en cada hora
  var fin = Math.floor(Date.now() / H) * H, ini = Math.max(Math.floor(filas[0].t / H) * H, fin - 47 * H);
  var n = Math.round((fin - ini) / H) + 1, cub = new Array(n).fill(0), vot = {benjamin: new Array(n).fill(0), juda: new Array(n).fill(0)};
  for (var i = 1; i < filas.length; i++) {
    var a = filas[i - 1], b = filas[i], dur = b.t - a.t;
    if (dur <= 0 || dur > 35 * 60e3 || a.fuente !== b.fuente) continue;
    for (var t = a.t; t < b.t;) {
      var hb = Math.floor(t / H) * H, t2 = Math.min(b.t, hb + H), j = Math.round((hb - ini) / H);
      if (j >= 0 && j < n) {
        cub[j] += (t2 - t) / 60e3;
        POSTS.forEach(function (k) { vot[k][j] += (b[k] - a[k]) * (t2 - t) / dur; });
      }
      t = t2;
    }
  }
  var ok = cub.map(function (m) { return m >= 20; });
  var tasa = {};
  POSTS.forEach(function (k) { tasa[k] = vot[k].map(function (v, j) { return ok[j] ? Math.max(0, v / cub[j] * 60) : 0; }); });

  // escala
  var mx = Math.max(1, Math.max.apply(null, tasa.benjamin.concat(tasa.juda)));
  var paso = Math.pow(10, Math.floor(Math.log10(mx))), tope = Math.ceil(mx / paso) * paso;
  if (tope / paso < 4 && paso >= 2) paso /= 2;
  var W = 1000, x0 = 54, y0 = 18, y1 = 232, gw = (W - 6 - x0) / n, bw = Math.max((gw - 4) / 2 - 1, 1);
  var alto = function (v) { return (y1 - y0) * v / tope; };
  var svg = document.getElementById('vh-svg'), s = '';
  for (var v = 0; v <= tope + 1e-9; v += paso) {
    var y = y1 - alto(v);
    s += '<line x1="' + x0 + '" x2="' + (W - 6) + '" y1="' + y.toFixed(1) + '" y2="' + y.toFixed(1) + '" class="' + (v === 0 ? 'ax' : 'gl') + '"/>' +
         '<text x="' + (x0 - 6) + '" y="' + (y + 4).toFixed(1) + '" class="yt">' + nf.format(v) + '</text>';
  }
  var tabla = '', sin = 0, picos = [];
  for (var j = 0; j < n; j++) {
    var ms = ini + j * H, p = partes(ms), gx = x0 + j * gw, et = p.dia + ' ' + p.day + '-' + p.month + ' ' + p.hour + ':00';
    var tip = ok[j] ? et + ' · Benjamín ' + nf.format(tasa.benjamin[j]) + ' · Judá ' + nf.format(tasa.juda[j]) + ' votos' +
              (cub[j] < 50 ? ' (medido ' + Math.round(cub[j]) + ' min, llevado a 1 hora)' : '')
            : et + ' · sin datos';
    if (!ok[j]) sin++; else picos.push([tasa.benjamin[j] + tasa.juda[j], p.dia + ' ' + p.hour + ':00']);
    s += '<g class="hg"><rect x="' + gx.toFixed(1) + '" y="' + y0 + '" width="' + gw.toFixed(1) + '" height="' + (y1 - y0) +
         '" class="' + (ok[j] ? 'hit' : 'nodata') + '"/><title>' + tip + '</title>';
    if (ok[j]) POSTS.forEach(function (k, q) {
      var val = tasa[k][j]; if (val <= 0) return;
      var x = gx + 2 + q * (bw + 2), a = Math.max(alto(val), 2), r = Math.min(3, bw / 2, a), top = y1 - a;
      s += '<path class="fill-' + k + '" d="M' + x.toFixed(1) + ',' + y1 + ' V' + (top + r).toFixed(1) + ' Q' + x.toFixed(1) + ',' + top.toFixed(1) + ' ' +
           (x + r).toFixed(1) + ',' + top.toFixed(1) + ' H' + (x + bw - r).toFixed(1) + ' Q' + (x + bw).toFixed(1) + ',' + top.toFixed(1) + ' ' +
           (x + bw).toFixed(1) + ',' + (top + r).toFixed(1) + ' V' + y1 + ' Z"/>';
    });
    s += '</g>';
    if (+p.hour % 3 === 0) s += '<text x="' + (gx + gw / 2).toFixed(1) + '" y="' + (y1 + 17) + '" class="xt">' + p.hour + 'h</text>';
    if (+p.hour === 0 || j === 0) {
      s += '<text x="' + gx.toFixed(1) + '" y="' + (y1 + 34) + '" class="xd">' + p.dia + ' ' + p.day + '-' + p.month + '</text>';
      if (j) s += '<line x1="' + gx.toFixed(1) + '" x2="' + gx.toFixed(1) + '" y1="' + y0 + '" y2="' + (y1 + 22) + '" class="dl"/>';
    }
    tabla = '<tr><td>' + et + '</td>' + (ok[j] ? '<td class="r">' + nf.format(tasa.benjamin[j]) + '</td><td class="r">' + nf.format(tasa.juda[j]) + '</td>'
            : '<td class="r muted" colspan="2">sin datos</td>') + '</tr>' + tabla;
  }
  svg.innerHTML = s;
  document.getElementById('vh-tabla').innerHTML = tabla;
  picos.sort(function (a, b) { return b[0] - a[0]; });
  document.getElementById('vh-picos').innerHTML = 'Horas con más votos: ' + (picos.slice(0, 3).map(function (q) {
    return '<b>' + q[1] + '</b> (' + nf.format(q[0]) + ' votos)'; }).join(', ') || '–') + '.';
  document.getElementById('vh-nota').textContent = sin ? 'Las horas en gris no tienen lecturas (' + sin + ' en las últimas 48 h).' : '';
})();
</script>"""


def render(df, u, oficial):
    ahora = datetime.now(CL).strftime("%d-%m-%Y %H:%M")
    tarjetas, max_of = [], max([oficial.get(k, {}).get("comentarios", 0) for k in POSTS] + [1])
    for k in POSTS:
        col = f"en_{k}"
        d = u[u[col] > 0]
        bajados = int(d[col].sum())
        fal = d[d.veredicto == "FALSA"]
        sos = d[d.veredicto == "SOSPECHOSA"]
        c_fal, c_sos = int(fal[col].sum()), int(sos[col].sum())
        of = oficial.get(k, {}).get("comentarios")
        share = c_fal / bajados if bajados else 0
        limpio = f"{fmt(of * (1 - share))}" if of else "–"
        tarjetas.append(f"""
        <section class="card tribu-{k}">
          <div class="tribu-head"><span class="sw sw-{k}"></span><h2>Tribu {NOMBRE[k]}</h2></div>
          <div class="hero" id="hero-{k}">{fmt(of) if of else '–'}</div>
          <div class="sub">votos (comentarios) según Instagram</div>
          <div class="bar-track"><div class="bar-fill fill-{k}" style="width:{(of or 0) / max_of * 100:.1f}%"></div></div>
          <dl class="kv">
            <dt>Comentarios analizados</dt><dd>{fmt(bajados)} <span class="muted">({pct(bajados, of) if of else '–'})</span></dd>
            <dt>Personas distintas</dt><dd>{fmt(len(d))}</dd>
            <dt>Cuentas falsas</dt><dd><b>{fmt(len(fal))}</b> <span class="muted">· {fmt(c_fal)} comentarios ({pct(c_fal, bajados)})</span></dd>
            <dt>Cuentas sospechosas</dt><dd>{fmt(len(sos))} <span class="muted">· {fmt(c_sos)} comentarios ({pct(c_sos, bajados)})</span></dd>
            <dt>Votos sin cuentas falsas (estimado)</dt><dd><b>{limpio}</b></dd>
          </dl>
        </section>""")

    of_b = oficial.get("benjamin", {}).get("comentarios")
    of_j = oficial.get("juda", {}).get("comentarios")
    if of_b and of_j:
        lider = "benjamin" if of_b > of_j else "juda"
        dif = f"Va ganando <b>{NOMBRE[lider]}</b> por {fmt(abs(of_b - of_j))} votos"
    else:
        dif = "Esperando el conteo oficial de Instagram…"
    hora_of = max([oficial.get(k, {}).get("hora", "") for k in POSTS] + [""])

    # top comentaristas
    top = u.sort_values("comentarios", ascending=False).head(20)
    mx = top["comentarios"].max() if len(top) else 1
    filas_top = []
    for _, r in top.iterrows():
        cls, txt = BADGE[r.veredicto]
        filas_top.append(f"""
        <div class="row" title="{html.escape(r.username)} · {fmt(r.comentarios)} comentarios · {html.escape(r.detalle or 'perfil sin revisar')}">
          <a class="user" href="https://www.instagram.com/{html.escape(r.username)}/" target="_blank">{html.escape(r.username)}</a>
          <div class="hbar"><div class="hfill fill-{r.tribu}" style="width:{r.comentarios / mx * 100:.1f}%"></div></div>
          <span class="num">{fmt(r.comentarios)}</span>
          <span class="tag">{NOMBRE[r.tribu]}</span>
          <span class="badge {cls}">{txt}</span>
        </div>""")

    # tabla de falsas / sospechosas
    fs = u[u.veredicto.isin(["FALSA", "SOSPECHOSA"])].sort_values(["veredicto", "comentarios"], ascending=[True, False])
    filas_f = "".join(
        f"<tr data-i='{i}'><td class='muted'>{i + 1}</td><td><a href='https://www.instagram.com/{html.escape(r.username)}/' target='_blank'>{html.escape(r.username)}</a></td>"
        f"<td><span class='sw sw-{r.tribu}'></span>{NOMBRE[r.tribu]}</td><td class='r'>{fmt(r.comentarios)}</td>"
        f"<td class='r'>{'' if pd.isna(r.seguidores) else fmt(r.seguidores)}</td><td class='r'>{'' if pd.isna(r.seguidos) else fmt(r.seguidos)}</td>"
        f"<td class='r'>{'' if pd.isna(r.posts) else fmt(r.posts)}</td><td><span class='badge {BADGE[r.veredicto][0]}'>{BADGE[r.veredicto][1]}</span></td></tr>"
        for i, (_, r) in enumerate(fs.iterrows())
    ) or "<tr><td colspan='8' class='muted'>Todavía no hay cuentas falsas detectadas.</td></tr>"

    revisados = int(u["seguidores"].notna().sum() + (u["existe"].astype(str) == "False").sum())

    return f"""<!DOCTYPE html>
<html lang="es"><head><meta charset="utf-8">
<meta http-equiv="refresh" content="60">
<title>GC27 · Votos y cuentas falsas</title>
<style>
:root {{ --page:#f9f9f9; --surface:#ffffff; --ink:#191919; --ink2:#666666; --grid:#e7e7e7; --axis:#c2c2c2;
  --b:#008a17; --j:#d90000; --crit:#dc3c3d; --warn:#fbb315; --good:#006c10; }}
@media (prefers-color-scheme: dark) {{ :root {{ --page:#0b0b0b; --surface:#191919; --ink:#efefef; --ink2:#9c9c9c;
  --grid:#303030; --axis:#474747; --b:#0aac23; --j:#ff1a1a; --good:#53c556; }} }}
* {{ box-sizing:border-box }}
body {{ margin:0; background:var(--page); color:var(--ink); font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif; }}
main {{ max-width:1100px; margin:0 auto; padding:28px 20px 60px; }}
h1 {{ font-size:22px; margin:0 0 4px }} h2 {{ font-size:16px; margin:0 }} h3 {{ font-size:15px; margin:0 0 12px }}
.muted, .sub {{ color:var(--ink2) }} .sub {{ font-size:13px; margin-bottom:10px }}
.lead {{ font-size:16px; margin:14px 0 20px }}
.grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:16px }}
@media (max-width:760px) {{ .grid2 {{ grid-template-columns:1fr }} }}
.card {{ background:var(--surface); border:1px solid var(--grid); border-radius:12px; padding:18px 20px; margin-bottom:16px }}
.tribu-head {{ display:flex; align-items:center; gap:8px; margin-bottom:6px }}
.sw {{ display:inline-block; width:10px; height:10px; border-radius:3px; margin-right:6px; vertical-align:baseline }}
.sw-benjamin, .fill-benjamin {{ background:var(--b) }} .sw-juda, .fill-juda {{ background:var(--j) }}
.hero {{ font-size:40px; font-weight:650; letter-spacing:-.5px; font-variant-numeric:tabular-nums }}
.bar-track {{ height:8px; background:var(--grid); border-radius:4px; overflow:hidden; margin-bottom:14px }}
.bar-fill {{ height:100%; border-radius:0 4px 4px 0 }}
.kv {{ display:grid; grid-template-columns:auto 1fr; gap:6px 14px; margin:0 }}
.kv dt {{ color:var(--ink2) }} .kv dd {{ margin:0; text-align:right; font-variant-numeric:tabular-nums }}
.row {{ display:grid; grid-template-columns:190px 1fr 56px 74px 120px; align-items:center; gap:10px; padding:5px 4px; border-radius:6px }}
.row:hover {{ background:var(--grid) }}
.user {{ color:var(--ink); text-decoration:none; overflow:hidden; text-overflow:ellipsis; white-space:nowrap }}
.user:hover {{ text-decoration:underline }}
.hbar {{ height:14px }} .hfill {{ height:100%; border-radius:0 4px 4px 0; min-width:2px }}
.num {{ text-align:right; font-variant-numeric:tabular-nums }} .tag {{ color:var(--ink2); font-size:12px }}
.badge {{ font-size:12px; padding:2px 8px; border-radius:999px; border:1px solid var(--axis); white-space:nowrap; justify-self:start }}
.badge-falsa {{ border-color:var(--crit); color:var(--crit); font-weight:600 }}
.badge-sosp {{ border-color:var(--warn); color:var(--ink) }}
.badge-real {{ color:var(--ink2) }} .badge-pend {{ color:var(--ink2); border-style:dashed }}
table {{ width:100%; border-collapse:collapse; font-variant-numeric:tabular-nums }}
th, td {{ padding:7px 8px; border-bottom:1px solid var(--grid); text-align:left }}
th {{ color:var(--ink2); font-weight:500; font-size:12px }} .r {{ text-align:right }}
td a {{ color:var(--ink) }}
.legend {{ display:flex; gap:16px; color:var(--ink2); font-size:12px; margin-bottom:10px }}
footer {{ color:var(--ink2); font-size:12px; margin-top:8px }}
.tablewrap {{ overflow-x:auto }}
.pager {{ display:flex; align-items:center; justify-content:center; gap:14px; margin-top:12px; color:var(--ink2); font-size:13px }}
.pager button {{ background:var(--surface); color:var(--ink); border:1px solid var(--axis); border-radius:8px; padding:6px 12px; cursor:pointer; font:inherit }}
.pager button:disabled {{ opacity:.4; cursor:default }}
svg.horas {{ width:100%; height:auto; display:block }}
svg.horas .gl {{ stroke:var(--grid); stroke-width:1 }} svg.horas .ax {{ stroke:var(--axis); stroke-width:1 }}
svg.horas text {{ fill:var(--ink2); font-size:12px }} svg.horas .yt {{ text-anchor:end }} svg.horas .xt {{ text-anchor:middle }}
svg.horas .fill-benjamin {{ fill:var(--b) }} svg.horas .fill-juda {{ fill:var(--j) }}
svg.horas .hit {{ fill:transparent }} svg.horas .nodata {{ fill:var(--grid); opacity:.55 }}
svg.horas .xd {{ font-size:11px; fill:var(--ink) }} svg.horas .dl {{ stroke:var(--axis); stroke-dasharray:3 3 }}
.sw-nodata {{ background:var(--grid) }} svg.horas .hg:hover .hit {{ fill:var(--grid); opacity:.6 }}
details summary {{ cursor:pointer; margin-top:10px; font-size:13px }}
</style></head><body><main>
<h1>Campamento GC27 · Votos y cuentas falsas</h1>
<div class="muted">Análisis de comentarios: {ahora} · conteo oficial de Instagram (nube): <span id="hora-oficial">{hora_of.replace('T', ' ') or '–'}</span> · la página se recarga sola cada minuto</div>
<div class="lead" id="lider">{dif}</div>
<div class="grid2">{''.join(tarjetas)}</div>

{votos_por_hora()}

<section class="card">
  <h3>Quiénes más comentan (top 20, ambas tribus)</h3>
  <div class="legend"><span><span class="sw sw-benjamin"></span>Benjamín</span><span><span class="sw sw-juda"></span>Judá</span>
  <span>Pasa el mouse sobre una fila para ver el perfil; clic en el nombre abre Instagram</span></div>
  {''.join(filas_top)}
</section>

<section class="card">
  <h3>Cuentas falsas y sospechosas</h3>
  <div class="muted" style="margin-bottom:10px">Falsa = la cuenta ya no existe, o tiene menos de 10 seguidores, menos de 10 seguidos y 0 posts.
  Sospechosa = cumple 2 de esos 3. Perfiles revisados: {fmt(revisados)} de {fmt(len(u))}.</div>
  <div style="margin-bottom:10px"><b>{fmt((fs.veredicto == "FALSA").sum())}</b> cuentas falsas
  (<span class="sw sw-juda"></span>{fmt(((fs.veredicto == "FALSA") & (fs.tribu == "juda")).sum())} Judá ·
  <span class="sw sw-benjamin"></span>{fmt(((fs.veredicto == "FALSA") & (fs.tribu == "benjamin")).sum())} Benjamín)
  y <b>{fmt((fs.veredicto == "SOSPECHOSA").sum())}</b> sospechosas</div>
  <div class="tablewrap"><table><thead><tr><th>#</th><th>Usuario</th><th>Tribu</th><th class="r">Comentarios</th><th class="r">Seguidores</th><th class="r">Seguidos</th><th class="r">Posts</th><th>Veredicto</th></tr></thead>
  <tbody id="tabla-falsas">{filas_f}</tbody></table></div>
  <div class="pager" id="pager"><button id="prev">‹ Anterior</button><span id="pinfo"></span><button id="next">Siguiente ›</button></div>
</section>
<script>
(function () {{
  var POR_PAG = 15, filas = Array.prototype.slice.call(document.querySelectorAll('#tabla-falsas tr[data-i]'));
  var pager = document.getElementById('pager'), info = document.getElementById('pinfo');
  var total = Math.max(1, Math.ceil(filas.length / POR_PAG));
  var pag = Math.min(total, Math.max(1, parseInt(sessionStorage.getItem('gc27pag') || '1', 10)));
  if (filas.length <= POR_PAG) {{ pager.hidden = true; return; }}
  function mostrar() {{
    filas.forEach(function (tr, i) {{ tr.hidden = Math.floor(i / POR_PAG) + 1 !== pag; }});
    info.textContent = 'Página ' + pag + ' de ' + total + ' · ' + filas.length + ' cuentas';
    document.getElementById('prev').disabled = pag === 1;
    document.getElementById('next').disabled = pag === total;
    sessionStorage.setItem('gc27pag', pag);
  }}
  document.getElementById('prev').onclick = function () {{ if (pag > 1) {{ pag--; mostrar(); }} }};
  document.getElementById('next').onclick = function () {{ if (pag < total) {{ pag++; mostrar(); }} }};
  mostrar();
}})();
</script>
<footer>"Votos sin cuentas falsas" = votos oficiales menos la proporción de comentarios de cuentas falsas en lo analizado (estimación).
Fuente: comentarios descargados con Instaloader ({fmt(len(df))} hasta ahora).
Desde el 19-12 se suma cada hora una <b>muestra</b> de los ~450 comentarios más recientes por tribu: top de comentaristas y cuentas falsas son una muestra, no el total.</footer>
</main></body></html>"""


def generar():
    df, u = calcular()
    with open(SALIDA, "w", encoding="utf-8") as f:
        f.write(render(df, u, leer_oficial()))
    print(f"[{datetime.now():%H:%M}] dashboard actualizado ({len(df):,} comentarios, {len(u):,} usuarios)")


REPO_PAGES = r"C:\Users\acajo\gc27-dashboard"  # GitHub Pages publico


def publicar():
    import shutil
    import subprocess
    shutil.copyfile(SALIDA, os.path.join(REPO_PAGES, "index.html"))
    run = lambda *a: subprocess.run(["git", *a], cwd=REPO_PAGES, capture_output=True, text=True)
    run("add", "index.html")
    if run("diff", "--cached", "--quiet").returncode == 0:
        return
    run("commit", "-m", f"Actualizacion {datetime.now():%d-%m %H:%M}")
    run("pull", "--rebase", "-q")  # GitHub Actions tambien hace commits (historial de votos)
    r = run("push", "-q")
    print(f"[{datetime.now():%H:%M}] publicado en GitHub Pages" if r.returncode == 0 else f"push fallo: {r.stderr.strip()}")


def no_dormir():
    """Mientras este programa corre, Windows no suspende el PC por inactividad
    (no cambia la configuracion de energia; al cerrar el programa vuelve a lo normal)."""
    try:
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        print("PC no se suspendera mientras el tablero corra.")
    except Exception as e:
        print(f"no pude evitar la suspension: {e}")


def main():
    threading.Thread(target=bucle_perfiles, daemon=True).start()
    ultimo_oficial = ultimo_pub = 0
    while True:
        if time.time() - ultimo_oficial > 300:
            actualizar_oficial()
            ultimo_oficial = time.time()
        try:
            generar()
            if time.time() - ultimo_pub > 600:
                publicar()
                ultimo_pub = time.time()
        except Exception as e:
            print(f"error generando: {type(e).__name__}: {e}")
        time.sleep(120)


if __name__ == "__main__":
    if "--una-vez" in sys.argv:
        actualizar_oficial()
        generar()
    else:
        main()
