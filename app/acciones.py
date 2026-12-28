"""Acciones bajo vigilancia: cotizaciones, noticias que las mueven y pronóstico por escenarios.

1. Datos de mercado (sin IA, sin claves): búsqueda y precios diarios de 2 años de Yahoo Finance
   (`buscar`, `cotizar`), con caché en la base (tabla `accion_info`).
2. Indicadores calculados aquí (`indicadores`): rendimientos, volatilidad, medias móviles, RSI, máximos y mínimos de
   52 semanas y, sobre todo, la **tasa base**: con qué frecuencia la acción subió en ventanas del mismo largo que el
   horizonte del pronóstico, y el rango estadístico donde suele terminar el precio.
3. Noticias (`actualizar_noticias`): **directas** (las que nombran a la empresa: Yahoo Finance por símbolo y Google
   Noticias en español e inglés) e **indirectas** (competidores, proveedores, clientes y factores de los que depende,
   según su mapa de relaciones; también las noticias que la Academia ya descarga para tus áreas).
4. IA local: `relaciones` arma el mapa de la empresa (una vez al mes) y `pronosticar` clasifica cada noticia (directa
   o indirecta, por qué la afecta, impacto -2…+2) y escribe escenarios con su probabilidad, que el código convierte en
   «muy probable», «probable», «poco probable» o «muy poco probable». La probabilidad de subir queda anclada a la tasa
   base (±20 puntos como máximo): las noticias mueven la estimación, no la inventan.
5. Aprender del resultado (`evaluar`): al vencer el horizonte se compara con el precio real (acierto de dirección,
   puntaje de Brier y si cayó dentro del rango). Si la persona dejó su propia estimación, también se mide la suya.

Cada persona tiene su lista (`accion_vigilada`), sus pronósticos y sus alertas; los precios, el mapa de relaciones y
las noticias de cada símbolo son datos públicos y se comparten como caché. Nada de esto es asesoría financiera.
"""
import gzip
import html as _html
import http.client
import http.cookiejar
import json
import math
import random
import re
import statistics
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from zoneinfo import ZoneInfo

import familia_energia as _energia   # datos de la familia ⚡ energía eléctrica
import familia_tecnologia as _tecnologia   # datos de la familia 💻 tecnología y microchips
from datetime import datetime, timezone

import curriculo as cur
import noticias as nt
from base import ejecutar, fila, filas, kv_get, kv_set

ejecutar("""CREATE TABLE IF NOT EXISTS accion_info (
  simbolo TEXT PRIMARY KEY, nombre TEXT, moneda TEXT, bolsa TEXT, tipo TEXT, sector TEXT, industria TEXT,
  meta TEXT,                 -- JSON: precio, cambio del día, máximos/mínimos (de Yahoo)
  serie TEXT,                -- JSON [[ts, cierre, máximo, mínimo, volumen], ...] diario, 2 años
  actualizado REAL,
  relaciones TEXT, relaciones_fecha REAL,   -- mapa de la IA (competidores, proveedores, factores…)
  noticias_fecha REAL)""")
ejecutar("""CREATE TABLE IF NOT EXISTS accion_vigilada (
  usuario TEXT, simbolo TEXT, orden INTEGER DEFAULT 0, nota TEXT,
  alerta_arriba REAL, alerta_abajo REAL, alerta_pct REAL DEFAULT 4,   -- avisar si el precio cruza o se mueve ±x % en el día
  visto REAL, agregada REAL, PRIMARY KEY (usuario, simbolo))""")
for _col in ("cantidad REAL", "precio_compra REAL", "grupo TEXT", "estrella INTEGER",
             "tema_usuario TEXT", "subtema_usuario TEXT", "sector_usuario TEXT",
             "clasif_origen TEXT", "clasif_motivo TEXT"):   # grupo: lista plegable; estrella: ⭐ manual; *_usuario: clasificación manual o IA
    if _col.split()[0] not in {r["name"] for r in filas("PRAGMA table_info(accion_vigilada)")}:
        ejecutar(f"ALTER TABLE accion_vigilada ADD COLUMN {_col}")
# Velas (2026-10-29): las series guardadas antes no traen la apertura; se marcan viejas para bajarlas de nuevo
ejecutar("""UPDATE accion_info SET actualizado=0 WHERE serie IS NOT NULL AND serie!='[]'
            AND json_array_length(json_extract(serie,'$[0]'))<6""")
# Dividendos (2026-10-29): las cotizaciones guardadas antes no los traen; se marcan viejas para bajarlas de nuevo
ejecutar("""UPDATE accion_info SET actualizado=0 WHERE meta IS NOT NULL AND meta NOT LIKE '%"dividendos"%'""")
ejecutar("""CREATE TABLE IF NOT EXISTS accion_composicion (
  simbolo TEXT PRIMARY KEY, fuente TEXT, fecha_datos TEXT, total INTEGER, filas TEXT, actualizado REAL)""")
ejecutar("""CREATE TABLE IF NOT EXISTS accion_noticia (
  id INTEGER PRIMARY KEY AUTOINCREMENT, simbolo TEXT, url TEXT, titulo TEXT, resumen TEXT, fuente TEXT,
  publicada REAL, relacion TEXT,      -- directa | indirecta
  via TEXT,                           -- por qué está ligada (consulta, competidor, factor, palabra)
  analisis TEXT,                      -- JSON de la IA: relevante, via, impacto -2..2, plazo, resumen
  UNIQUE (simbolo, url))""")
ejecutar("CREATE INDEX IF NOT EXISTS accion_noticia_pub ON accion_noticia(simbolo, publicada)")
ejecutar("""CREATE TABLE IF NOT EXISTS accion_pronostico (
  id INTEGER PRIMARY KEY AUTOINCREMENT, usuario TEXT, simbolo TEXT, creado REAL, dias INTEGER, precio REAL,
  p_sube REAL,            -- 0..100 (IA, anclada a la tasa base)
  p_usuario REAL,         -- 0..100 la estimación propia de la persona, si la dio (opcional)
  datos TEXT,             -- JSON: escenarios, rango, tasa base, noticias usadas…
  resultado TEXT)""")     # JSON al vencer el horizonte: precio final, acierto, Brier, dentro del rango
ejecutar("CREATE INDEX IF NOT EXISTS accion_pronostico_u ON accion_pronostico(usuario, simbolo, creado)")

UA = "Mozilla/5.0 (X11; Linux x86_64) Academia/1 (seguimiento personal de acciones; software libre)"
YAHOO = "https://query1.finance.yahoo.com"
SIMBOLO = re.compile(r"^[A-Za-z0-9.\-^=]{1,20}$")
TIPOS = {"EQUITY": "acción", "ETF": "ETF", "INDEX": "índice", "MUTUALFUND": "fondo", "CRYPTOCURRENCY": "cripto",
         "CURRENCY": "divisa", "FUTURE": "futuro"}
MAX_TOTAL = 800                  # tope de acciones vigiladas por persona (lista principal + grupos plegables)
COTIZACION_VIGENTE = 300          # s: precios de menos de 5 min no se vuelven a pedir con mercado abierto
COTIZACION_CERRADO = 3600         # s: con la bolsa ya cerrada y cierre guardado, basta cada 1 h
COTIZACION_FINDE = 4 * 3600       # s: fin de semana tras el cierre, cada 4 h
REFRESCO_COOLDOWN = 20            # s: pausa mínima entre refrescos forzados a mano
NOTICIAS_VIGENTES = 3 * 3600      # s: las noticias de un símbolo se buscan como mucho cada 3 h (salvo a mano)
RELACIONES_VIGENTES = 30 * 86400
DIAS_NOTICIAS = 14
HORIZONTES = (7, 30, 90)
DESCARGO = ("Pronóstico educativo hecho por una IA local con noticias públicas y estadística del propio precio. "
            "No es asesoría financiera: no compres ni vendas solo por esto.")

# Probabilidad → etiqueta (la decide el código, no la IA, para que signifique siempre lo mismo)
ETIQUETAS = ((70, "muy probable"), (45, "probable"), (20, "poco probable"), (0, "muy poco probable"))

# Qué tema del currículo explica cada parte de la vista (solo se muestran los que existen)
CONCEPTOS = [("finanzas.inversion.1", "Volatilidad, riesgo y rendimiento"),
             ("finanzas.inversion.0", "Clases de activos"),
             ("finanzas.valoracion.1", "Valoración relativa (múltiplos)"),
             ("finanzas.mercados.2", "Gestión de riesgos (VaR, coberturas)"),
             ("finanzas.mercados.3", "Finanzas cuantitativas y backtesting"),
             ("finanzas.inversion.4", "Psicología del inversor")]

PAPELES = {"competidores": "competidor", "proveedores": "proveedor", "clientes": "cliente"}

_red = threading.Lock()   # Google Noticias de a una consulta por vez (sin ráfagas)
_http_local = threading.local()   # conexiones HTTPS reutilizadas (keep-alive) por hilo para Yahoo
_crumb_lock = threading.Lock()
_crumb_estado = {"crumb": None, "cookie": None, "ts": 0.0}
CRUMB_VIGENTE = 1800
LOTE_YAHOO = 80
_vuelo_lock = threading.Lock()
_en_vuelo = {}                    # simbolo -> threading.Event (evita descargas duplicadas en paralelo)
_errores_recientes = {}           # simbolo -> (ts_error, mensaje)
_refresco_lock = threading.Lock()
_refrescos = {}                   # usuario -> estado del refresco en segundo plano


def etiqueta(p):
    return next(e for umbral, e in ETIQUETAS if p >= umbral)


def valido(s):
    return bool(s and SIMBOLO.match(s))


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _yahoo_conn(host, timeout):
    """Conexión HTTPS reutilizable por hilo (keep-alive) hacia Yahoo Finance."""
    conns = getattr(_http_local, "conns", None)
    if conns is None:
        conns = {}
        _http_local.conns = conns
    c = conns.get(host)
    if c is None:
        c = http.client.HTTPSConnection(host, timeout=timeout)
        conns[host] = c
    else:
        c.timeout = timeout
    return c


def _yahoo_cerrar(host):
    conns = getattr(_http_local, "conns", None) or {}
    c = conns.pop(host, None)
    if c is not None:
        try:
            c.close()
        except Exception:
            pass


def _yahoo_get(url, timeout=12, intentos=3, extra_headers=None):
    """Descarga JSON de Yahoo Finance con keep-alive, gzip y reintento con backoff ante 429/5xx/cortes."""
    u = urllib.parse.urlsplit(url)
    host = u.netloc
    ruta = u.path + (f"?{u.query}" if u.query else "")
    headers = {"User-Agent": UA, "Accept": "application/json,*/*", "Accept-Encoding": "gzip", "Connection": "keep-alive"}
    if extra_headers:
        headers.update(extra_headers)
    ultimo = None
    for k in range(intentos):
        c = _yahoo_conn(host, timeout)
        try:
            c.request("GET", ruta, headers=headers)
            resp = c.getresponse()
            cuerpo = resp.read()
            if resp.status == 200:
                if (resp.getheader("Content-Encoding") or "").lower() == "gzip":
                    cuerpo = gzip.decompress(cuerpo)
                return cuerpo
            if resp.status == 429 or resp.status >= 500:
                ra = resp.getheader("Retry-After")
                espera = min(4.0, float(ra)) if ra and ra.isdigit() else min(4.0, 0.5 * (2 ** k) + random.uniform(0, 0.25))
                ultimo = urllib.error.HTTPError(url, resp.status, resp.reason, resp.headers, None)
                if k + 1 < intentos:
                    time.sleep(espera)
                    continue
                raise ultimo
            raise urllib.error.HTTPError(url, resp.status, resp.reason, resp.headers, None)
        except (http.client.HTTPException, OSError, TimeoutError) as e:
            _yahoo_cerrar(host)
            ultimo = e
            if k + 1 < intentos:
                time.sleep(min(2.5, 0.35 * (2 ** k)))
                continue
            raise
    raise ultimo or RuntimeError("fallo al consultar Yahoo Finance")


def _yahoo_crumb(forzar=False):
    """Obtiene y cachea cookie + crumb para consultas en lote (`/v7/finance/quote`)."""
    ahora = time.time()
    with _crumb_lock:
        if not forzar and _crumb_estado["crumb"] and (ahora - _crumb_estado["ts"]) < CRUMB_VIGENTE:
            return _crumb_estado["crumb"], _crumb_estado["cookie"]
        cj = http.cookiejar.CookieJar()
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
        op.addheaders = [("User-Agent", UA), ("Accept", "*/*")]
        try:
            with op.open("https://fc.yahoo.com", timeout=8) as r:
                r.read()
        except urllib.error.HTTPError:
            pass   # fc.yahoo.com responde 404 pero entrega la cookie de sesión
        with op.open(f"{YAHOO}/v1/test/getcrumb", timeout=8) as r:
            crumb = r.read().decode("utf-8", "replace").strip()
        if not crumb or "<" in crumb:
            raise ValueError("crumb inválido de Yahoo Finance")
        cookie = "; ".join(f"{c.name}={c.value}" for c in cj)
        _crumb_estado.update({"crumb": crumb, "cookie": cookie, "ts": time.time()})
        return crumb, cookie


# ------------------------------------------------------------------ mercado
def buscar(q):
    """Símbolos que coinciden con el texto (nombre o símbolo), de Yahoo Finance."""
    q = (q or "").strip()[:60]
    if not q:
        return []
    url = f"{YAHOO}/v1/finance/search?" + urllib.parse.urlencode({"q": q, "quotesCount": 10, "newsCount": 0,
                                                                 "lang": "es-419", "region": "CO"})
    try:
        datos = json.loads(_yahoo_get(url, 10, intentos=2))
    except Exception:
        return []
    out = []
    for x in datos.get("quotes", []):
        if x.get("quoteType") not in TIPOS or not valido(x.get("symbol")):
            continue
        out.append({"simbolo": x["symbol"], "nombre": x.get("longname") or x.get("shortname") or x["symbol"],
                    "bolsa": x.get("exchDisp") or x.get("exchange") or "", "tipo": TIPOS[x["quoteType"]],
                    "sector": x.get("sectorDisp") or x.get("sector") or "",
                    "industria": x.get("industryDisp") or x.get("industry") or ""})
    return out


def _descargar(simbolo, rango="2y"):
    ev = "&events=div" if rango == "2y" else ""
    url = f"{YAHOO}/v8/finance/chart/{urllib.parse.quote(simbolo)}?range={rango}&interval=1d&includePrePost=false{ev}"
    datos = json.loads(_yahoo_get(url, 12, intentos=3))["chart"]
    if datos.get("error") or not datos.get("result"):
        raise ValueError((datos.get("error") or {}).get("description") or "símbolo desconocido")
    r = datos["result"][0]
    m, q = r["meta"], r["indicators"]["quote"][0]
    abierto = q.get("open") or []
    serie = [[ts, round(c, 4), h, l, v, round(o, 4) if o is not None else None] for ts, c, h, l, v, o in
             zip(r.get("timestamp") or [], q.get("close") or [], q.get("high") or [], q.get("low") or [],
                 q.get("volume") or [], abierto + [None] * (len(q.get("close") or []) - len(abierto)))
             if c is not None]   # [ts, cierre, máximo, mínimo, volumen, apertura]; la apertura sirve a las velas
    precio = m.get("regularMarketPrice") or (serie[-1][1] if serie else None)
    previo = None
    if len(serie) >= 2 and (m.get("regularMarketTime") or 0) - serie[-1][0] < 86400:
        previo = serie[-2][1]          # la última vela es la sesión de hoy: el cierre anterior es la penúltima
    elif serie:
        previo = serie[-1][1]
    cambio = m.get("regularMarketChangePercent")
    if cambio is None and precio and previo:
        cambio = (precio / previo - 1) * 100
    pagos = sorted((int(v.get("date") or k), float(v["amount"])) for k, v in
                   ((r.get("events") or {}).get("dividends") or {}).items() if v.get("amount"))
    tps = m.get("currentTradingPeriod") or {}
    tp = tps.get("regular") or {}
    tp_pre = tps.get("pre") or {}
    tp_post = tps.get("post") or {}
    meta = {"precio": precio, "previo": previo, "cambio": cambio,
            "dividendos": [[t, a] for t, a in pagos] if rango == "2y" else None,      # [fecha, monto] últimos 2 años
            "hora": m.get("regularMarketTime"), "max52": m.get("fiftyTwoWeekHigh"), "min52": m.get("fiftyTwoWeekLow"),
            "max_dia": m.get("regularMarketDayHigh"), "min_dia": m.get("regularMarketDayLow"),
            "volumen": m.get("regularMarketVolume"), "zona": m.get("exchangeTimezoneName"),
            "mercado_inicio": tp.get("start"), "mercado_cierre": tp.get("end"),
            "pre_inicio": tp_pre.get("start"), "pre_cierre": tp_pre.get("end"),
            "post_inicio": tp_post.get("start"), "post_cierre": tp_post.get("end")}
    return {"nombre": m.get("longName") or m.get("shortName") or simbolo, "moneda": m.get("currency") or "",
            "bolsa": m.get("fullExchangeName") or m.get("exchangeName") or "",
            "tipo": TIPOS.get(m.get("instrumentType"), m.get("instrumentType") or ""), "meta": meta, "serie": serie}


_DESCARGAR_BASE = _descargar


def _descargar_lote(simbolos):
    """Consulta en bloques de hasta 80 símbolos vía `/v7/finance/quote` (trae regular + pre/post-mercado)."""
    out = {}
    xs = [s for s in dict.fromkeys(simbolos) if s]
    if not xs:
        return out
    for i in range(0, len(xs), LOTE_YAHOO):
        trozo = xs[i:i + LOTE_YAHOO]
        for intento in range(2):
            crumb, cookie = _yahoo_crumb(forzar=intento > 0)
            url = f"{YAHOO}/v7/finance/quote?" + urllib.parse.urlencode({"symbols": ",".join(trozo), "crumb": crumb})
            try:
                datos = json.loads(_yahoo_get(url, 12, intentos=2, extra_headers={"Cookie": cookie} if cookie else None))
                break
            except urllib.error.HTTPError as e:
                if e.code in (401, 403) and intento == 0:
                    continue
                raise
        for q in (datos.get("quoteResponse") or {}).get("result") or []:
            sim = q.get("symbol")
            if sim:
                out[sim] = q
    return out


def _fecha_local(ts, zona):
    if zona:
        try:
            return datetime.fromtimestamp(ts, ZoneInfo(zona)).date()
        except Exception:
            pass
    return datetime.fromtimestamp(ts, timezone.utc).date()


def _actualizar_vela_lote(serie_prev, q):
    """Actualiza la vela diaria de hoy (o agrega la nueva sesión) con los datos OHLCV de `/v7/finance/quote`."""
    serie = [list(x) for x in (serie_prev or [])]
    p = q.get("regularMarketPrice")
    ts = q.get("regularMarketTime")
    if p is None or not ts:
        return serie[-520:]
    zona = q.get("exchangeTimezoneName")
    h = q.get("regularMarketDayHigh")
    l = q.get("regularMarketDayLow")
    o = q.get("regularMarketOpen")
    v = q.get("regularMarketVolume")
    c = round(float(p), 4)
    o_r = round(float(o), 4) if o is not None else None
    if serie and _fecha_local(serie[-1][0], zona) == _fecha_local(ts, zona):
        prev = serie[-1]
        serie[-1] = [prev[0], c, h if h is not None else prev[2], l if l is not None else prev[3],
                     v if v is not None else prev[4], o_r if o_r is not None else (prev[5] if len(prev) > 5 else None)]
    elif not serie or _fecha_local(ts, zona) > _fecha_local(serie[-1][0], zona):
        serie.append([int(ts), c, h if h is not None else c, l if l is not None else c, v, o_r if o_r is not None else c])
    return serie[-520:]


def _meta_desde_lote(meta_prev, q, ahora):
    """Combina el quote en lote (incluyendo pre/post-mercado) sobre `meta_prev` conservando dividendos y horarios."""
    meta = dict(meta_prev or {})
    p = q.get("regularMarketPrice")
    if p is not None:
        meta["precio"] = p
    if q.get("regularMarketPreviousClose") is not None:
        meta["previo"] = q["regularMarketPreviousClose"]
    if q.get("regularMarketChangePercent") is not None:
        meta["cambio"] = q["regularMarketChangePercent"]
    elif meta.get("precio") and meta.get("previo"):
        meta["cambio"] = (meta["precio"] / meta["previo"] - 1) * 100
    for k_dst, k_src in (("hora", "regularMarketTime"), ("max52", "fiftyTwoWeekHigh"), ("min52", "fiftyTwoWeekLow"),
                         ("max_dia", "regularMarketDayHigh"), ("min_dia", "regularMarketDayLow"),
                         ("volumen", "regularMarketVolume"), ("zona", "exchangeTimezoneName"),
                         ("estado_yahoo", "marketState"),
                         ("pre_precio", "preMarketPrice"), ("pre_cambio", "preMarketChangePercent"), ("pre_hora", "preMarketTime"),
                         ("post_precio", "postMarketPrice"), ("post_cambio", "postMarketChangePercent"), ("post_hora", "postMarketTime")):
        if k_src in q and q[k_src] is not None:
            meta[k_dst] = q[k_src]
        elif k_dst in ("pre_precio", "pre_cambio", "pre_hora", "post_precio", "post_cambio", "post_hora") and k_src in q:
            meta[k_dst] = None
    if meta.get("dividendos") is None:
        meta["dividendos"] = []
    meta["serie_completa"] = meta.get("serie_completa") or ahora
    return meta


def _fusionar_serie(previa, nueva):
    """Mezcla velas recientes (5 d) sobre la historia de 2 años sin duplicar timestamps ni perder sesiones."""
    por_ts = {x[0]: x for x in (previa or [])}
    for x in (nueva or []):
        por_ts[x[0]] = x
    return [por_ts[ts] for ts in sorted(por_ts)][-520:]


def estado_mercado(meta, ahora=None):
    """Indica si la sesión está en pre, abierto, post o cerrado según `currentTradingPeriod` y `estado_yahoo`."""
    if not meta:
        return None
    ahora = ahora or time.time()
    ini, fin = meta.get("mercado_inicio"), meta.get("mercado_cierre")
    pre_ini, pre_fin = meta.get("pre_inicio"), meta.get("pre_cierre")
    post_ini, post_fin = meta.get("post_inicio"), meta.get("post_cierre")
    zona = meta.get("zona")
    if ini and fin and (fin - ini) >= 82800:   # activos de 24 h (cripto o divisas continuas)
        return "abierto"
    if zona:
        try:
            if datetime.fromtimestamp(ahora, ZoneInfo(zona)).weekday() >= 5:
                return "cerrado"
        except Exception:
            pass
    if ini and fin:
        if ini <= ahora <= fin:
            return "abierto"
        if pre_ini and pre_fin and pre_ini < pre_fin and pre_ini <= ahora < ini:
            return "pre"
        if post_ini and post_fin and post_ini < post_fin and fin < ahora <= post_fin:
            return "post"
        if ahora < (pre_ini or ini) or (ahora - (post_fin or fin)) < 12 * 3600:
            return "cerrado"
    ey = (meta.get("estado_yahoo") or "").upper()
    if ey == "REGULAR":
        return "abierto"
    if ey == "PRE":
        return "pre"
    if ey == "POST":
        return "post"
    if ey in ("CLOSED", "POSTPOST", "PREPRE"):
        return "cerrado"
    return None


def _edad_maxima(meta, actualizado, base_edad, ahora=None):
    """Extiende la vigencia de caché si la bolsa ya cerró hoy (o en fin de semana) y ya tenemos el cierre."""
    if base_edad <= 0 or not actualizado or not meta:
        return base_edad
    ahora = ahora or time.time()
    ini, fin = meta.get("mercado_inicio"), meta.get("mercado_cierre")
    if not ini or not fin or (fin - ini) >= 82800:
        return base_edad
    est = estado_mercado(meta, ahora)
    if est in ("abierto", "pre", "post"):
        return base_edad
    cierre_ref = max(fin, meta.get("post_cierre") or 0)
    if est == "cerrado" and actualizado >= cierre_ref:
        zona = meta.get("zona")
        if zona:
            try:
                if datetime.fromtimestamp(ahora, ZoneInfo(zona)).weekday() >= 5:
                    return max(base_edad, COTIZACION_FINDE)
            except Exception:
                pass
        if (ahora - cierre_ref) < 12 * 3600:
            return max(base_edad, COTIZACION_CERRADO)
    inicio_ref = min(ini, meta.get("pre_inicio") or ini)
    if est == "cerrado" and ahora < inicio_ref and (inicio_ref - ahora) > 1800 and (ahora - actualizado) < 1800:
        return max(base_edad, 1800)
    return base_edad


def info(simbolo):
    r = fila("SELECT * FROM accion_info WHERE simbolo=?", (simbolo,))
    if not r:
        return None
    for k in ("meta", "serie", "relaciones"):
        r[k] = json.loads(r[k]) if r.get(k) else None
    return r


def _plan_cotizar(simbolos, max_edad=COTIZACION_VIGENTE, forzar=False, ahora=None):
    """Determina qué símbolos necesitan descarga y si basta el rango incremental de 5 días o el completo de 2 años."""
    ahora = ahora or time.time()
    viejos, cache = [], {}
    for s in dict.fromkeys(simbolos):
        r = fila("SELECT actualizado, meta, serie FROM accion_info WHERE simbolo=?", (s,))
        meta_prev = json.loads(r["meta"]) if r and r.get("meta") else {}
        serie_prev = json.loads(r["serie"]) if r and r.get("serie") else []
        act = (r["actualizado"] if r else 0) or 0
        edad_tope = 0 if forzar else _edad_maxima(meta_prev, act, max_edad, ahora)
        if not r or not act or (ahora - act) > edad_tope:
            completa_ts = meta_prev.get("serie_completa") or 0
            reciente = len(serie_prev) >= 20 and meta_prev.get("dividendos") is not None and (ahora - completa_ts) < 86400
            viejos.append(s)
            cache[s] = ("5d", meta_prev, serie_prev) if reciente else ("2y", meta_prev, serie_prev)
    return viejos, cache


def necesita_cotizar(simbolos, max_edad=COTIZACION_VIGENTE, forzar=False):
    return _plan_cotizar(simbolos, max_edad=max_edad, forzar=forzar)[0]


def cotizar(simbolos, max_edad=COTIZACION_VIGENTE, forzar=False, progreso_cb=None):
    """Actualiza (en paralelo, sin duplicar descargas en vuelo) los símbolos vencidos. Devuelve {símbolo: error}.
    Si la historia de 2 años tiene menos de 24 h, descarga solo 5 días para ahorrar ancho de banda y evitar bloqueos."""
    ahora = time.time()
    viejos, cache = _plan_cotizar(simbolos, max_edad=max_edad, forzar=forzar, ahora=ahora)
    errores = {}
    if not viejos:
        return errores

    mios, ajenos = [], []
    with _vuelo_lock:
        for s in viejos:
            ev = _en_vuelo.get(s)
            if ev is not None:
                ajenos.append((s, ev))
            else:
                ev = threading.Event()
                _en_vuelo[s] = ev
                mios.append((s, ev))

    def uno(s):
        rango, _, _ = cache[s]
        try:
            return s, rango, _descargar(s, rango)
        except Exception as e:
            return s, rango, e

    hechas = 0
    if mios:
        total_mios = len(mios)
        por_ev = {s: ev for s, ev in mios}
        usar_lote = _descargar is _DESCARGAR_BASE
        lote_5d = [s for s, _ in mios if usar_lote and cache[s][0] == "5d"]
        individuales = [(s, ev) for s, ev in mios if not (usar_lote and cache[s][0] == "5d")]
        try:
            if lote_5d:
                try:
                    quotes = _descargar_lote(lote_5d)
                except Exception:
                    quotes = {}
                for s in lote_5d:
                    q = quotes.get(s)
                    if not q or q.get("regularMarketPrice") is None:
                        individuales.append((s, por_ev[s]))
                        continue
                    _, meta_prev, serie_prev = cache[s]
                    meta = _meta_desde_lote(meta_prev, q, ahora)
                    serie = _actualizar_vela_lote(serie_prev, q)
                    nombre = q.get("longName") or q.get("shortName") or s
                    moneda = q.get("currency") or ""
                    bolsa = q.get("fullExchangeName") or q.get("exchangeName") or ""
                    tipo = TIPOS.get(q.get("quoteType"), q.get("quoteType") or "")
                    ejecutar("""INSERT INTO accion_info(simbolo,nombre,moneda,bolsa,tipo,meta,serie,actualizado)
                                VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(simbolo) DO UPDATE SET nombre=excluded.nombre,
                                moneda=excluded.moneda, bolsa=excluded.bolsa, tipo=excluded.tipo, meta=excluded.meta,
                                serie=excluded.serie, actualizado=excluded.actualizado""",
                             (s, nombre, moneda, bolsa, tipo, json.dumps(meta), json.dumps(serie), time.time()))
                    _errores_recientes.pop(s, None)
                    ev = por_ev[s]
                    with _vuelo_lock:
                        _en_vuelo.pop(s, None)
                    ev.set()
                    hechas += 1
                    if progreso_cb:
                        progreso_cb(hechas, total_mios, s)

            ok_2y = []
            if individuales:
                with ThreadPoolExecutor(min(6, len(individuales))) as ex:
                    futs = {ex.submit(uno, s): (s, ev) for s, ev in individuales}
                    for fut in as_completed(futs):
                        s, ev = futs[fut]
                        try:
                            _, rango, d = fut.result()
                        except Exception as e:
                            d = e
                            rango = cache[s][0]
                        try:
                            if isinstance(d, Exception):
                                msg = f"{type(d).__name__}: {d}"
                                errores[s] = msg
                                _errores_recientes[s] = (time.time(), msg)
                            else:
                                _, meta_prev, serie_prev = cache[s]
                                meta, serie = d["meta"], d["serie"]
                                if rango == "5d":
                                    serie = _fusionar_serie(serie_prev, serie)
                                    meta["dividendos"] = meta_prev.get("dividendos") or []
                                    meta["serie_completa"] = meta_prev.get("serie_completa") or ahora
                                    if not meta.get("previo") and len(serie) >= 2:
                                        meta["previo"] = serie[-2][1]
                                else:
                                    meta["serie_completa"] = ahora
                                    ok_2y.append((s, meta))
                                ejecutar("""INSERT INTO accion_info(simbolo,nombre,moneda,bolsa,tipo,meta,serie,actualizado)
                                            VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(simbolo) DO UPDATE SET nombre=excluded.nombre,
                                            moneda=excluded.moneda, bolsa=excluded.bolsa, tipo=excluded.tipo, meta=excluded.meta,
                                            serie=excluded.serie, actualizado=excluded.actualizado""",
                                         (s, d["nombre"], d["moneda"], d["bolsa"], d["tipo"], json.dumps(meta),
                                          json.dumps(serie), time.time()))
                                _errores_recientes.pop(s, None)
                        finally:
                            with _vuelo_lock:
                                _en_vuelo.pop(s, None)
                            ev.set()
                            hechas += 1
                            if progreso_cb:
                                progreso_cb(hechas, total_mios, s)
            if ok_2y and usar_lote:
                try:
                    quotes = _descargar_lote([s for s, _ in ok_2y])
                    for s, meta_2y in ok_2y:
                        if s in quotes:
                            meta_e = _meta_desde_lote(meta_2y, quotes[s], ahora)
                            ejecutar("UPDATE accion_info SET meta=? WHERE simbolo=?", (json.dumps(meta_e), s))
                except Exception:
                    pass
        finally:
            with _vuelo_lock:
                for s, ev in mios:
                    if _en_vuelo.get(s) is ev:
                        _en_vuelo.pop(s, None)
                    ev.set()

    for s, ev in ajenos:
        ev.wait(timeout=20)
        err = _errores_recientes.get(s)
        if err and time.time() - err[0] < 60:
            errores[s] = err[1]
    return errores


def estado_refresco(usuario):
    with _refresco_lock:
        st = dict(_refrescos.get(usuario) or {})
    return {"corriendo": bool(st.get("corriendo")), "total": st.get("total", 0),
            "hechas": st.get("hechas", 0), "errores": len(st.get("errores") or {}),
            "cooldown": max(0, round(REFRESCO_COOLDOWN - (time.time() - (st.get("forzado_ts") or 0))))}


def refrescar_async(usuario, simbolos, max_edad=COTIZACION_VIGENTE, forzar=False, al_terminar=None):
    """Lanza la actualización de precios en segundo plano sin bloquear la respuesta HTTP."""
    ahora = time.time()
    with _refresco_lock:
        act = _refrescos.get(usuario) or {}
        if act.get("corriendo"):
            return {"corriendo": True, "total": act.get("total", 0), "hechas": act.get("hechas", 0), "omitido": True}
        if forzar and ahora - (act.get("forzado_ts") or 0) < REFRESCO_COOLDOWN:
            return {"corriendo": False, "total": 0, "hechas": 0, "omitido": True,
                    "cooldown": round(REFRESCO_COOLDOWN - (ahora - act["forzado_ts"]))}

    pend = necesita_cotizar(simbolos, max_edad=max_edad, forzar=forzar)
    if not pend:
        return {"corriendo": False, "total": 0, "hechas": 0}

    with _refresco_lock:
        act = _refrescos.get(usuario) or {}
        if act.get("corriendo"):
            return {"corriendo": True, "total": act.get("total", 0), "hechas": act.get("hechas", 0), "omitido": True}
        _refrescos[usuario] = {"corriendo": True, "total": len(pend), "hechas": 0,
                               "forzado_ts": ahora if forzar else (act.get("forzado_ts") or 0),
                               "errores": {}}

    def prog(hechas, total, _s):
        with _refresco_lock:
            if usuario in _refrescos:
                _refrescos[usuario]["hechas"] = hechas
                _refrescos[usuario]["total"] = total

    def correr():
        errs = {}
        try:
            errs = cotizar(pend, max_edad=max_edad, forzar=forzar, progreso_cb=prog)
            if al_terminar:
                al_terminar()
        except Exception:
            pass
        finally:
            with _refresco_lock:
                prev = _refrescos.get(usuario) or {}
                _refrescos[usuario] = {"corriendo": False, "total": len(pend), "hechas": prev.get("hechas", len(pend)),
                                       "forzado_ts": prev.get("forzado_ts", 0), "errores": errs, "fin": time.time()}

    threading.Thread(target=correr, daemon=True).start()
    return {"corriendo": True, "total": len(pend), "hechas": 0}


def completar_sector(simbolo):
    """Sector e industria (solo vienen en la búsqueda): se piden una vez."""
    r = fila("SELECT sector FROM accion_info WHERE simbolo=?", (simbolo,))
    if r and r["sector"]:
        return
    x = next((x for x in buscar(simbolo) if x["simbolo"].upper() == simbolo.upper()), None)
    if x:
        sec = normalizar_sector(x["sector"], simbolo) or "-"
        ejecutar("UPDATE accion_info SET sector=?, industria=? WHERE simbolo=?",
                 (sec, x["industria"], simbolo))


SECTORES_ESTANDAR = (
    "Servicios públicos",
    "Industria",
    "Tecnología",
    "Energía",
    "Servicios financieros",
    "Materiales básicos",
    "Consumo discrecional",
    "Consumo básico",
    "Salud",
    "Servicios de comunicación",
    "Bienes raíces",
    "ETF / Índice",
)

_SECTOR_ALIAS = {
    "utilities": "Servicios públicos",
    "servicios publicos": "Servicios públicos",
    "servicios públicos": "Servicios públicos",
    "industrials": "Industria",
    "industria": "Industria",
    "productos industriales": "Industria",
    "energy": "Energía",
    "energia": "Energía",
    "energía": "Energía",
    "technology": "Tecnología",
    "tecnologia": "Tecnología",
    "tecnología": "Tecnología",
    "financial services": "Servicios financieros",
    "servicios financieros": "Servicios financieros",
    "basic materials": "Materiales básicos",
    "materiales basicos": "Materiales básicos",
    "materiales básicos": "Materiales básicos",
    "consumer cyclical": "Consumo discrecional",
    "consumo discrecional": "Consumo discrecional",
    "consumer defensive": "Consumo básico",
    "consumo basico": "Consumo básico",
    "consumo básico": "Consumo básico",
    "healthcare": "Salud",
    "salud": "Salud",
    "communication services": "Servicios de comunicación",
    "servicios de comunicacion": "Servicios de comunicación",
    "servicios de comunicación": "Servicios de comunicación",
    "real estate": "Bienes raíces",
    "bienes raices": "Bienes raíces",
    "bienes raíces": "Bienes raíces",
    "etf / indice": "ETF / Índice",
    "etf / índice": "ETF / Índice",
}


def normalizar_sector(sector, simbolo=None, tipo=None):
    """Unifica nombres de sector en español (p. ej. `Utilities` -> `Servicios públicos`, `Industrials` -> `Industria`)."""
    txt = str(sector or "").strip()
    if txt and txt != "-":
        clave = txt.lower()
        if clave in _SECTOR_ALIAS:
            return _SECTOR_ALIAS[clave]
        return txt[:60]
    if simbolo:
        sub = _energia.FUENTE_DE.get(simbolo)
        if sub and (tipo in (None, "", "acción")):
            return "Industria" if sub == "equipos" else "Servicios públicos"
    return ""


# ------------------------------------------------------------ indicadores
def _sma(c, n):
    return sum(c[-n:]) / n if len(c) >= n else None


def _rsi(c, n=14):
    if len(c) <= n:
        return None
    sube = baja = 0.0
    for i in range(1, n + 1):
        d = c[i] - c[i - 1]
        sube, baja = sube + max(d, 0), baja + max(-d, 0)
    sube, baja = sube / n, baja / n
    for i in range(n + 1, len(c)):       # suavizado de Wilder
        d = c[i] - c[i - 1]
        sube = (sube * (n - 1) + max(d, 0)) / n
        baja = (baja * (n - 1) + max(-d, 0)) / n
    return 100.0 if baja == 0 else 100 - 100 / (1 + sube / baja)


def _cuantil(xs, q):
    xs = sorted(xs)
    if not xs:
        return None
    k = (len(xs) - 1) * q
    a, b = math.floor(k), math.ceil(k)
    return xs[a] + (xs[b] - xs[a]) * (k - a)


def tasa_base(serie, dias):
    """Con qué frecuencia subió la acción en ventanas de `dias` naturales (≈ días de bolsa) en los 2 años
    guardados, y entre qué rendimientos terminó el 80 % de esas ventanas. Es la referencia honesta: un pronóstico
    que no la supera no aporta nada."""
    c = [x[1] for x in serie]
    h = max(1, round(dias * 252 / 365))
    rend = [c[i + h] / c[i] - 1 for i in range(len(c) - h)]
    if len(rend) < 20:
        return None
    return {"dias": dias, "ventanas": len(rend), "p_sube": round(100 * sum(r > 0 for r in rend) / len(rend), 1),
            "p10": _cuantil(rend, .1) * 100, "p50": _cuantil(rend, .5) * 100, "p90": _cuantil(rend, .9) * 100}


def indicadores(i):
    """Todo lo que se calcula del precio, sin IA. `i` = info(simbolo)."""
    serie = (i or {}).get("serie") or []
    c = [x[1] for x in serie]
    if len(c) < 5:
        return None
    precio = (i.get("meta") or {}).get("precio") or c[-1]

    def rend(n):
        return (precio / c[-1 - n] - 1) * 100 if len(c) > n else None
    logr = [math.log(c[k] / c[k - 1]) for k in range(1, len(c)) if c[k - 1] > 0 and c[k] > 0]
    ult = logr[-252:]
    vol = statistics.pstdev(ult) * math.sqrt(252) if len(ult) > 10 else None
    anio = c[-252:]
    m = i.get("meta") or {}
    max52, min52 = m.get("max52") or max(anio), m.get("min52") or min(anio)   # Yahoo: con máximos intradía
    pico, caida = anio[0], 0.0
    for x in anio:
        pico = max(pico, x)
        caida = min(caida, x / pico - 1)
    inicio_anio = datetime(datetime.now().year, 1, 1).timestamp()
    previo_anio = next((x[1] for x in reversed(serie) if x[0] < inicio_anio), None)
    sma20, sma50, sma200 = _sma(c, 20), _sma(c, 50), _sma(c, 200)
    rsi = _rsi(c[-120:])
    tendencia = ("alcista" if sma50 and sma200 and precio > sma50 > sma200 else
                 "bajista" if sma50 and sma200 and precio < sma50 < sma200 else "mixta")
    rangos = {}
    for d in HORIZONTES:   # rango estadístico (lognormal, sin tendencia): dónde termina el precio 8 de cada 10 veces
        if vol:
            s = vol * math.sqrt(d / 365)
            rangos[d] = {"bajo": precio * math.exp(-1.2816 * s), "alto": precio * math.exp(1.2816 * s),
                         "base": tasa_base(serie, d), "casos": casos(serie, d, precio, vol)}
    return {"precio": precio, "rend": {"5d": rend(5), "1m": rend(21), "3m": rend(63), "6m": rend(126), "1a": rend(252),
                                       "ytd": (precio / previo_anio - 1) * 100 if previo_anio else None},
            "volatilidad": vol * 100 if vol else None, "sma20": sma20, "sma50": sma50, "sma200": sma200, "rsi": rsi,
            "max52": max52, "min52": min52, "desde_max": (precio / max52 - 1) * 100,
            "desde_min": (precio / min52 - 1) * 100, "caida_max": caida * 100, "tendencia": tendencia,
            "rangos": rangos}


# ------------------------------------------------------------------ casos: del peor al mejor
# Cinco zonas EXCLUYENTES donde puede terminar el precio (suman 100 %), en múltiplos de la desviación típica del
# horizonte s = volatilidad · √(días/365). A diferencia de los escenarios de la IA (eventos que pueden pasar a la
# vez, cada uno con su probabilidad), aquí las zonas compiten entre sí: la de mayor % es «lo más probable».
Z_BANDAS = 1.2816     # el 80 % central, igual que el cono del gráfico
BANDAS = (("peor", "Peor caso", None, -Z_BANDAS), ("pesimista", "Pesimista", -Z_BANDAS, -0.5),
          ("central", "Central", -0.5, 0.5), ("optimista", "Optimista", 0.5, Z_BANDAS),
          ("mejor", "Mejor caso", Z_BANDAS, None))


def _phi(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def _repartir(pesos, total=100):
    """Enteros que suman exactamente `total` (mayor residuo)."""
    s = sum(pesos) or 1
    brutos = [p / s * total for p in pesos]
    out = [int(b) for b in brutos]
    for k in sorted(range(len(out)), key=lambda k: brutos[k] - out[k], reverse=True)[:total - sum(out)]:
        out[k] += 1
    return out


def casos(serie, dias, precio, vol, p_sube=None):
    """Probabilidad de cada zona final del precio. `vol` = volatilidad anual (0,25 = 25 %). Mezcla 85 % lo que pasó en
    las ventanas de los últimos 2 años con 15 % de curva normal (para que ninguna zona quede en cero) y, si hay
    `p_sube` (la probabilidad final de subir, ya anclada), reparte la masa de arriba y de abajo de hoy para que
    coincida con ella."""
    c = [x[1] for x in serie or []]
    if not vol or not precio or len(c) < 40:
        return None
    s = vol * math.sqrt(dias / 365)
    h = max(1, round(dias * 252 / 365))
    zs = [math.log(c[i + h] / c[i]) / s for i in range(len(c) - h) if c[i] > 0 and c[i + h] > 0]
    cortes = (-Z_BANDAS, -0.5, 0.0, 0.5, Z_BANDAS)

    def celda(z):
        return sum(z > t for t in cortes)          # 0 peor · 1 pesimista · 2 central abajo · 3 central arriba · 4 optimista · 5 mejor
    emp = [0.0] * 6
    for z in zs:
        emp[celda(z)] += 1 / len(zs) if zs else 0
    nor = [_phi(-Z_BANDAS), _phi(-0.5) - _phi(-Z_BANDAS), _phi(0) - _phi(-0.5), _phi(0.5) - _phi(0),
           _phi(Z_BANDAS) - _phi(0.5), 1 - _phi(Z_BANDAS)]
    mezcla = [0.85 * e + 0.15 * n for e, n in zip(emp, nor)] if zs else nor
    hist = list(mezcla)
    if p_sube is not None:
        arriba = sum(mezcla[3:])
        objetivo = max(0.02, min(0.98, p_sube / 100))
        mezcla = [m * (objetivo / arriba if k >= 3 else (1 - objetivo) / (1 - arriba)) for k, m in enumerate(mezcla)]
    juntas = [mezcla[0], mezcla[1], mezcla[2] + mezcla[3], mezcla[4], mezcla[5]]
    hist5 = [hist[0], hist[1], hist[2] + hist[3], hist[4], hist[5]]
    pct, pct_h = _repartir(juntas), _repartir(hist5)
    out = []
    for (clave, nombre, z0, z1), p, ph in zip(BANDAS, pct, pct_h):
        out.append({"clave": clave, "nombre": nombre, "prob": p, "prob_estadistica": ph,
                    "desde": None if z0 is None else precio * math.exp(z0 * s),
                    "hasta": None if z1 is None else precio * math.exp(z1 * s),
                    "desde_pct": None if z0 is None else (math.exp(z0 * s) - 1) * 100,
                    "hasta_pct": None if z1 is None else (math.exp(z1 * s) - 1) * 100})
    mejor = max(range(5), key=lambda k: out[k]["prob"])
    peor = min(range(5), key=lambda k: out[k]["prob"])
    out[mejor]["marca"] = "más probable"
    out[peor]["marca"] = "menos probable"
    return {"dias": dias, "zonas": out, "ventanas": len(zs), "ajustado_a_ia": p_sube is not None}


# ------------------------------------------------------------------ velas japonesas y martillos
EXPLICACION_PATRON = {
    "martillo": ("alcista", "Cuerpo pequeño arriba y una sombra inferior larga, tras una caída: los vendedores empujaron el precio "
                 "muy abajo, pero los compradores lo devolvieron arriba. Posible fin de la caída; se confirma si la vela "
                 "siguiente cierra por encima de la del martillo."),
    "hombre colgado": ("bajista", "Misma forma del martillo pero tras una subida: aunque se recuperó, hubo vendedores fuertes. "
                       "Posible techo; solo cuenta si la vela siguiente cierra por debajo."),
    "martillo invertido": ("alcista", "Sombra superior larga y cuerpo pequeño abajo, tras una caída: los compradores probaron "
                           "subir. Es la señal más débil de las alcistas: exige confirmación al día siguiente."),
    "estrella fugaz": ("bajista", "Sombra superior larga y cuerpo pequeño abajo, tras una subida: el precio subió y fue rechazado. "
                       "Posible techo; se confirma con una vela siguiente que cierre por debajo."),
    "doji": ("neutral", "Apertura y cierre casi iguales: indecisión entre compradores y vendedores. Pesa según dónde ocurra."),
    "doji libélula": ("alcista", "Doji con una sombra inferior larga: los vendedores perdieron la pelea del día. Pesa más tras una caída."),
    "doji lápida": ("bajista", "Doji con una sombra superior larga: los compradores perdieron la pelea del día. Pesa más tras una subida."),
    "envolvente alcista": ("alcista", "Una vela verde cuyo cuerpo cubre por completo el cuerpo rojo anterior, tras una caída: "
                           "los compradores tomaron el control."),
    "envolvente bajista": ("bajista", "Una vela roja cuyo cuerpo cubre por completo el cuerpo verde anterior, tras una subida: "
                           "los vendedores tomaron el control."),
}
VENTANA_PATRON = 5      # velas hacia delante para medir qué pasó después de cada patrón en el pasado


def _ohlc(serie):
    """[(ts, apertura, máximo, mínimo, cierre)] con la apertura = cierre anterior cuando el dato viejo no la trae."""
    out = []
    for k, x in enumerate(serie):
        o = x[5] if len(x) > 5 and x[5] is not None else (serie[k - 1][1] if k else x[1])
        if x[2] is None or x[3] is None:
            continue
        out.append((x[0], o, max(x[2], o, x[1]), min(x[3], o, x[1]), x[1]))
    return out


def _detectar(v, k):
    """Nombres de patrones en la vela k de `v` (lista de _ohlc). Necesita 6 velas atrás para saber la tendencia previa."""
    if k < 6:
        return []
    _, o, h, l, c = v[k]
    rango = h - l
    if rango <= 0 or rango / max(c, 1e-9) < 0.002:
        return []
    cuerpo, inf, sup = abs(c - o), min(o, c) - l, h - max(o, c)
    previa = v[k - 1][4] / v[k - 6][4] - 1
    tend = "bajista" if previa <= -0.02 else "alcista" if previa >= 0.02 else "lateral"
    out = []
    if cuerpo <= 0.1 * rango:
        out.append("doji libélula" if inf >= 0.6 * rango and sup <= 0.1 * rango else
                   "doji lápida" if sup >= 0.6 * rango and inf <= 0.1 * rango else "doji")
    elif cuerpo <= 0.35 * rango and tend != "lateral":
        if inf >= 2 * cuerpo and sup <= 0.15 * rango:
            out.append("martillo" if tend == "bajista" else "hombre colgado")
        elif sup >= 2 * cuerpo and inf <= 0.15 * rango:
            out.append("martillo invertido" if tend == "bajista" else "estrella fugaz")
    po, pc = v[k - 1][1], v[k - 1][4]
    if tend == "bajista" and pc < po and c > o and o <= pc and c >= po:
        out.append("envolvente alcista")
    if tend == "alcista" and pc > po and c < o and o >= pc and c <= po:
        out.append("envolvente bajista")
    return out


def patrones_velas(serie, ultimas=30):
    """Patrones de velas de las últimas `ultimas` sesiones y, para cada tipo, qué pasó en este mismo activo las veces
    anteriores (a 5 sesiones): así se ve si la señal sirvió aquí o fue ruido."""
    v = _ohlc(serie or [])
    if len(v) < 20:
        return {"recientes": [], "historia": {}}
    historia, recientes = {}, []
    for k in range(6, len(v)):
        for nombre in _detectar(v, k):
            if k >= len(v) - ultimas:
                recientes.append({"ts": v[k][0], "patron": nombre, "sesgo": EXPLICACION_PATRON[nombre][0],
                                  "explicacion": EXPLICACION_PATRON[nombre][1]})
            if k + VENTANA_PATRON < len(v):
                d = historia.setdefault(nombre, {"n": 0, "subio": 0, "suma": 0.0})
                r = v[k + VENTANA_PATRON][4] / v[k][4] - 1
                d["n"] += 1
                d["subio"] += r > 0
                d["suma"] += r * 100
    hist = {n: {"n": d["n"], "sube_pct": round(100 * d["subio"] / d["n"]), "media": round(d["suma"] / d["n"], 2)}
            for n, d in historia.items()}
    for r in recientes:
        r["historia"] = hist.get(r["patron"])
    recientes.sort(key=lambda r: -r["ts"])
    return {"recientes": recientes, "historia": hist}


def velas(serie, ultimas=260):
    """Velas para el gráfico: [ts, apertura, máximo, mínimo, cierre]."""
    return [list(x) for x in _ohlc(serie or [])[-ultimas:]]


def referencia(i):
    """Índice contra el que se mide: el S&P 500, o el ETF del COLCAP para lo que cotiza en pesos colombianos."""
    return "ICOLCAP.CL" if (i or {}).get("moneda") == "COP" else "^GSPC"


def _por_dia(serie):
    return {datetime.fromtimestamp(x[0], timezone.utc).strftime("%Y-%m-%d"): x[1] for x in serie}


def frente_al_mercado(i):
    """Beta y correlación (último año de días comunes) y cuánto del movimiento de hoy es propio y no del mercado."""
    ref = referencia(i)
    if not i or i["simbolo"] == ref:
        return None
    cotizar([ref])
    r = info(ref)
    if not r or not r.get("serie") or not i.get("serie"):
        return None
    a, b = _por_dia(i["serie"]), _por_dia(r["serie"])
    dias = sorted(set(a) & set(b))[-253:]
    ra = [a[dias[k]] / a[dias[k - 1]] - 1 for k in range(1, len(dias))]
    rb = [b[dias[k]] / b[dias[k - 1]] - 1 for k in range(1, len(dias))]
    if len(ra) < 30:
        return None
    ma, mb = statistics.fmean(ra), statistics.fmean(rb)
    cov = sum((x - ma) * (y - mb) for x, y in zip(ra, rb)) / len(ra)
    var_b = statistics.pvariance(rb)
    sa, sb = statistics.pstdev(ra), statistics.pstdev(rb)
    beta = cov / var_b if var_b else None
    c_hoy, c_ref = (i.get("meta") or {}).get("cambio"), (r.get("meta") or {}).get("cambio")
    return {"referencia": ref, "nombre": r["nombre"], "beta": beta, "correlacion": cov / (sa * sb) if sa and sb else None,
            "dias": len(ra), "cambio_ref": c_ref,
            "propio": c_hoy - beta * c_ref if None not in (c_hoy, c_ref, beta) else None}


def explicar_indicadores(ind):
    """Lectura en palabras de los indicadores (para la persona y como contexto de la IA)."""
    if not ind:
        return []
    out = []
    if ind["volatilidad"] is not None:
        v = ind["volatilidad"]
        out.append(f"Volatilidad anual {v:.0f} %: " + ("muy alta (movimientos fuertes son normales)" if v > 50 else
                                                       "alta" if v > 30 else "moderada" if v > 18 else "baja"))
    if ind["rsi"] is not None:
        r = ind["rsi"]
        out.append(f"RSI {r:.0f}: " + ("sobrecompra (subió muy rápido; a menudo hace una pausa)" if r >= 70 else
                                       "sobreventa (cayó muy rápido; a veces rebota)" if r <= 30 else "zona neutral"))
    t = {"alcista": "precio sobre la media de 50 días y esta sobre la de 200: tendencia alcista",
         "bajista": "precio bajo la media de 50 días y esta bajo la de 200: tendencia bajista",
         "mixta": "las medias no marcan una tendencia clara"}[ind["tendencia"]]
    out.append(t[0].upper() + t[1:])
    out.append(f"A {abs(ind['desde_max']):.1f} % de su máximo de 52 semanas y {ind['desde_min']:+.1f} % sobre su mínimo")
    return [re.sub(r"(\d)\.(\d)", r"\1,\2", x) for x in out]   # decimales con coma, como en la interfaz


# ------------------------------------------------------------------ noticias
def _gn(consulta, idioma="es"):
    """Google Noticias (RSS de búsqueda, uso personal), últimos DIAS_NOTICIAS días."""
    loc = {"es": ("es-419", "CO", "CO:es-419"), "en": ("en-US", "US", "US:en")}[idioma]
    url = "https://news.google.com/rss/search?" + urllib.parse.urlencode(
        {"q": f"{consulta} when:{DIAS_NOTICIAS}d", "hl": loc[0], "gl": loc[1], "ceid": loc[2]})
    with _red:
        time.sleep(1.0)
        items = nt._items(_get(url))
    out = []
    for it in items[:10]:
        titulo, fuente = it["titulo"], ""
        if " - " in titulo:
            titulo, fuente = titulo.rsplit(" - ", 1)
        out.append(dict(it, titulo=titulo, fuente=fuente or "Google Noticias",
                        resumen="" if it["resumen"].startswith(titulo[:40]) else it["resumen"]))
    return out


def _yahoo_rss(simbolo):
    url = "https://feeds.finance.yahoo.com/rss/2.0/headline?" + urllib.parse.urlencode(
        {"s": simbolo, "region": "US", "lang": "en-US"})
    return [dict(it, fuente="Yahoo Finance") for it in nt._items(_get(url))[:15]]


def nombre_corto(nombre):
    n = re.sub(r"[,.]?\s+(Inc|Incorporated|Corp|Corporation|Co|Company|Ltd|Limited|plc|PLC|S\.?A\.?(\s*E\.?S\.?P\.?)?|"
               r"N\.?V\.?|AG|SE|Holdings?|Group|Class [A-C]|ADR)\.?$", "", nombre or "", flags=re.I).strip()
    n = re.sub(r"[,.]?\s+(Inc|Corp|Corporation|Holdings?|Group)\.?$", "", n, flags=re.I).strip()
    return n or nombre


def _guardar(simbolo, it, relacion, via):
    if not it.get("url") or not nt.url_publica(it["url"]):
        return 0
    pub = it.get("fecha") or time.time()
    if pub < time.time() - (DIAS_NOTICIAS + 1) * 86400 or pub > time.time() + 86400:
        return 0
    if relacion == "indirecta" and fila("SELECT 1 FROM accion_noticia WHERE simbolo=? AND url=?", (simbolo, it["url"])):
        return 0   # ya está (quizá como directa, que manda)
    c = ejecutar("""INSERT INTO accion_noticia(simbolo,url,titulo,resumen,fuente,publicada,relacion,via)
                    VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(simbolo,url) DO UPDATE SET
                    relacion=CASE WHEN excluded.relacion='directa' THEN 'directa' ELSE accion_noticia.relacion END""",
                 (simbolo, it["url"], it["titulo"][:300], (it.get("resumen") or "")[:600], it.get("fuente") or "",
                  pub, relacion, via[:120]))
    return c.rowcount


def _palabras_relacion(rel):
    """Palabras que, si aparecen en una noticia, la ligan indirectamente a la acción."""
    ps = {}
    for k, etq in PAPELES.items():
        for x in rel.get(k, []):
            n = nombre_corto(x.get("nombre", ""))
            if len(n) >= 4:
                ps[n.lower()] = f"{etq}: {n}"
    for f in rel.get("factores", []):
        for p in f.get("palabras", []):
            if len(p) >= 4:
                ps[p.lower()] = f"factor: {f.get('nombre', p)}"
    return ps


def actualizar_noticias(simbolo, forzar=False):
    """Busca noticias directas e indirectas (sin IA). Devuelve {nuevas, errores} o {omitido} si son recientes."""
    i = info(simbolo)
    if not i:
        return {"nuevas": 0, "errores": ["sin datos del símbolo"]}
    edad = time.time() - (i.get("noticias_fecha") or 0)
    if edad < (600 if forzar else NOTICIAS_VIGENTES):
        return {"nuevas": 0, "omitido": True}
    ejecutar("UPDATE accion_info SET noticias_fecha=? WHERE simbolo=?", (time.time(), simbolo))
    nombre = nombre_corto(i["nombre"])
    menciona = re.compile(r"(?<![\w])(" + re.escape(nombre.lower()) + "|" + re.escape(simbolo.lower().split(".")[0])
                          + r")(?![\w])")

    def yahoo():   # el RSS por símbolo trae también notas generales del mercado: solo es directa si la nombra
        return [dict(it, _rel="directa" if menciona.search(f"{it['titulo']} {it['resumen']}".lower()) else "indirecta")
                for it in _yahoo_rss(simbolo)]
    tareas = [("directa", f"Yahoo Finance ({simbolo})", yahoo),
              ("directa", f"«{nombre}»", lambda: _gn(f'"{nombre}"', "es")),
              ("directa", f"«{nombre}» (inglés)", lambda: _gn(f'"{nombre}" stock', "en"))]
    rel = i.get("relaciones") or {}
    for k, etq in PAPELES.items():
        for x in rel.get(k, [])[:1 if k != "competidores" else 2]:
            n = nombre_corto(x.get("nombre", ""))
            if n:
                tareas.append(("indirecta", f"{etq}: {n}", lambda n=n: _gn(f'"{n}"', "en")))
    for f in rel.get("factores", [])[:3]:
        if f.get("consulta"):
            tareas.append(("indirecta", f"factor: {f.get('nombre') or f['consulta']}",
                           lambda f=f: _gn(f["consulta"], "en")))
    nuevas, errores = 0, []
    for relacion, via, fn in tareas:
        try:
            for it in fn():
                r = it.get("_rel", relacion)
                nuevas += _guardar(simbolo, it, r, via if r == relacion else "mercado en general (Yahoo Finance)")
        except Exception as e:
            errores.append(f"{via}: {type(e).__name__}")
    # Indirectas también desde las noticias que la Academia ya descargó (medios verificados de tus áreas)
    ps = _palabras_relacion(rel)
    if ps:
        patron = re.compile(r"(?<![\w])(" + "|".join(re.escape(p) for p in sorted(ps, key=len, reverse=True)) + r")(?![\w])")
        for n in filas("""SELECT url, titulo, resumen, fuente, publicada FROM noticia WHERE tipo='noticia'
                          AND publicada>?""", (time.time() - 7 * 86400,)):
            m = patron.search(f"{n['titulo']} {n['resumen'] or ''}".lower())
            if m:
                nuevas += _guardar(simbolo, {"url": n["url"], "titulo": n["titulo"], "resumen": n["resumen"],
                                             "fuente": n["fuente"], "fecha": n["publicada"]}, "indirecta", ps[m.group(1)])
    ejecutar("DELETE FROM accion_noticia WHERE publicada<?", (time.time() - 45 * 86400,))
    return {"nuevas": nuevas, "errores": errores}


_noticias_lock = threading.Lock()
_noticias_lote = {}


def estado_noticias_lote(usuario):
    with _noticias_lock:
        d = _noticias_lote.get(usuario)
        return dict(d) if d else {"corriendo": False, "hechas": 0, "total": 0, "actual": "", "nuevas": 0, "errores": 0, "fin": None}


def actualizar_noticias_lote(usuario, simbolos=None, forzar=True):
    """Descarga en segundo plano las noticias de las acciones vigiladas (lista principal por defecto) sin usar IA."""
    with _noticias_lock:
        actual = _noticias_lote.get(usuario)
        if actual and actual.get("corriendo"):
            return {"en_curso": True, **actual}
        if simbolos is None:
            vig = lista(usuario)
            simbolos = [r["simbolo"] for r in vig if not r["grupo"]] or [r["simbolo"] for r in vig]
        simbolos = list(dict.fromkeys(simbolos))
        estado = {"corriendo": bool(simbolos), "hechas": 0, "total": len(simbolos), "actual": simbolos[0] if simbolos else "",
                  "nuevas": 0, "errores": 0, "fin": None if simbolos else time.time()}
        _noticias_lote[usuario] = estado
    if not simbolos:
        return {"en_curso": False, **estado}

    def correr():
        try:
            for idx, s in enumerate(simbolos):
                with _noticias_lock:
                    _noticias_lote[usuario]["actual"] = s
                try:
                    r = actualizar_noticias(s, forzar=forzar)
                    nuevas = int(r.get("nuevas") or 0)
                    err = len(r.get("errores") or [])
                except Exception:
                    nuevas, err = 0, 1
                with _noticias_lock:
                    st = _noticias_lote[usuario]
                    st["hechas"] = idx + 1
                    st["nuevas"] += nuevas
                    st["errores"] += err
        finally:
            with _noticias_lock:
                st = _noticias_lote[usuario]
                st["corriendo"] = False
                st["actual"] = ""
                st["fin"] = time.time()
    threading.Thread(target=correr, daemon=True).start()
    return {"en_curso": False, **estado_noticias_lote(usuario)}


def noticias(simbolo, dias=DIAS_NOTICIAS, limite=200):
    out = filas("""SELECT id, url, titulo, resumen, fuente, publicada, relacion, via, analisis FROM accion_noticia
                   WHERE simbolo=? AND publicada>? ORDER BY publicada DESC LIMIT ?""",
                (simbolo, time.time() - dias * 86400, limite))
    for n in out:
        n["analisis"] = json.loads(n["analisis"]) if n["analisis"] else None
        if n["analisis"]:   # la IA puede corregir la relación (p. ej. una «directa» que solo menciona a la empresa)
            n["relacion"] = n["analisis"].get("relacion") or n["relacion"]
    return out


# --------------------------------------------------------------------- IA
ESQUEMA_RELACIONES = {"type": "object", "properties": {
    "negocio": {"type": "string"},
    "competidores": {"type": "array", "maxItems": 5, "items": {"type": "object", "properties": {
        "nombre": {"type": "string"}, "simbolo": {"type": "string"}}, "required": ["nombre", "simbolo"]}},
    "proveedores": {"type": "array", "maxItems": 4, "items": {"type": "object", "properties": {
        "nombre": {"type": "string"}, "simbolo": {"type": "string"}, "que": {"type": "string"}},
        "required": ["nombre", "simbolo", "que"]}},
    "clientes": {"type": "array", "maxItems": 4, "items": {"type": "object", "properties": {
        "nombre": {"type": "string"}, "simbolo": {"type": "string"}, "que": {"type": "string"}},
        "required": ["nombre", "simbolo", "que"]}},
    "factores": {"type": "array", "minItems": 3, "maxItems": 6, "items": {"type": "object", "properties": {
        "nombre": {"type": "string"}, "como": {"type": "string"}, "consulta": {"type": "string"},
        "palabras": {"type": "array", "maxItems": 6, "items": {"type": "string"}}},
        "required": ["nombre", "como", "consulta", "palabras"]}}},
    "required": ["negocio", "competidores", "proveedores", "clientes", "factores"]}


def relaciones(ctx, simbolo):
    """Mapa de la empresa: de qué y de quién depende su precio (base de las noticias indirectas)."""
    i = info(simbolo)
    if not i:
        raise ValueError("símbolo sin datos")
    ctx.fase(f"Mapeando de qué depende {simbolo}")
    titulares = "\n".join(f"- {n['titulo']}" for n in noticias(simbolo, limite=12) if n["relacion"] == "directa")
    prompt = (f"Empresa/activo: {i['nombre']} (símbolo {simbolo}, {i.get('tipo') or ''}, bolsa {i.get('bolsa')}, "
              f"sector {i.get('sector') or '?'}, industria {i.get('industria') or '?'}, moneda {i.get('moneda')}).\n"
              f"Titulares recientes:\n{titulares or '(ninguno)'}\n\n"
              "Arma su mapa de relaciones para seguir las noticias que la mueven INDIRECTAMENTE:\n"
              "- negocio: 2 frases sobre cómo gana dinero.\n"
              "- competidores, proveedores clave y clientes clave reales (con su símbolo bursátil si cotizan, si no \"\").\n"
              "- factores: lo macro o sectorial que más mueve el precio (tasas de interés, dólar, petróleo, regulación, "
              "precio de un insumo, demanda de un producto…). Para cada uno: «como» (si sube X, ¿qué le pasa a la "
              "acción y por qué?), «consulta» (búsqueda corta en INGLÉS para Google Noticias) y «palabras» (2-6 "
              "palabras clave en español e inglés que aparecerían en una noticia sobre ese factor).\n"
              "Usa solo lo que sabes con seguridad; si es un índice o ETF, sus componentes principales y factores.")
    r = ctx.chat([{"role": "system", "content": "Eres analista financiero. Respondes en español, preciso y sin inventar."},
                  {"role": "user", "content": prompt}], max_tokens=2000, temperatura=0.2, esquema=ESQUEMA_RELACIONES)
    for k in ("competidores", "proveedores", "clientes"):
        for x in r.get(k, []):
            x["simbolo"] = x["simbolo"].strip().upper() if valido(x.get("simbolo", "").strip()) else ""
    ejecutar("UPDATE accion_info SET relaciones=?, relaciones_fecha=?, noticias_fecha=0 WHERE simbolo=?",
             (json.dumps(r, ensure_ascii=False), time.time(), simbolo))
    return r


ESQUEMA_CLASIFICAR = {"type": "object", "properties": {"noticias": {"type": "array", "items": {
    "type": "object", "properties": {
        "i": {"type": "integer"}, "relevante": {"type": "boolean"},
        "relacion": {"type": "string", "enum": ["directa", "indirecta"]},
        "via": {"type": "string"}, "impacto": {"type": "integer", "minimum": -2, "maximum": 2},
        "plazo": {"type": "string", "enum": ["días", "semanas", "meses"]}, "resumen": {"type": "string"}},
    "required": ["i", "relevante", "relacion", "via", "impacto", "plazo", "resumen"]}}}, "required": ["noticias"]}


def clasificar(ctx, simbolo, i, tandas=3):
    """La IA lee cada noticia nueva una vez (se guarda: sirve para todas las personas que siguen el símbolo), en
    tandas de 12 (las directas y las más recientes primero) para evitar truncar el JSON."""
    total = 0
    for _ in range(tandas):
        try:
            n = _clasificar_tanda(ctx, simbolo, i, 12)
        except ValueError:
            try:
                n = _clasificar_tanda(ctx, simbolo, i, 6)
            except ValueError:
                break
        total += n
        if n == 0:
            break
    return total


def _clasificar_tanda(ctx, simbolo, i, limite=12):
    pend = filas("""SELECT id, titulo, resumen, fuente, relacion, via FROM accion_noticia WHERE simbolo=?
                    AND analisis IS NULL AND publicada>? ORDER BY relacion='directa' DESC, publicada DESC LIMIT ?""",
                 (simbolo, time.time() - DIAS_NOTICIAS * 86400, limite))
    if not pend:
        return 0
    ctx.fase(f"Leyendo {len(pend)} noticias de {simbolo}")
    rel = i.get("relaciones") or {}
    lista = "\n".join(f"[{k}] ({n['relacion']}, vía {n['via']}) {n['titulo']} — {n['fuente']}"
                      + (f": {n['resumen'][:220]}" if n["resumen"] else "") for k, n in enumerate(pend))
    prompt = (f"Acción: {i['nombre']} ({simbolo}). Negocio: {rel.get('negocio', '?')}\n"
              f"Factores de los que depende: {'; '.join(f['nombre'] + ' → ' + f['como'] for f in rel.get('factores', []))}\n\n"
              f"NOTICIAS:\n{lista}\n\nPara CADA noticia [i]: relevante (¿puede mover el precio de esta acción?), "
              "relacion (directa si trata de la empresa misma; indirecta si la afecta por un competidor, proveedor, "
              "cliente, el sector o la economía), via (una frase: por qué camino la afecta), impacto (-2 muy negativo "
              "… +2 muy positivo para el precio; 0 si neutro o dudoso), plazo del efecto y un resumen en español de "
              "una línea. No exageres: la mayoría de noticias tienen impacto 0 o ±1.")
    r = ctx.chat([{"role": "system", "content": "Eres analista financiero riguroso. Respondes en español."},
                  {"role": "user", "content": prompt}], max_tokens=4000, temperatura=0.2, esquema=ESQUEMA_CLASIFICAR)
    hechas = 0
    for x in r.get("noticias", []):
        if 0 <= x.get("i", -1) < len(pend):
            ejecutar("UPDATE accion_noticia SET analisis=? WHERE id=?",
                     (json.dumps({k: x[k] for k in ("relevante", "relacion", "via", "impacto", "plazo", "resumen")},
                                 ensure_ascii=False), pend[x["i"]]["id"]))
            hechas += 1
    return hechas


ESQUEMA_PRONOSTICO = {"type": "object", "properties": {
    "resumen": {"type": "string"},
    "sesgo": {"type": "string", "enum": ["alcista", "bajista", "neutral"]},
    "p_sube": {"type": "number", "minimum": 0, "maximum": 100},
    "escenarios": {"type": "array", "minItems": 4, "maxItems": 6, "items": {"type": "object", "properties": {
        "titulo": {"type": "string"}, "que_pasaria": {"type": "string"},
        "direccion": {"type": "string", "enum": ["sube", "baja", "lateral"]},
        "caso": {"type": "string", "enum": [b[0] for b in BANDAS]},
        "probabilidad": {"type": "integer", "minimum": 0, "maximum": 100},
        "por_que": {"type": "string"}, "noticias": {"type": "array", "maxItems": 5, "items": {"type": "integer"}},
        "confirma": {"type": "string"}, "descarta": {"type": "string"}},
        "required": ["titulo", "que_pasaria", "direccion", "caso", "probabilidad", "por_que", "noticias", "confirma",
                     "descarta"]}},
    "catalizadores": {"type": "array", "maxItems": 5, "items": {"type": "object", "properties": {
        "evento": {"type": "string"}, "cuando": {"type": "string"}, "efecto": {"type": "string"}},
        "required": ["evento", "cuando", "efecto"]}},
    "a_favor": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
    "en_contra": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
    "vigilar": {"type": "array", "maxItems": 5, "items": {"type": "string"}},
    "aprender": {"type": "array", "maxItems": 4, "items": {"type": "string"}}},
    "required": ["resumen", "sesgo", "p_sube", "escenarios", "catalizadores", "a_favor", "en_contra", "vigilar",
                 "aprender"]}


def _fmt(x, d=1):
    return "?" if x is None else f"{x:+.{d}f} %"


def _sanear_pronostico(dato):
    """Acota probabilidades dentro de los rangos del esquema y filtra escenarios/referencias malformados."""
    if not isinstance(dato, dict):
        return dato
    out = dict(dato)
    if isinstance(out.get("p_sube"), (int, float)) and not isinstance(out.get("p_sube"), bool):
        out["p_sube"] = max(1, min(99, int(round(out["p_sube"]))))
    if isinstance(out.get("escenarios"), list):
        es = []
        for e in out["escenarios"]:
            if not isinstance(e, dict):
                continue
            ne = dict(e)
            if isinstance(ne.get("probabilidad"), (int, float)) and not isinstance(ne.get("probabilidad"), bool):
                ne["probabilidad"] = max(0, min(100, int(round(ne["probabilidad"]))))
            if isinstance(ne.get("noticias"), list):
                ne["noticias"] = [x for x in ne["noticias"] if isinstance(x, int) and not isinstance(x, bool)][:5]
            es.append(ne)
        if len(es) >= 4:
            out["escenarios"] = es[:6]
    return out


def pronosticar(ctx, usuario, simbolo, dias=30, p_usuario=None):
    dias = dias if dias in HORIZONTES else 30
    ctx.fase(f"Precios de {simbolo}")
    cotizar([simbolo], 120)
    completar_sector(simbolo)
    i = info(simbolo)
    if not i or not i.get("serie"):
        raise ValueError("no hay precios para este símbolo")
    if not i.get("relaciones") or time.time() - (i.get("relaciones_fecha") or 0) > RELACIONES_VIGENTES:
        relaciones(ctx, simbolo)
        i = info(simbolo)
    ctx.fase(f"Buscando noticias de {simbolo} y de lo que la afecta")
    actualizar_noticias(simbolo)
    clasificar(ctx, simbolo, i)
    ind = indicadores(i)
    rango = ind["rangos"].get(dias) or {}
    base = rango.get("base") or {"p_sube": 50.0, "p10": None, "p90": None, "ventanas": 0}
    ns = [n for n in noticias(simbolo) if (n["analisis"] or {}).get("relevante", True)]
    ns.sort(key=lambda n: (-abs((n["analisis"] or {}).get("impacto") or 0), -n["publicada"]))
    ns = ns[:24]
    lista = "\n".join(
        f"[{k}] {datetime.fromtimestamp(n['publicada']):%d/%m} ({n['relacion']}; {(n['analisis'] or {}).get('via') or n['via']}; "
        f"impacto {(n['analisis'] or {}).get('impacto', '?')}) {(n['analisis'] or {}).get('resumen') or n['titulo']}"
        for k, n in enumerate(ns))
    previo = fila("""SELECT creado, dias, precio, p_sube, resultado FROM accion_pronostico WHERE usuario=? AND simbolo=?
                     ORDER BY creado DESC LIMIT 1""", (usuario, simbolo))
    rel = i.get("relaciones") or {}
    m = i.get("meta") or {}
    prompt = (
        f"ACCIÓN: {i['nombre']} ({simbolo}), {i.get('bolsa')}, moneda {i.get('moneda')}. Sector {i.get('sector') or '?'}.\n"
        f"Negocio: {rel.get('negocio', '?')}\n"
        f"Factores: {'; '.join(f['nombre'] + ' → ' + f['como'] for f in rel.get('factores', []))}\n\n"
        f"PRECIO: {ind['precio']:.2f} (hoy {_fmt(m.get('cambio'), 2)}). Rendimiento 5 d {_fmt(ind['rend']['5d'])}, "
        f"1 m {_fmt(ind['rend']['1m'])}, 3 m {_fmt(ind['rend']['3m'])}, 1 año {_fmt(ind['rend']['1a'])}.\n"
        + "\n".join(f"- {x}" for x in explicar_indicadores(ind)) + "\n\n"
        f"ESTADÍSTICA (la referencia que debes respetar): en {base['ventanas']} ventanas de {dias} días de los últimos "
        f"2 años la acción subió el {base['p_sube']:.0f} % de las veces; el 80 % de las veces terminó entre "
        f"{_fmt(base['p10'])} y {_fmt(base['p90'])}. Con su volatilidad actual, el rango del 80 % para dentro de "
        f"{dias} días es {rango.get('bajo', 0):.2f} – {rango.get('alto', 0):.2f}.\n"
        + (f"Pronóstico anterior ({datetime.fromtimestamp(previo['creado']):%d/%m}, {previo['dias']} d): "
           f"P(sube) {previo['p_sube']:.0f} % desde {previo['precio']:.2f}"
           + (f"; resultado: {json.loads(previo['resultado'])}" if previo["resultado"] else "") + "\n" if previo else "")
        + f"\nNOTICIAS (directas e indirectas, ya clasificadas):\n{lista or '(no hay noticias recientes)'}\n\n"
        f"Haz un pronóstico para los próximos {dias} días:\n"
        f"- p_sube: probabilidad (1-99) de que el precio esté MÁS ALTO que hoy dentro de {dias} días. Parte de la tasa "
        f"base ({base['p_sube']:.0f} %) y muévela solo lo que justifiquen las noticias y señales (como máximo "
        f"{margen_ia(usuario, simbolo)[0]} puntos). Los mercados son difíciles de predecir: evita la falsa seguridad.\n"
        "- escenarios: 4-6 eventos concretos y verificables que podrían pasar en ese plazo (movimientos de precio, "
        "reacciones a un evento con fecha, efectos de una noticia indirecta, comportamiento de la volatilidad). NO "
        "son excluyentes ni tienen que sumar 100: cada uno lleva su propia probabilidad (1-99) de ocurrir, honesta y "
        "coherente con la estadística. «caso» = en cuál de las 5 zonas finales del precio desembocaría: peor (caída fuerte, "
        "más allá del rango del 80 %), pesimista (caída moderada), central (queda cerca de hoy), optimista (subida "
        "moderada) o mejor (subida fuerte, más allá del rango); cubre las 5 zonas, al menos un escenario en cada una. "
        "Incluye al menos uno MUY probable (≥ 70, p. ej. que el precio siga dentro del "
        "rango estadístico) y al menos uno poco probable (≤ 25). El título no lleva la etiqueta de probabilidad. "
        "«noticias» = índices [i] que lo sustentan (en los textos no escribas números de noticia entre corchetes); "
        "«confirma»/«descarta» = qué señal observable diría que se está cumpliendo o no.\n"
        "- resumen: 3-5 frases con la conclusión: qué es lo más probable, por qué (noticias directas e indirectas y "
        "estadística) y el principal riesgo.\n"
        "- catalizadores: eventos con fecha (resultados trimestrales, decisiones de tasas, lanzamientos…) si los "
        "conoces; a_favor / en_contra; vigilar (qué mirar en los próximos días); aprender (conceptos de finanzas que "
        "ayudan a entender este caso).\nTodo en español claro.")
    ctx.fase(f"Pronosticando {simbolo} a {dias} días")
    r = ctx.chat([{"role": "system", "content": "Eres analista financiero cuantitativo, prudente y calibrado. "
                                                "Respondes en español."},
                  {"role": "user", "content": prompt}], max_tokens=3500, temperatura=0.3,
                 esquema=ESQUEMA_PRONOSTICO, sanear=_sanear_pronostico)
    margen, motivo_margen = margen_ia(usuario, simbolo)
    p = max(base["p_sube"] - margen, min(base["p_sube"] + margen, r["p_sube"]))
    p = max(5, min(95, p))
    for e in r["escenarios"]:
        e["probabilidad"] = max(1, min(99, e["probabilidad"]))
        e["etiqueta"] = etiqueta(e["probabilidad"])
        e["noticias"] = [{"titulo": (ns[k]["analisis"] or {}).get("resumen") or ns[k]["titulo"], "url": ns[k]["url"],
                          "relacion": ns[k]["relacion"]} for k in e.get("noticias", []) if 0 <= k < len(ns)]
    for e in r["escenarios"]:
        if e.get("caso") not in {b[0] for b in BANDAS}:
            e["caso"] = {"sube": "optimista", "baja": "pesimista"}.get(e["direccion"], "central")
    r["escenarios"].sort(key=lambda e: -e["probabilidad"])
    r["casos"] = casos(i["serie"], dias, ind["precio"], (ind["volatilidad"] or 0) / 100, p)
    r.update({"p_sube_ia": r["p_sube"], "p_sube": p, "etiqueta": etiqueta(p) if p >= 50 else etiqueta(100 - p),
              "base": base, "rango": {"bajo": rango.get("bajo"), "alto": rango.get("alto")},
              "noticias_usadas": len(ns), "indicadores": explicar_indicadores(ind),
              "margen": margen, "margen_motivo": motivo_margen,
              "temas": temas_para(usuario, r.get("aprender", []))})
    pid = ejecutar("""INSERT INTO accion_pronostico(usuario,simbolo,creado,dias,precio,p_sube,p_usuario,datos)
                      VALUES(?,?,?,?,?,?,?,?)""",
                   (usuario, simbolo, time.time(), dias, ind["precio"], p,
                    p_usuario if p_usuario is not None else None, json.dumps(r, ensure_ascii=False))).lastrowid
    return {"id": pid, "simbolo": simbolo}


def margen_ia(usuario, simbolo):
    """Cuánto puede alejarse la IA de la tasa base (puntos). Empieza en 20; con 5+ semanas distintas con pronósticos
    cerrados de esta acción se ajusta a su historial (agrupa por semana para no sobrecontar ventanas diarias solapadas):
    si la IA lo hizo peor que la estadística sola, se acerca a ella (10 o 5); si lo hizo claramente mejor, gana margen (25)."""
    por_sem = {}
    for r in filas("""SELECT creado, p_sube, datos, resultado FROM accion_pronostico WHERE usuario=? AND simbolo=?
                      AND resultado IS NOT NULL ORDER BY creado DESC LIMIT 120""", (usuario, simbolo)):
        res, d = json.loads(r["resultado"]), json.loads(r["datos"] or "{}")
        base = ((d.get("base") or {}).get("p_sube") or 50) / 100
        sem = int((r["creado"] or 0) // (7 * 86400))
        por_sem.setdefault(sem, []).append((res["brier"], (base - res["subio"]) ** 2))
        if len(por_sem) >= 30:
            break
    rs = [(sum(x for x, _ in xs) / len(xs), sum(y for _, y in xs) / len(xs)) for xs in por_sem.values()]
    if len(rs) < 5:
        return 20, f"de fábrica (±20; se ajusta con 5 semanas cerradas, van {len(rs)})"
    b_ia, b_base = sum(x for x, _ in rs) / len(rs), sum(y for _, y in rs) / len(rs)
    habilidad = 1 - b_ia / b_base if b_base else 0
    m = 25 if habilidad > 0.1 else 20 if habilidad >= 0 else 10 if habilidad > -0.15 else 5
    return m, (f"±{m}: en {len(rs)} semanas cerradas la IA {'superó' if habilidad > 0 else 'no superó'} a la "
               f"estadística sola (Brier {b_ia:.3f} vs {b_base:.3f})")


def temas_para(usuario, textos, n=6):
    """Temas del currículo de la persona que explican estos conceptos (por palabras en común con el tema)."""
    import unicodedata

    def norm(t):
        t = unicodedata.normalize("NFKD", str(t).lower())
        return {w for w in re.findall(r"[a-z]{4,}", "".join(c for c in t if not unicodedata.combining(c)))
                if w not in {"para", "como", "sobre", "entre", "desde", "esta", "este", "tasa", "precio", "accion"}}
    pedidos = [norm(x) for x in textos if x]
    if not pedidos:
        return []
    puntos = {}
    for a in cur.areas(usuario).values():
        for m in a["modulos"]:
            for t in m["temas_obj"]:
                pal = norm(f"{t['t']} {t['d']}")
                mejor = max(len(q & pal) / max(1, len(q)) for q in pedidos)
                if mejor >= 0.34:
                    puntos[t["id"]] = (mejor + (0.2 if a["id"] == "finanzas" else 0), t["t"])
    return [{"id": k, "t": v[1]} for k, v in sorted(puntos.items(), key=lambda x: -x[1][0])[:n]]


# ------------------------------------------------------------------ cartera
def _par_divisa(moneda, a="COP"):
    if not moneda or moneda == a:
        return None, 1.0
    if moneda == "GBp":   # peniques de Londres: Yahoo cotiza el par en libras esterlinas (GBP)
        return f"GBP{a}=X", 0.01
    return f"{moneda}{a}=X", 1.0


def _tasa(moneda, a="COP", refrescar=True):
    par, factor = _par_divisa(moneda, a)
    if not par:
        return 1.0
    if refrescar:
        cotizar([par], 3600)
    i = info(par)
    p = ((i or {}).get("meta") or {}).get("precio")
    return p * factor if p is not None else None


def cartera(usuario, moneda="COP", refrescar=True):
    """💼 Lo que tiene la persona (acciones con cantidad): valor, ganancia, pesos por sector y por moneda, y el riesgo
    del conjunto (volatilidad de la cartera frente a la de cada acción: lo que la diversificación le ahorra)."""
    pos = [v for v in lista(usuario) if v.get("cantidad")]
    if not pos:
        return None
    filas_, series = [], {}
    for v in pos:
        i = info(v["simbolo"]) or {}
        m = i.get("meta") or {}
        tasa = _tasa(i.get("moneda"), moneda, refrescar=refrescar)
        precio = m.get("precio")
        if precio is None or tasa is None:
            continue
        valor = precio * v["cantidad"] * tasa
        costo = (v["precio_compra"] or precio) * v["cantidad"] * tasa
        ind = indicadores(i) or {}
        sec = v.get("sector_usuario") or normalizar_sector(i.get("sector"), v["simbolo"], i.get("tipo")) or "Sin sector"
        filas_.append({"simbolo": v["simbolo"], "nombre": i.get("nombre"), "moneda": i.get("moneda"),
                       "sector": sec, "cantidad": v["cantidad"],
                       "precio": precio, "precio_compra": v["precio_compra"], "valor": valor, "costo": costo,
                       "ganancia": valor - costo, "ganancia_pct": (valor / costo - 1) * 100 if costo else None,
                       "hoy": (m.get("cambio") or 0) / 100 * valor / (1 + (m.get("cambio") or 0) / 100),
                       "volatilidad": ind.get("volatilidad")})
        series[v["simbolo"]] = _por_dia(i.get("serie") or [])
    total = sum(f["valor"] for f in filas_)
    if not total:
        return None
    for f in filas_:
        f["peso"] = f["valor"] / total * 100
    agrupar = lambda k: sorted(({"nombre": n, "peso": sum(f["peso"] for f in filas_ if f[k] == n)}
                                for n in {f[k] for f in filas_}), key=lambda x: -x["peso"])
    # riesgo del conjunto: rendimientos diarios ponderados sobre la misma ventana común (o por pares si hay festivos distintos)
    riesgo = None
    if len(filas_) >= 2:
        dias = sorted(set.intersection(*(set(series[f["simbolo"]]) for f in filas_)))[-253:]
        if len(dias) >= 20:
            ret_por = {f["simbolo"]: [series[f["simbolo"]][dias[k]] / series[f["simbolo"]][dias[k - 1]] - 1
                                      for k in range(1, len(dias))] for f in filas_}
            rc = [sum(f["peso"] / 100 * ret_por[f["simbolo"]][k] for f in filas_) for k in range(len(dias) - 1)]
            vol_c = statistics.pstdev(rc) * math.sqrt(252) * 100
            vol_s = sum(f["peso"] / 100 * statistics.pstdev(ret_por[f["simbolo"]]) * math.sqrt(252) * 100 for f in filas_)
            riesgo = {"volatilidad": vol_c, "suma_individual": vol_s,
                      "ahorro": (1 - vol_c / vol_s) * 100 if vol_s else None, "dias": len(rc)}
        else:
            # Mercados con festivos distintos o un activo joven: covarianza por pares en días comunes
            rets = {}
            for f in filas_:
                ds = sorted(series[f["simbolo"]])[-253:]
                rets[f["simbolo"]] = {ds[k]: series[f["simbolo"]][ds[k]] / series[f["simbolo"]][ds[k - 1]] - 1
                                      for k in range(1, len(ds))}
            var_c = vol_s = 0.0
            n_dias = 0
            ok_pares = True
            for f1 in filas_:
                w1, r1 = f1["peso"] / 100, rets[f1["simbolo"]]
                if len(r1) < 15:
                    ok_pares = False
                    break
                vol_s += w1 * statistics.pstdev(r1.values()) * math.sqrt(252) * 100
                for f2 in filas_:
                    w2, r2 = f2["peso"] / 100, rets[f2["simbolo"]]
                    com = sorted(set(r1) & set(r2))
                    if len(com) < 15:
                        ok_pares = False
                        break
                    n_dias = max(n_dias, len(com))
                    v1, v2 = [r1[d] for d in com], [r2[d] for d in com]
                    m1, m2 = statistics.fmean(v1), statistics.fmean(v2)
                    cov = sum((x - m1) * (y - m2) for x, y in zip(v1, v2)) / len(com)
                    var_c += w1 * w2 * cov
                if not ok_pares:
                    break
            if ok_pares and var_c >= 0:
                vol_c = math.sqrt(var_c * 252) * 100
                riesgo = {"volatilidad": vol_c, "suma_individual": vol_s,
                          "ahorro": (1 - vol_c / vol_s) * 100 if vol_s else None, "dias": n_dias}
    costo = sum(f["costo"] for f in filas_)
    mayor = max(filas_, key=lambda f: f["peso"])
    avisos = []
    if mayor["peso"] > 40:
        avisos.append(f"{mayor['simbolo']} es el {mayor['peso']:.0f} % de la cartera: si le va mal, arrastra todo.")
    sect = agrupar("sector")
    if len(filas_) > 1 and sect[0]["peso"] > 60:
        avisos.append(f"El {sect[0]['peso']:.0f} % está en un solo sector ({sect[0]['nombre']}).")
    mon = agrupar("moneda")
    if len(mon) == 1 and len(filas_) > 1:
        avisos.append(f"Todo está en {mon[0]['nombre']}: no hay diversificación por moneda.")
    return {"moneda": moneda, "total": total, "costo": costo, "ganancia": total - costo,
            "ganancia_pct": (total / costo - 1) * 100 if costo else None, "hoy": sum(f["hoy"] for f in filas_),
            "posiciones": sorted(filas_, key=lambda f: -f["valor"]), "sectores": sect, "monedas": mon,
            "riesgo": riesgo, "avisos": avisos}


# ------------------------------------------------------- aprender del resultado
def evaluar(usuario, refrescar=True):
    """Cierra los pronósticos vencidos con el precio real. Devuelve cuántos cerró."""
    vencidos = filas("""SELECT * FROM accion_pronostico WHERE usuario=? AND resultado IS NULL
                        AND creado + dias*86400 <= ?""", (usuario, time.time()))
    if not vencidos:
        return 0
    if refrescar:
        cotizar({v["simbolo"] for v in vencidos}, 3600)
    hechos = 0
    for v in vencidos:
        i = info(v["simbolo"])
        meta_dia = datetime.fromtimestamp(v["creado"] + v["dias"] * 86400).date()
        final = next((x for x in (i or {}).get("serie") or [] if datetime.fromtimestamp(x[0]).date() >= meta_dia), None)
        if not final:
            continue
        subio = final[1] > v["precio"]
        d = json.loads(v["datos"] or "{}")
        rango = d.get("rango") or {}
        res = {"precio_final": final[1], "fecha": final[0], "cambio": (final[1] / v["precio"] - 1) * 100,
               "subio": subio, "acierto": (v["p_sube"] >= 50) == subio,
               "brier": round((v["p_sube"] / 100 - subio) ** 2, 4),
               "dentro_rango": bool(rango.get("bajo") and rango["bajo"] <= final[1] <= rango["alto"])}
        if v["p_usuario"] is not None:
            res["brier_usuario"] = round((v["p_usuario"] / 100 - subio) ** 2, 4)
            res["acierto_usuario"] = (v["p_usuario"] >= 50) == subio
        ejecutar("UPDATE accion_pronostico SET resultado=? WHERE id=?", (json.dumps(res), v["id"]))
        hechos += 1
    return hechos


def calibracion(usuario):
    """¿Sirven los pronósticos? Brier medio (0 = perfecto, 0,25 = lanzar una moneda) de la IA, de la tasa base y de la persona."""
    filas_ = filas("SELECT dias, datos, resultado FROM accion_pronostico WHERE usuario=? AND resultado IS NOT NULL", (usuario,))
    if not filas_:
        return {"n": 0}
    rs, b_base, por_h = [], [], {}
    for row in filas_:
        r = json.loads(row["resultado"])
        d = json.loads(row["datos"] or "{}")
        p_base = ((d.get("base") or {}).get("p_sube") or 50) / 100
        bb = (p_base - r["subio"]) ** 2
        b_base.append(bb)
        rs.append(r)
        h = str(row["dias"] or 30)
        g = por_h.setdefault(h, {"n": 0, "aciertos": 0, "brier": 0.0, "brier_base": 0.0})
        g["n"] += 1
        g["aciertos"] += int(bool(r["acierto"]))
        g["brier"] += r["brier"]
        g["brier_base"] += bb
    for g in por_h.values():
        g["brier"] = round(g["brier"] / g["n"], 3)
        g["brier_base"] = round(g["brier_base"] / g["n"], 3)
    out = {"n": len(rs), "aciertos": sum(r["acierto"] for r in rs),
           "brier": round(sum(r["brier"] for r in rs) / len(rs), 3),
           "brier_base": round(sum(b_base) / len(b_base), 3),
           "dentro_rango": round(100 * sum(r["dentro_rango"] for r in rs) / len(rs)),
           "por_horizonte": por_h}
    tuyos = [r for r in rs if "brier_usuario" in r]
    if tuyos:
        out.update({"n_usuario": len(tuyos), "aciertos_usuario": sum(r["acierto_usuario"] for r in tuyos),
                    "brier_usuario": round(sum(r["brier_usuario"] for r in tuyos) / len(tuyos), 3),
                    "brier_ia_mismos": round(sum(r["brier"] for r in tuyos) / len(tuyos), 3)})
    return out


def pronosticos(usuario, simbolo, n=12):
    out = []
    for r in filas("""SELECT * FROM accion_pronostico WHERE usuario=? AND simbolo=? ORDER BY creado DESC LIMIT ?""",
                   (usuario, simbolo, n)):
        r["datos"] = json.loads(r["datos"] or "{}")
        r["resultado"] = json.loads(r["resultado"]) if r["resultado"] else None
        out.append(r)
    return out


# ---------------------------------------------------------- lista y alertas
def lista(usuario):
    return filas("SELECT * FROM accion_vigilada WHERE usuario=? ORDER BY orden, agregada", (usuario,))


def simbolos_de(usuario):
    return [r["simbolo"] for r in lista(usuario)]


# ------------------------------------------------------------------ dividendos y cómo se ve la lista
VISTA_OPCIONES = {
    "agrupar": ("tema", "subtema", "dividendos", "colombia", "sector", "pais", "moneda", "ninguno"),      # primer nivel
    "subagrupar": ("subtema", "dividendos", "colombia", "pais", "sector", "moneda", "ninguno"),            # segundo nivel
    "orden": ("manual", "dividendo", "cambio", "nombre"),
    "dividendo_meses": (12, 24),
    "abiertos": ("primero", "todos", "ninguno"),
}
VISTA_BASE = {"agrupar": "tema", "subagrupar": "subtema", "orden": "manual", "dividendo_meses": 12,
              "abiertos": "primero", "mostrar_dividendo": True}

# Valores extranjeros verificados en el Mercado Global Colombiano (MGC) de la bvc (sufijo CO estandarizado, feb-2026).
MGC_BVC = {
    "GEV": ("GEVCO", "GE Vernova Inc."),
    "VOO": ("VOOCO", "Vanguard S&P 500 ETF"),
    "CSPX": ("CSPXCO", "iShares Core S&P 500 UCITS ETF"),
    "CSPX.L": ("CSPXCO", "iShares Core S&P 500 UCITS ETF"),
    "NVDA": ("NVDACO", "NVIDIA Corp."),
    "AAPL": ("AAPLCO", "Apple Inc."),
    "AMZN": ("AMZNCO", "Amazon.com Inc."),
    "GOOGL": ("GOOGLCO", "Alphabet Inc."),
    "MSFT": ("MSFTCO", "Microsoft Corp."),
    "TSLA": ("TSLACO", "Tesla Inc."),
    "META": ("METACO", "Meta Platforms Inc."),
    "NU": ("NUCO", "Nu Holdings Ltd."),
    "PBR": ("PBRCO", "Petrobras"),
}
BROKERS_BVC = (
    {"nombre": "trii", "entidad": "Acciones & Valores SCB", "moneda": "COP", "ruta": "BVC / MGC"},
    {"nombre": "e-trading Bancolombia", "entidad": "Valores Bancolombia SCB", "moneda": "COP", "ruta": "BVC / MGC"},
    {"nombre": "Corredores Davivienda", "entidad": "Davivienda Corredores SCB", "moneda": "COP", "ruta": "BVC / MGC"},
    {"nombre": "Credicorp Capital", "entidad": "Credicorp Capital Colombia SCB", "moneda": "COP", "ruta": "BVC / MGC"},
    {"nombre": "Casa de Bolsa", "entidad": "Casa de Bolsa SCB (Grupo Aval)", "moneda": "COP", "ruta": "BVC / MGC"},
    {"nombre": "BTG Pactual", "entidad": "BTG Pactual Colombia SCB", "moneda": "COP", "ruta": "BVC / MGC"},
)
BROKERS_EEUU_CO = (
    {"nombre": "trii (sección EE. UU.)", "entidad": "Alianza con Acciones & Valores SCB", "moneda": "USD",
     "ruta": "NYSE / NASDAQ (permite fracciones)"},
    {"nombre": "tyba", "entidad": "Credicorp Capital Colombia + Credicorp Capital LLC", "moneda": "USD",
     "ruta": "NYSE / NASDAQ"},
)


def tiene_estrella(v, simbolo=None):
    """Estrella explícita de la persona si la tocó (`estrella` 0/1); si nunca la tocó (`None`), hereda el núcleo."""
    if not v:
        return False
    if v.get("estrella") is not None:
        return bool(v["estrella"])
    s = simbolo or v.get("simbolo")
    fam = _familia_de(s)
    return bool(fam and s in (fam.get("nucleo") or []))


def alternar_estrella(usuario, simbolo, valor=None):
    """Pone o quita la estrella (⭐) en una acción vigilada. Devuelve el nuevo estado booleano."""
    v = fila("SELECT simbolo, estrella FROM accion_vigilada WHERE usuario=? AND simbolo=?", (usuario, simbolo))
    if not v:
        raise ValueError("esa acción no está en tu lista")
    nuevo = (not tiene_estrella(v, simbolo)) if valor is None else bool(valor)
    ejecutar("UPDATE accion_vigilada SET estrella=? WHERE usuario=? AND simbolo=?",
             (1 if nuevo else 0, usuario, simbolo))
    return nuevo


def disponibilidad_colombia(simbolo, i=None):
    """Indica si el activo se puede comprar desde Colombia con un broker local y por cuál ruta/moneda."""
    s = (simbolo or "").strip().upper() if not (simbolo or "").startswith("^") else simbolo.strip()
    tipo = (i or {}).get("tipo") or ""
    if s.endswith(".CL"):
        nemo = s[:-3]
        return {"disponible": True, "modalidad": "bvc", "etiqueta": "🇨🇴 BVC (COP)", "corto": "🇨🇴 BVC",
                "nemotecnico_co": nemo, "moneda_compra": "COP", "brokers": list(BROKERS_BVC),
                "nota": f"Cotiza directamente en la Bolsa de Valores de Colombia como «{nemo}» en pesos colombianos (COP), con custodia Deceval y vigilancia Superfinanciera."}
    if s in MGC_BVC:
        nemo, _ = MGC_BVC[s]
        brokers = list(BROKERS_BVC) + (list(BROKERS_EEUU_CO) if "." not in s else [])
        extra = " También disponible en dólares por la ruta EE. UU. de trii o tyba." if "." not in s else ""
        return {"disponible": True, "modalidad": "mgc", "etiqueta": f"🇨🇴 MGC · {nemo} (COP)",
                "corto": f"🇨🇴 MGC · {nemo}", "nemotecnico_co": nemo, "moneda_compra": "COP", "brokers": brokers,
                "nota": f"Listada en el Mercado Global Colombiano (MGC) de la bvc bajo el nemotécnico «{nemo}» en pesos colombianos (COP), sin abrir cuenta en el exterior.{extra}"}
    if s.startswith("^"):
        rep = REPRESENTANTE.get(s)
        brokers = (list(BROKERS_BVC) if s == "^GSPC" else []) + (list(BROKERS_EEUU_CO) if rep else [])
        if s == "^GSPC":
            nota = "Un índice no se compra directo, pero puedes replicarlo en COP vía MGC (VOOCO o CSPXCO) o en USD vía SPY/VOO en trii (EE. UU.) o tyba."
        elif rep:
            nota = f"Un índice no se compra directo; desde Colombia puedes replicarlo comprando el ETF {rep} vía trii (EE. UU.) o tyba en USD."
        else:
            nota = "Es un índice de referencia: no se compra directamente, sino mediante un ETF que lo replique."
        return {"disponible": False, "modalidad": "indice",
                "etiqueta": f"🧭 Índice (vía {rep})" if rep else "🧭 Índice (no operable directo)",
                "corto": "", "nemotecnico_co": "VOOCO / CSPXCO" if s == "^GSPC" else None,
                "moneda_compra": None, "brokers": brokers, "nota": nota}
    en_eeuu = ("." not in s and "=" not in s and "-" not in s) or (i or {}).get("moneda") == "USD"
    if en_eeuu and tipo in ("acción", "ETF", ""):
        return {"disponible": True, "modalidad": "eeuu", "etiqueta": "🇨🇴 Broker local → EE. UU. (USD)",
                "corto": "🇨🇴 EE. UU.", "nemotecnico_co": None, "moneda_compra": "USD",
                "brokers": list(BROKERS_EEUU_CO),
                "nota": "Cotiza en bolsa de EE. UU. (NYSE/NASDAQ) en dólares. Desde Colombia puedes comprarla (incluso fraccionada en trii) mediante plataformas ligadas a entidades vigiladas por la Superfinanciera; verifica en la app que el ticker esté habilitado y la comisión por cambio COP→USD."}
    return {"disponible": False, "modalidad": "extranjera", "etiqueta": "🌐 Solo bolsa extranjera",
            "corto": "", "nemotecnico_co": None, "moneda_compra": None, "brokers": [],
            "nota": f"Cotiza en {pais_de(s)}. No suele estar disponible directamente en brokers minoristas locales de Colombia (salvo si tiene ADR en EE. UU. o dentro de un ETF global)."}

# País de la bolsa donde cotiza el símbolo (por el sufijo de Yahoo); sin sufijo = EE. UU. salvo las excepciones.
PAIS_SUFIJO = {
    "TO": "🇨🇦 Canadá", "L": "🇬🇧 Reino Unido", "MC": "🇪🇸 España", "LS": "🇵🇹 Portugal", "MI": "🇮🇹 Italia", "PA": "🇫🇷 Francia",
    "DE": "🇩🇪 Alemania", "AS": "🇳🇱 Países Bajos", "HE": "🇫🇮 Finlandia", "VI": "🇦🇹 Austria", "BR": "🇧🇪 Bélgica", "SW": "🇨🇭 Suiza",
    "WA": "🇵🇱 Polonia", "PR": "🇨🇿 Chequia", "AT": "🇬🇷 Grecia", "RO": "🇷🇴 Rumania", "OL": "🇳🇴 Noruega",
    "CO": "🇩🇰 Dinamarca", "ST": "🇸🇪 Suecia", "T": "🇯🇵 Japón", "KS": "🇰🇷 Corea del Sur", "TW": "🇹🇼 Taiwán", "HK": "🇭🇰 Hong Kong",
    "SS": "🇨🇳 China", "SZ": "🇨🇳 China", "NS": "🇮🇳 India", "BO": "🇮🇳 India", "BK": "🇹🇭 Tailandia", "KL": "🇲🇾 Malasia",
    "JK": "🇮🇩 Indonesia", "SI": "🇸🇬 Singapur", "AX": "🇦🇺 Australia", "NZ": "🇳🇿 Nueva Zelanda", "SR": "🇸🇦 Arabia Saudita",
    "IS": "🇹🇷 Turquía", "TA": "🇮🇱 Israel", "SA": "🇧🇷 Brasil", "SN": "🇨🇱 Chile", "CL": "🇨🇴 Colombia", "MX": "🇲🇽 México",
    "LM": "🇵🇪 Perú", "BA": "🇦🇷 Argentina",
}
PAIS_EXCEPCION = {"PAM": "🇦🇷 Argentina", "EDN": "🇦🇷 Argentina", "CEPU": "🇦🇷 Argentina", "ENLT": "🇮🇱 Israel"}


def pais_de(simbolo):
    """País de la bolsa donde cotiza (no necesariamente donde opera la empresa): sufijo de Yahoo, o EE. UU."""
    if simbolo in PAIS_EXCEPCION:
        return PAIS_EXCEPCION[simbolo]
    if simbolo.startswith("^"):
        return "🌐 Índices"
    suf = simbolo.rsplit(".", 1)[1].upper() if "." in simbolo else ""
    return PAIS_SUFIJO.get(suf, "🇺🇸 Estados Unidos")


def subtema_de(simbolo):
    """Tipo de energía (renovable, nuclear, fósil, mixta, redes, equipos, almacenamiento) si es de la familia de energía."""
    return _energia.FUENTE_DE.get(simbolo)


def vista_de(usuario):
    """Cómo ve esta persona su lista de acciones (agrupar, ordenar, ventana del dividendo…); lo no válido se ignora."""
    v = dict(VISTA_BASE)
    for k, x in (kv_get(f"acciones_vista:{usuario}") or {}).items():
        if (k in VISTA_OPCIONES and x in VISTA_OPCIONES[k]) or (k == "mostrar_dividendo" and isinstance(x, bool)):
            v[k] = x
    return v


def guardar_vista(usuario, datos):
    """Guarda solo las opciones válidas (ver VISTA_OPCIONES); devuelve la vista resultante."""
    v = vista_de(usuario)
    for k, x in (datos or {}).items():
        if k in VISTA_OPCIONES:
            if x not in VISTA_OPCIONES[k]:
                raise ValueError(f"valor no válido para «{k}»")
            v[k] = x
        elif k == "mostrar_dividendo":
            if not isinstance(x, bool):
                raise ValueError("«mostrar_dividendo» debe ser verdadero o falso")
            v[k] = x
    kv_set(f"acciones_vista:{usuario}", v)
    return v


def dividendos_de(i, meses=12):
    """Lo que pagó una acción en los últimos `meses`: si paga, cuánto al año por acción, el rendimiento (anual sobre el
    precio de hoy), cuántos pagos y el último. Incluye dividendos especiales. En fondos son las distribuciones.
    `conocido` es False si aún no se bajaron sus dividendos (cotización guardada antes de esta función)."""
    m = (i or {}).get("meta") or {}
    divs = m.get("dividendos")
    if divs is None:
        return {"conocido": False, "paga": False, "anual": 0.0, "rend": None, "pagos": 0, "ultimo": None, "ultimo_monto": None}
    ahora = time.time()
    desde = ahora - meses * 30.4375 * 86400
    pagos = [(t, a) for t, a in divs if desde < t <= ahora]
    anual = sum(a for _, a in pagos) * 12 / meses
    precio = m.get("precio")
    ult = max(pagos) if pagos else None
    return {"conocido": True, "paga": bool(pagos), "anual": anual, "pagos": len(pagos),
            "rend": (anual / precio * 100) if pagos and precio else (0.0 if precio else None),
            "ultimo": ult[0] if ult else None, "ultimo_monto": ult[1] if ult else None}


def temas(usuario=None):
    """Los temas en que se pueden agrupar las acciones: familias integradas, temas propios/IA de la persona y «otras»."""
    base = [{"clave": f["clave"], "nombre": f"{f.get('icono', '')} {f['nombre']}".strip()} for f in FAMILIAS]
    conocidos = {f["clave"] for f in FAMILIAS} | {"otras"}
    if usuario:
        propios = filas("SELECT DISTINCT tema_usuario FROM accion_vigilada WHERE usuario=? AND tema_usuario IS NOT NULL AND tema_usuario!=''",
                        (usuario,))
        for r in sorted(propios, key=lambda x: x["tema_usuario"].lower()):
            t = r["tema_usuario"].strip()
            if t and t not in conocidos:
                conocidos.add(t)
                base.append({"clave": t, "nombre": f"🏷️ {t}"})
    base.append({"clave": "otras", "nombre": "📌 Otras que vigilas"})
    return base


def subtemas():
    """Los tipos de energía (segundo nivel dentro de ⚡ energía eléctrica), en el orden en que se muestran."""
    return [{"clave": k, "nombre": n} for k, n in _energia.FUENTES] + [{"clave": "sin", "nombre": "❔ Sin clasificar"}]


def clasificacion_de(v, i=None):
    """Clasificación efectiva de una acción vigilada (manual/IA de la persona o automática por defecto)."""
    s = (v or {}).get("simbolo") or ""
    i = i or {}
    fam = _familia_de(s)
    tema_auto = fam["clave"] if fam else "otras"
    sub_auto = subtema_de(s)
    sec_auto = normalizar_sector(i.get("sector"), s, i.get("tipo"))
    tema = ((v or {}).get("tema_usuario") or "").strip() or tema_auto
    sub = ((v or {}).get("subtema_usuario") or "").strip() or sub_auto
    sec = ((v or {}).get("sector_usuario") or "").strip() or sec_auto
    return {
        "tema": tema, "subtema": sub, "sector": sec, "grupo": (v or {}).get("grupo") or None,
        "tema_auto": tema_auto, "subtema_auto": sub_auto, "sector_auto": sec_auto,
        "origen": (v or {}).get("clasif_origen") or "auto",
        "motivo": (v or {}).get("clasif_motivo") or "",
    }


def clasificar_manual(usuario, simbolo, datos):
    """Guarda la clasificación y agrupación manual de una acción para `usuario` (o restaura lo automático)."""
    v = fila("SELECT * FROM accion_vigilada WHERE usuario=? AND simbolo=?", (usuario, simbolo))
    if not v:
        raise ValueError("esa acción no está en tu lista")
    d = datos or {}
    if d.get("restaurar"):
        ejecutar("""UPDATE accion_vigilada SET tema_usuario=NULL, subtema_usuario=NULL, sector_usuario=NULL,
                    clasif_origen=NULL, clasif_motivo=NULL WHERE usuario=? AND simbolo=?""", (usuario, simbolo))
        if "grupo" in d:
            g = str(d.get("grupo") or "").strip()[:40] or None
            if g is None and v.get("grupo") is not None:
                n_prin = fila("SELECT COUNT(*) n FROM accion_vigilada WHERE usuario=? AND grupo IS NULL", (usuario,))["n"]
                if n_prin >= 60:
                    raise ValueError("máximo 60 acciones vigiladas en la lista principal")
            ejecutar("UPDATE accion_vigilada SET grupo=? WHERE usuario=? AND simbolo=?", (g, usuario, simbolo))
        return clasificacion_de(fila("SELECT * FROM accion_vigilada WHERE usuario=? AND simbolo=?", (usuario, simbolo)),
                                info(simbolo))

    tema = str(d.get("tema") or "").strip()[:60] or None
    if tema == "otras":
        tema = None
    sub_in = str(d.get("subtema") or "").strip()
    validos_sub = {k for k, _ in _energia.FUENTES}
    if sub_in and sub_in not in validos_sub and sub_in != "sin":
        raise ValueError("tipo de energía no válido")
    sub = sub_in if sub_in in validos_sub else None
    sec_in = str(d.get("sector") or "").strip()[:60]
    sec = normalizar_sector(sec_in) if sec_in else None
    grupo = v.get("grupo")
    if "grupo" in d:
        g = str(d.get("grupo") or "").strip()[:40] or None
        if g is None and v.get("grupo") is not None:
            n_prin = fila("SELECT COUNT(*) n FROM accion_vigilada WHERE usuario=? AND grupo IS NULL", (usuario,))["n"]
            if n_prin >= 60:
                raise ValueError("máximo 60 acciones vigiladas en la lista principal")
        grupo = g
    motivo = str(d.get("motivo") or "").strip()[:160] or None
    tiene_override = any(x is not None for x in (tema, sub, sec))
    origen = "manual" if tiene_override else None
    ejecutar("""UPDATE accion_vigilada SET tema_usuario=?, subtema_usuario=?, sector_usuario=?, grupo=?,
                clasif_origen=?, clasif_motivo=? WHERE usuario=? AND simbolo=?""",
             (tema, sub, sec, grupo, origen, motivo, usuario, simbolo))
    return clasificacion_de(fila("SELECT * FROM accion_vigilada WHERE usuario=? AND simbolo=?", (usuario, simbolo)),
                            info(simbolo))


ESQUEMA_CLASIFICAR_ACCIONES = {"type": "object", "properties": {"acciones": {"type": "array", "items": {
    "type": "object", "properties": {
        "i": {"type": "integer"},
        "tema": {"type": "string"},
        "sector": {"type": "string"},
        "subtema": {"type": "string"},
        "motivo": {"type": "string"},
    },
    "required": ["i", "tema", "sector", "subtema", "motivo"]}}}, "required": ["acciones"]}


def clasificar_ia(ctx, usuario, simbolos=None, incluir_manuales=False, solo_pendientes=True):
    """Usa la IA local para clasificar y agrupar las acciones vigiladas de `usuario` (sin pisar las manuales salvo pedido)."""
    vig = lista(usuario)
    if simbolos:
        objetivo = set(simbolos)
        vig = [v for v in vig if v["simbolo"] in objetivo]
    elegidas = []
    for v in vig:
        if v.get("clasif_origen") == "manual" and not incluir_manuales:
            continue
        i = info(v["simbolo"]) or {}
        cl = clasificacion_de(v, i)
        if not simbolos and solo_pendientes:
            sin_tema = cl["tema"] == "otras"
            sin_sec = not cl["sector"]
            if not (sin_tema or sin_sec):
                continue
        elegidas.append((v, i, cl))
    if not elegidas:
        return {"actualizadas": 0, "omitidas": len(vig)}

    temas_act = [t["clave"] for t in temas(usuario) if t["clave"] != "otras"]
    subs_validos = {k for k, _ in _energia.FUENTES}
    actualizadas = 0
    for ini in range(0, len(elegidas), 15):
        tanda = elegidas[ini:ini + 15]
        ctx.fase(f"Clasificando acciones ({min(ini + len(tanda), len(elegidas))}/{len(elegidas)})")
        lineas = []
        for k, (v, i, cl) in enumerate(tanda):
            rel = i.get("relaciones") or {}
            negocio = (rel.get("negocio") or "")[:140]
            lineas.append(f"[{k}] {v['simbolo']} · {i.get('nombre') or v['simbolo']} · tipo={i.get('tipo') or '?'} · "
                          f"bolsa={i.get('bolsa') or '?'} · sector_actual={cl['sector'] or 'ninguno'} · "
                          f"industria={i.get('industria') or '-'} · tema_actual={cl['tema']}"
                          + (f" · negocio={negocio}" if negocio else ""))
        prompt = (
            "Clasifica y agrupa estas acciones/ETFs/índices en español.\n"
            f"Temas ya existentes en la lista: {', '.join(temas_act) or 'ninguno'}\n"
            f"Sectores estándar permitidos: {', '.join(SECTORES_ESTANDAR)}\n"
            f"Tipos de energía (solo si pertenece al sector eléctrico/energía; si no, deja \"\"): "
            f"{', '.join(k for k, _ in _energia.FUENTES)}\n\n"
            "ACCIONES:\n" + "\n".join(lineas) + "\n\n"
            "Para CADA índice [i] devuelve:\n"
            "- tema: categoría temática corta en español para agrupar en la lista (reutiliza un tema existente si encaja, "
            "p. ej. `energia` o `sp500`, o propón un nombre breve y claro como `Semiconductores e IA`, `Finanzas`, `Salud`, "
            "`Consumo`, `Colombia`). Nunca pongas `otras`.\n"
            "- sector: uno de los sectores estándar permitidos (usa `ETF / Índice` para fondos e índices).\n"
            "- subtema: clave de tipo de energía si aplica, o \"\" si no.\n"
            "- motivo: una frase corta explicando la clasificación."
        )
        r = ctx.chat([{"role": "system", "content": "Eres analista financiero. Clasificas activos con precisión y en español."},
                      {"role": "user", "content": prompt}], max_tokens=2500, temperatura=0.2,
                     esquema=ESQUEMA_CLASIFICAR_ACCIONES)
        for item in r.get("acciones", []):
            idx = item.get("i", -1)
            if not (0 <= idx < len(tanda)):
                continue
            v, i, _ = tanda[idx]
            s = v["simbolo"]
            fam = _familia_de(s)
            tema_in = str(item.get("tema") or "").strip()[:60]
            if not tema_in or tema_in.lower() == "otras" or (fam and tema_in == fam["clave"]):
                tema_u = None
            else:
                tema_u = tema_in
                if tema_u not in temas_act:
                    temas_act.append(tema_u)
            sec_u = normalizar_sector(item.get("sector"), s, i.get("tipo")) or None
            sub_in = str(item.get("subtema") or "").strip()
            sub_u = sub_in if (sub_in in subs_validos and sub_in != subtema_de(s)) else None
            motivo = str(item.get("motivo") or "").strip()[:160] or "Clasificada por IA"
            ejecutar("""UPDATE accion_vigilada SET tema_usuario=?, subtema_usuario=?, sector_usuario=?,
                        clasif_origen='ia', clasif_motivo=? WHERE usuario=? AND simbolo=?""",
                     (tema_u, sub_u, sec_u, motivo, usuario, s))
            actualizadas += 1
    return {"actualizadas": actualizadas, "revisadas": len(elegidas)}


_grupos_corriendo = threading.Lock()


def _refrescar_grupos(simbolos):
    """Precios de los grupos plegables (p. ej. los ~220 de energía): de fondo y cada 15 min como mucho, para que la
    lista principal nunca espere a cientos de descargas."""
    if not simbolos or not _grupos_corriendo.acquire(blocking=False):
        return

    def correr():
        try:
            cotizar(simbolos, 900)
        except Exception:
            pass
        finally:
            _grupos_corriendo.release()
    threading.Thread(target=correr, daemon=True).start()


def _pares_cartera(vig, moneda="COP"):
    """Pares de divisa necesarios para valorar la cartera en el mismo lote inicial."""
    pares = []
    for v in vig:
        if not v.get("cantidad"):
            continue
        i = info(v["simbolo"]) or {}
        par, _ = _par_divisa(i.get("moneda"), moneda)
        if par and par not in pares:
            pares.append(par)
    return pares


def refrescar_usuario(usuario, forzar=False, al_terminar=None):
    """Lanza en segundo plano el refresco de la lista principal, pares de cartera y grupos plegables."""
    vig = lista(usuario)
    principales = [v["simbolo"] for v in vig if not v["grupo"]]
    pares = _pares_cartera(vig)
    st = refrescar_async(usuario, principales + pares, forzar=forzar, al_terminar=al_terminar)
    _refrescar_grupos([v["simbolo"] for v in vig if v["grupo"]])
    return st


def resumen(usuario, refrescar=True, esperar=True, forzar=False, al_terminar=None):
    """La lista de la persona con precio, cambio, mini-gráfico de 30 días, último pronóstico, alertas y dividendo."""
    vista = vista_de(usuario)
    vig = lista(usuario)
    principales = [v["simbolo"] for v in vig if not v["grupo"]]
    pares = _pares_cartera(vig)
    errores = {}
    if refrescar:
        if esperar:
            errores = cotizar(principales, forzar=forzar)
            if pares:
                cotizar(pares, 3600)
        else:
            refrescar_async(usuario, principales + pares, forzar=forzar, al_terminar=al_terminar)
        _refrescar_grupos([v["simbolo"] for v in vig if v["grupo"]])
    ahora = time.time()
    out = []
    for v in vig:
        i = info(v["simbolo"]) or {}
        m = i.get("meta") or {}
        serie = i.get("serie") or []
        ult = fila("""SELECT id, creado, dias, precio, p_sube, datos FROM accion_pronostico WHERE usuario=? AND simbolo=?
                      ORDER BY creado DESC LIMIT 1""", (usuario, v["simbolo"]))
        pron = None
        if ult:
            d = json.loads(ult["datos"] or "{}")
            pron = {"id": ult["id"], "creado": ult["creado"], "dias": ult["dias"], "p_sube": ult["p_sube"],
                    "sesgo": d.get("sesgo"), "etiqueta": d.get("etiqueta"),
                    "top": (d.get("escenarios") or [{}])[0].get("titulo")}
        nuevas = fila("""SELECT COUNT(*) n FROM accion_noticia WHERE simbolo=? AND publicada>? AND
                         COALESCE(json_extract(analisis,'$.relevante'),1)""",
                      (v["simbolo"], max(v["visto"] or 0, ahora - 3 * 86400)))["n"]
        cl = clasificacion_de(v, i)
        dv = dividendos_de(i, vista["dividendo_meses"])
        col = disponibilidad_colombia(v["simbolo"], i)
        err = errores.get(v["simbolo"])
        if not err:
            rec = _errores_recientes.get(v["simbolo"])
            if rec and (ahora - rec[0]) < 300 and (i.get("actualizado") or 0) < rec[0]:
                err = rec[1]
        out.append({"simbolo": v["simbolo"], "nombre": i.get("nombre") or v["simbolo"], "moneda": i.get("moneda"),
                    "tema": cl["tema"], "nucleo": tiene_estrella(v, v["simbolo"]),
                    "subtema": cl["subtema"], "pais": pais_de(v["simbolo"]), "colombia": col,
                    "sector": cl["sector"], "clasif_origen": cl["origen"], "clasif_motivo": cl["motivo"],
                    "dividendo": dv,
                    "bolsa": i.get("bolsa"), "tipo": i.get("tipo"), "grupo": v["grupo"],
                    "precio": m.get("precio"), "cambio": m.get("cambio"),
                    "hora": m.get("hora"), "actualizado": i.get("actualizado"),
                    "estado_mercado": estado_mercado(m, ahora),
                    "pre_precio": m.get("pre_precio"), "pre_cambio": m.get("pre_cambio"), "pre_hora": m.get("pre_hora"),
                    "post_precio": m.get("post_precio"), "post_cambio": m.get("post_cambio"), "post_hora": m.get("post_hora"),
                    "spark": [x[1] for x in serie[-30:]], "nota": v["nota"],
                    "alerta_arriba": v["alerta_arriba"], "alerta_abajo": v["alerta_abajo"], "alerta_pct": v["alerta_pct"],
                    "cantidad": v.get("cantidad"), "precio_compra": v.get("precio_compra"),
                    "alertas": alertas_de(v, m), "pronostico": pron, "noticias_nuevas": nuevas,
                    "error": err})
    return out


def noticias_fuertes(simbolo, horas=24, limite=2):
    """Noticias relevantes de impacto ±2 (según la IA) de las últimas horas (máx. `limite` distintas por símbolo)."""
    crudo = filas("""SELECT id, titulo, url, json_extract(analisis,'$.impacto') impacto, json_extract(analisis,'$.resumen') resumen
                     FROM accion_noticia WHERE simbolo=? AND publicada>? AND json_extract(analisis,'$.relevante')
                     AND abs(json_extract(analisis,'$.impacto'))=2 ORDER BY publicada DESC LIMIT 10""",
                  (simbolo, time.time() - horas * 3600))
    out, vistos = [], set()
    for n in crudo:
        clave = re.sub(r"\W+", " ", (n["resumen"] or n["titulo"] or "").lower()).strip()[:45]
        if clave in vistos:
            continue
        vistos.add(clave)
        out.append(n)
        if len(out) >= limite:
            break
    return out


def alertas_de(v, m):
    out = [{"tipo": f"noticia:{n['id']}", "texto": f"noticia {'muy positiva' if n['impacto'] > 0 else 'muy negativa'}: "
            f"{(n['resumen'] or n['titulo'])[:140]}", "url": n["url"]} for n in noticias_fuertes(v["simbolo"])]
    p, c = m.get("precio"), m.get("cambio")
    if p is None:
        return out
    if v["alerta_arriba"] and p >= v["alerta_arriba"]:
        out.append({"tipo": "arriba", "texto": f"superó {v['alerta_arriba']:g}"})
    if v["alerta_abajo"] and p <= v["alerta_abajo"]:
        out.append({"tipo": "abajo", "texto": f"bajó de {v['alerta_abajo']:g}"})
    if c is not None and v["alerta_pct"] and abs(c) >= v["alerta_pct"]:
        out.append({"tipo": "movimiento", "texto": f"se movió {c:+.1f} % hoy"})
    return out


def vigilar(usuario, simbolo, datos=None, grupo=None, alerta_pct=4):
    """Pone la acción en la lista. `grupo` la manda a un grupo plegable (p. ej. «energia») que no cuenta para el tope de
    60 de la lista principal y no recibe alertas de movimiento si `alerta_pct` es 0."""
    simbolo = simbolo.strip().upper() if not simbolo.startswith("^") else simbolo.strip()
    if not valido(simbolo):
        raise ValueError("símbolo inválido")
    ya = lista(usuario)
    if grupo is None and sum(1 for r in ya if not r["grupo"]) >= 60:
        raise ValueError("máximo 60 acciones vigiladas en la lista principal")
    if len(ya) >= MAX_TOTAL:
        raise ValueError(f"máximo {MAX_TOTAL} acciones vigiladas en total")
    err = cotizar([simbolo], 120)
    if simbolo in err:
        raise ValueError(f"no encontré «{simbolo}» en Yahoo Finance")
    if datos and datos.get("sector"):
        ejecutar("UPDATE accion_info SET sector=?, industria=? WHERE simbolo=?",
                 (str(datos["sector"])[:80], str(datos.get("industria") or "")[:80], simbolo))
    else:
        completar_sector(simbolo)
    n = fila("SELECT COALESCE(MAX(orden),0)+1 n FROM accion_vigilada WHERE usuario=?", (usuario,))["n"]
    ejecutar("""INSERT OR IGNORE INTO accion_vigilada(usuario,simbolo,orden,alerta_pct,visto,agregada,grupo)
                VALUES(?,?,?,?,?,?,?)""", (usuario, simbolo, n, alerta_pct, time.time(), time.time(), grupo))
    return simbolo


def necesita_relaciones(simbolo):
    r = fila("SELECT relaciones_fecha FROM accion_info WHERE simbolo=?", (simbolo,))
    return not r or time.time() - (r["relaciones_fecha"] or 0) > RELACIONES_VIGENTES


def conceptos(usuario):
    """Temas del currículo que explican lo que muestra la vista (solo los que existen)."""
    return [{"id": tid, "t": t} for tid, t in CONCEPTOS if cur.tema(tid, usuario)]


# ------------------------------------------------------------------ de qué se compone un fondo o índice
# Los fondos (ETF) publican qué empresas tienen y con qué peso. Un índice como el S&P 500 no se compra: se compra un
# fondo que lo copia, así que su composición es la del fondo «representante». Fuente: stockanalysis.com, que
# republica lo que el emisor publica al cierre de cada día (trae las 25 mayores posiciones, el total y la fecha).
REPRESENTANTE = {"^GSPC": "SPY", "^NDX": "QQQ", "^DJI": "DIA", "^RUT": "IWM"}
COMPOSICION_VIGENTE = 7 * 86400        # las carteras de los fondos cambian despacio: una consulta por semana
_FILA = re.compile(r"<tr[^>]*>(.*?)</tr>", re.S)
_CELDA = re.compile(r"<td[^>]*>(.*?)</td>", re.S)
_ETIQ = re.compile(r"<[^>]+>|<!--.*?-->", re.S)


def _leer_composicion(etf):
    """Baja y lee la página de posiciones de un fondo. Devuelve {fecha, total, filas:[{simbolo, nombre, peso}]}."""
    html = _get(f"https://stockanalysis.com/etf/{urllib.parse.quote(etf.lower())}/holdings/", 20).decode("utf-8", "replace")
    filas_ = []
    for tr in _FILA.findall(html):
        celdas = [_html.unescape(_ETIQ.sub("", c)).strip() for c in _CELDA.findall(tr)]
        if len(celdas) >= 4 and celdas[3].endswith("%"):
            try:
                filas_.append({"simbolo": celdas[1], "nombre": celdas[2], "peso": float(celdas[3].rstrip("%").replace(",", ""))})
            except ValueError:
                continue
    if not filas_:
        raise ValueError("no encontré la lista de posiciones")
    fecha = re.search(r'date:"([^"]+)",count:(\d+)', html)
    return {"fecha": fecha.group(1) if fecha else None, "total": int(fecha.group(2)) if fecha else len(filas_),
            "filas": filas_}


def composicion(simbolo, forzar=False):
    """Qué empresas componen el fondo o índice y qué porcentaje pesa cada una; None si no aplica (acciones sueltas)."""
    i = info(simbolo) or {}
    etf = REPRESENTANTE.get(simbolo) or (simbolo if i.get("tipo") == "ETF" and "." not in simbolo else None)
    if not etf:
        return None
    r = fila("SELECT * FROM accion_composicion WHERE simbolo=?", (etf,))
    if forzar or not r or time.time() - (r["actualizado"] or 0) > COMPOSICION_VIGENTE:
        try:
            d = _leer_composicion(etf)
            ejecutar("""INSERT INTO accion_composicion(simbolo,fuente,fecha_datos,total,filas,actualizado) VALUES(?,?,?,?,?,?)
                        ON CONFLICT(simbolo) DO UPDATE SET fuente=excluded.fuente, fecha_datos=excluded.fecha_datos,
                        total=excluded.total, filas=excluded.filas, actualizado=excluded.actualizado""",
                     (etf, "stockanalysis.com", d["fecha"], d["total"], json.dumps(d["filas"], ensure_ascii=False), time.time()))
            r = fila("SELECT * FROM accion_composicion WHERE simbolo=?", (etf,))
        except Exception as e:
            if not r:
                return {"simbolo": simbolo, "via": etf, "error": f"{type(e).__name__}: {e}"}
    filas_ = [dict(f, nombre=_html.unescape(f["nombre"])) for f in json.loads(r["filas"])]   # cachés viejas traían «&amp;»
    top = sum(f["peso"] for f in filas_)
    return {"simbolo": simbolo, "via": etf if etf != simbolo else None, "fuente": r["fuente"], "fecha": r["fecha_datos"],
            "total": r["total"], "filas": filas_, "top_pct": round(top, 2), "resto_pct": round(max(0.0, 100 - top), 2),
            "n_resto": max(0, (r["total"] or 0) - len(filas_)), "consultado": r["actualizado"]}


# ------------------------------------------------------------------ alternativas y competencia de un índice
FAMILIAS = [{
    "clave": "sp500", "icono": "📈", "ancla": "^GSPC", "nucleo": [],     # ancla: el único que entra en la rutina diaria de la IA
    "nombre": "S&P 500 y su competencia",
    "descripcion": ("Las alternativas y la competencia del S&P 500: los fondos que lo copian, otras formas de comprar el "
                    "mercado y los índices rivales. Toca uno para ver su precio, sus velas y su composición."),
    "grupos": [
        ("📈 Fondos que copian el S&P 500 (mismo índice, distinto emisor)", [
            ("SPY", "El más antiguo y el que más se negocia; ideal para operar a corto plazo."),
            ("VOO", "El de Vanguard; pensado para quien lo guarda años."),
            ("IVV", "El de iShares (BlackRock); casi idéntico a los otros dos."),
            ("SPYM", "La versión «portafolio» de State Street (antes SPLG): misma cartera con un precio por acción más bajo.")]),
        ("🧭 Otras formas de comprar el mercado de EE. UU.", [
            ("RSP", "El mismo S&P 500 pero con peso igual para cada empresa: apuesta menos a las gigantes tecnológicas."),
            ("VTI", "Todo el mercado de EE. UU. (grandes, medianas y pequeñas) en un solo fondo.")]),
        ("⚔️ Índices que compiten con el S&P 500", [
            ("^NDX", "Nasdaq-100: las 100 mayores no financieras del Nasdaq; mucha tecnología."),
            ("^IXIC", "Nasdaq Composite: todas las empresas del Nasdaq (más de 3 000)."),
            ("^DJI", "Dow Jones: solo 30 empresas gigantes, ponderadas por precio de la acción."),
            ("^RUT", "Russell 2000: empresas pequeñas de EE. UU.; más riesgo y más ciclo económico.")]),
        ("🎯 Fondos de esos índices", [
            ("QQQ", "Copia el Nasdaq-100."), ("DIA", "Copia el Dow Jones."), ("IWM", "Copia el Russell 2000.")]),
        ("🌍 Más allá de EE. UU.", [
            ("URTH", "Acciones de países desarrollados (MSCI World); EE. UU. pesa mucho pero no es todo.")])]}]
FAMILIAS.append(_energia.FAMILIA)   # ⚡ energía eléctrica del mundo (2026-10-29)
FAMILIAS.append(_tecnologia.FAMILIA)   # 💻 tecnología y microchips (2026-11-24)


def _familia_de(simbolo):
    """La familia a la que pertenece el símbolo (o a la que sirve de ancla), sin tocar la base."""
    return next((x for x in FAMILIAS if simbolo == x.get("ancla")
                 or any(simbolo == s for g in x["grupos"] for s, _ in g[1])), None)


def familia(simbolo, usuario=None):
    """Panel de alternativas si `simbolo` pertenece a una familia (S&P 500 y los suyos): quién es, cuánto rinde frente
    a los demás y si ya está en vigilancia. Solo usa lo guardado (sin red)."""
    f = _familia_de(simbolo)
    if not f:
        return None
    mias = set(simbolos_de(usuario)) if usuario else set()
    grupos = []
    for titulo, items in f["grupos"]:
        filas_ = []
        for s, que in items:
            i = info(s) or {}
            ind = indicadores(i) if i.get("serie") else None
            m = i.get("meta") or {}
            filas_.append({"simbolo": s, "nombre": i.get("nombre") or s, "que": que, "vigilada": s in mias,
                           "precio": m.get("precio"), "moneda": i.get("moneda"), "cambio": m.get("cambio"),
                           "rend": {k: (ind["rend"] or {}).get(k) for k in ("1m", "3m", "1a")} if ind else None,
                           "volatilidad": ind["volatilidad"] if ind else None,
                           "div_rend": (dividendos_de(i)["rend"] if i.get("meta") else None),
                           "tiene_composicion": s in REPRESENTANTE or i.get("tipo") == "ETF"})
        grupos.append({"titulo": titulo, "items": filas_})
    return {"clave": f["clave"], "nombre": f["nombre"], "descripcion": f["descripcion"], "nucleo": f.get("nucleo") or [],
            "grupos": grupos, "simbolos": [it["simbolo"] for g in grupos for it in g["items"]]}


def agregar_familia(usuario, nombre_familia="S&P 500 y su competencia"):
    """Pone en vigilancia a todos los de la familia (los que ya están, se saltan). Devuelve (agregados, fallidos).
    Si la familia tiene `nucleo`, solo esos van a la lista principal con alertas; el resto a su grupo plegable, sin
    alertas de movimiento. Sin `nucleo` (el S&P 500) todos van a la lista principal, como siempre."""
    f = next(x for x in FAMILIAS if nombre_familia in (x["nombre"], x["clave"]))
    nucleo = set(f.get("nucleo") or [])
    todos = [s for g in f["grupos"] for s, _ in g[1]]
    if f.get("ancla"):
        todos.insert(0, f["ancla"])
    ya = set(simbolos_de(usuario))
    nuevos = [s for s in dict.fromkeys(todos) if s not in ya]
    cotizar(nuevos, 120)
    hechos, fallidos = [], {}
    for s in nuevos:
        principal = not nucleo or s in nucleo or s == f.get("ancla")
        try:
            vigilar(usuario, s, grupo=None if principal else f["clave"], alerta_pct=4 if principal else 0)
            hechos.append(s)
        except Exception as e:
            fallidos[s] = str(e)
    for s in nucleo & ya:   # un núcleo que ya estaba dentro del grupo sube a la lista principal
        ejecutar("UPDATE accion_vigilada SET grupo=NULL, alerta_pct=4 WHERE usuario=? AND simbolo=? AND grupo=?",
                 (usuario, s, f["clave"]))
    return hechos, fallidos


def pronostico_bajo_demanda(simbolo):
    """Los miembros de una familia (fondos y rivales del S&P 500, el universo eléctrico) no se pronostican solos cada
    día para no ocupar la GPU con decenas de pronósticos casi iguales: solo el ancla (^GSPC) y el `nucleo` (lo que la
    persona pidió expresamente) entran en la rutina diaria. Los demás se pronostican cuando la persona lo pide; su
    estadística (casos, velas, composición) está siempre al día sin IA."""
    f = _familia_de(simbolo)
    return bool(f) and simbolo != f.get("ancla") and simbolo not in (f.get("nucleo") or [])
