"""Documentos científicos reales para lecciones y áreas (OpenAlex).

OpenAlex (https://openalex.org) indexa >250 millones de artículos, libros,
preprints (arXiv incluido) y revisiones, con citas y resumen. No pide clave.
Las búsquedas funcionan mejor en inglés: las lecciones piden a la IA una
consulta en inglés y los módulos del currículo se traducen una sola vez
(kv consulta_en:<ref>).

Selección: de los ~25 trabajos más relevantes se toman los más citados
(lo clásico, lo que el campo aceptó) más 1-2 recientes (lo nuevo), y se
prefieren revisiones (review) porque resumen un campo entero.
"""
import json
import math
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from xml.etree import ElementTree as ET

import config
import curriculo as cur
import secretos
from base import kv_get, kv_set

API = "https://api.openalex.org/works"
API_CROSSREF = "https://api.crossref.org/works"      # respaldo y complemento de OpenAlex (API pública, sin clave)
CAMPOS = ("id,title,relevance_score,publication_year,cited_by_count,doi,type,primary_location,"
          "authorships,abstract_inverted_index,open_access")
CACHE_DIAS = 30


def _resumen(inv, largo=900):
    if not inv:
        return ""
    pos = sorted((p, w) for w, ps in inv.items() for p in ps)
    return " ".join(w for _, w in pos)[:largo]


def _fmt(w):
    loc = w.get("primary_location") or {}
    fuente = (loc.get("source") or {}).get("display_name") or ""
    autores = [a["author"]["display_name"] for a in (w.get("authorships") or [])[:3] if a.get("author")]
    if len(w.get("authorships") or []) > 3:
        autores.append("et al.")
    doi = w.get("doi") or ""
    return {"titulo": (w.get("title") or "").strip(), "autores": ", ".join(autores),
            "anio": w.get("publication_year"), "revista": fuente, "citas": w.get("cited_by_count") or 0,
            "tipo": w.get("type") or "", "doi": doi, "url": doi or loc.get("landing_page_url") or w.get("id"),
            "abierto": (w.get("open_access") or {}).get("oa_url"),
            "resumen": _resumen(w.get("abstract_inverted_index"))}


def _raiz(p):
    return p[:6]   # «units»/«unit», «metrology»/«metrological»: misma raíz


def _coinciden(claves, w):
    """Al menos la mitad de los términos de la consulta aparecen en título + resumen."""
    if not claves:
        return True
    texto = (w.get("title") or "") + " " + " ".join((w.get("abstract_inverted_index") or {}).keys())
    raices = {_raiz(x) for x in re.findall(r"[a-z]{4,}", texto.lower())}
    hits = sum(1 for c in claves if _raiz(c) in raices)
    en_titulo = any(_raiz(c) in {_raiz(x) for x in re.findall(r"[a-z]{4,}", (w.get("title") or "").lower())} for c in claves)
    return en_titulo and hits >= max(1, (len(claves) + 1) // 2)


def _consultar(params):
    p = dict(params)
    clave = secretos.obtener("openalex")
    if clave and "api_key" not in p:
        p["api_key"] = clave
    url = API + "?" + urllib.parse.urlencode(p)
    req = urllib.request.Request(url, headers={"User-Agent": "Academia/" + config.VERSION + " (estudio personal; software libre)"})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read()).get("results", [])


def _sin_etiquetas(x):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x or "")).replace("Abstract", "", 1).strip()


def _crossref(consulta, n):
    """Artículos de Crossref con resumen, en el mismo formato que `_fmt`. [] si falla. Crossref es la base de los DOI:
    sirve cuando OpenAlex no responde o trae pocos resultados."""
    url = API_CROSSREF + "?" + urllib.parse.urlencode({
        "query.bibliographic": consulta, "rows": 25, "filter": "has-abstract:true,type:journal-article",
        "select": "title,author,issued,container-title,DOI,type,is-referenced-by-count,abstract,URL,score"})
    req = urllib.request.Request(url, headers={"User-Agent": "Academia/" + config.VERSION + " (estudio personal; software libre)"})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            items = json.loads(r.read()).get("message", {}).get("items", [])
    except Exception:
        return []
    ahora = datetime.now().year
    claves = set(re.findall(r"[a-z]{4,}", consulta.lower())) - {"about", "using", "between", "based", "versus", "with", "from", "into"}
    tope = max((i.get("score") or 0) for i in items) or 1 if items else 1
    out = []
    for i in items:
        titulo = _sin_etiquetas(" ".join(i.get("title") or []))
        resumen = _sin_etiquetas(i.get("abstract"))
        anio = ((i.get("issued") or {}).get("date-parts") or [[None]])[0][0]
        citas = i.get("is-referenced-by-count") or 0
        if not titulo or not resumen or (i.get("score") or 0) / tope < 0.45:
            continue
        if not _coinciden(claves, {"title": titulo, "abstract_inverted_index": {w: 1 for w in resumen.split()}}):
            continue
        if citas < 10 and (anio or 0) < ahora - 2:
            continue
        aut = [(a.get("family") or a.get("name") or "") for a in (i.get("author") or [])[:3]]
        if len(i.get("author") or []) > 3:
            aut.append("et al.")
        doi = "https://doi.org/" + i["DOI"] if i.get("DOI") else i.get("URL", "")
        out.append({"titulo": titulo, "autores": ", ".join(a for a in aut if a), "anio": anio,
                    "revista": " ".join(i.get("container-title") or []), "citas": citas, "tipo": "article",
                    "doi": doi, "url": doi, "abierto": None, "resumen": resumen[:900],
                    "_p": 1.5 * (i.get("score") or 0) / tope + math.log10(1 + citas)})
    out.sort(key=lambda w: -w["_p"])
    for w in out:
        w.pop("_p")
    return out[:n]


API_ARXIV = "https://export.arxiv.org/api/query"
API_DOAJ = "https://doaj.org/api/search/articles/"
API_HAL = "https://api.archives-ouvertes.fr/search/"
API_EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"


def _claves_consulta(consulta):
    return set(re.findall(r"[a-z]{4,}", (consulta or "").lower())) - {
        "about", "using", "between", "based", "versus", "with", "from", "into", "para", "como", "sobre"
    }


def _arxiv(consulta, n=6, max_results=12):
    """Preprints y trabajos científicos recientes desde arXiv API (gratuito, sin clave)."""
    q = (consulta or "").strip()
    if not q:
        return []
    url = API_ARXIV + "?" + urllib.parse.urlencode({
        "search_query": f"all:{q}", "start": 0, "max_results": max_results, "sortBy": "relevance"
    })
    req = urllib.request.Request(url, headers={"User-Agent": "Academia/" + config.VERSION})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            raiz = ET.fromstring(r.read())
    except Exception:
        return []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    claves = _claves_consulta(q)
    out = []
    for ent in raiz.findall("a:entry", ns):
        tit = re.sub(r"\s+", " ", ent.findtext("a:title", "", ns)).strip()
        abs_ = re.sub(r"\s+", " ", ent.findtext("a:summary", "", ns)).strip()
        if not tit or not abs_:
            continue
        if claves and not _coinciden(claves, {"title": tit, "abstract_inverted_index": {w: 1 for w in abs_.split()}}):
            continue
        autores_l = [a.findtext("a:name", "", ns).strip() for a in ent.findall("a:author", ns) if a.findtext("a:name", "", ns)]
        aut = ", ".join(autores_l[:3]) + (", et al." if len(autores_l) > 3 else "")
        pub = ent.findtext("a:published", "", ns)
        anio = int(pub[:4]) if pub[:4].isdigit() else None
        id_u = (ent.findtext("a:id", "", ns) or "").strip().replace("http://", "https://")
        pdf = next((l.get("href") for l in ent.findall("a:link", ns) if l.get("title") == "pdf"), None)
        if pdf:
            pdf = pdf.replace("http://", "https://")
        out.append({"titulo": tit, "autores": aut, "anio": anio, "revista": "arXiv", "citas": 0,
                    "tipo": "preprint", "doi": id_u, "url": id_u, "abierto": pdf or id_u,
                    "resumen": abs_[:900], "idiomas": ["en"], "openalex": id_u})
        if len(out) >= n:
            break
    return out


def _doaj(consulta, n=6, idiomas=None):
    """Artículos de acceso abierto revisados en DOAJ (multilingüe, sin clave)."""
    q = (consulta or "").strip()
    if not q:
        return []
    url = f"{API_DOAJ}{urllib.parse.quote(q)}?pageSize=14"
    req = urllib.request.Request(url, headers={"User-Agent": "Academia/" + config.VERSION, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            res = json.loads(r.read()).get("results", [])
    except Exception:
        return []
    claves = _claves_consulta(q)
    out = []
    for item in res:
        bj = item.get("bibjson") or {}
        tit = _sin_etiquetas(bj.get("title"))
        abs_ = _sin_etiquetas(bj.get("abstract"))
        if not tit:
            continue
        if claves and not _coinciden(claves, {"title": tit, "abstract_inverted_index": {w: 1 for w in (abs_ or tit).split()}}):
            continue
        links = bj.get("link") or []
        ft = next((l.get("url") for l in links if l.get("url")), None)
        ids = bj.get("identifier") or []
        doi_id = next((i.get("id") for i in ids if (i.get("type") or "").lower() == "doi" and i.get("id")), None)
        doi_u = f"https://doi.org/{doi_id}" if doi_id else (ft or "")
        if not doi_u:
            continue
        aut_l = [a.get("name", "").strip() for a in (bj.get("author") or [])[:3] if a.get("name")]
        if len(bj.get("author") or []) > 3:
            aut_l.append("et al.")
        anio = int(bj["year"]) if str(bj.get("year") or "").isdigit() else None
        jrn = bj.get("journal") or {}
        langs = [c for c in (cur.normalizar_idioma(x) for x in (jrn.get("language") or [])) if c]
        out.append({"titulo": tit, "autores": ", ".join(aut_l), "anio": anio, "revista": jrn.get("title") or "DOAJ",
                    "citas": 0, "tipo": "article", "doi": doi_u, "url": ft or doi_u, "abierto": ft or doi_u,
                    "resumen": abs_[:900], "idiomas": langs, "openalex": doi_u})
        if len(out) >= n:
            break
    return out


def _hal(consulta, n=5, idiomas=None):
    """Artículos y material científico abierto en HAL Open Science (sin clave)."""
    q = (consulta or "").strip()
    if not q:
        return []
    url = API_HAL + "?" + urllib.parse.urlencode({
        "q": q, "wt": "json", "rows": 10,
        "fl": "title_s,abstract_s,authFullName_s,producedDateY_i,uri_s,language_s"
    })
    req = urllib.request.Request(url, headers={"User-Agent": "Academia/" + config.VERSION})
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            docs = (json.loads(r.read()).get("response") or {}).get("docs", [])
    except Exception:
        return []
    claves = _claves_consulta(q)
    out = []
    for d in docs:
        tit = _sin_etiquetas(" ".join(d.get("title_s") or []))
        abs_ = _sin_etiquetas(" ".join(d.get("abstract_s") or []))
        uri = (d.get("uri_s") or "").strip()
        if not tit or not uri:
            continue
        if claves and not _coinciden(claves, {"title": tit, "abstract_inverted_index": {w: 1 for w in (abs_ or tit).split()}}):
            continue
        auts = list(d.get("authFullName_s") or [])[:3]
        if len(d.get("authFullName_s") or []) > 3:
            auts.append("et al.")
        langs = [c for c in (cur.normalizar_idioma(x) for x in (d.get("language_s") or [])) if c]
        out.append({"titulo": tit, "autores": ", ".join(auts), "anio": d.get("producedDateY_i"),
                    "revista": "HAL Open Science", "citas": 0, "tipo": "article", "doi": "", "url": uri,
                    "abierto": uri, "resumen": abs_[:900], "idiomas": langs, "openalex": uri})
        if len(out) >= n:
            break
    return out


def _europepmc(consulta, n=5):
    """Artículos biomédicos y de ciencias de la vida en Europe PMC (respaldo rápido sin clave)."""
    q = (consulta or "").strip()
    if not q:
        return []
    url = API_EPMC + "?" + urllib.parse.urlencode({"query": q, "format": "json", "pageSize": 8, "resultType": "lite"})
    req = urllib.request.Request(url, headers={"User-Agent": "Academia/" + config.VERSION})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            res = (json.loads(r.read()).get("resultList") or {}).get("result", [])
    except Exception:
        return []
    out = []
    for x in res:
        tit = _sin_etiquetas(x.get("title"))
        doi = x.get("doi")
        u = f"https://doi.org/{doi}" if doi else (
            f"https://europepmc.org/article/{x.get('source', 'MED')}/{x.get('id')}" if x.get("id") else ""
        )
        if not tit or not u:
            continue
        out.append({"titulo": tit, "autores": (x.get("authorString") or "")[:120],
                    "anio": int(x["pubYear"]) if str(x.get("pubYear") or "").isdigit() else None,
                    "revista": x.get("journalTitle") or "Europe PMC", "citas": x.get("citedByCount") or 0,
                    "tipo": "article", "doi": f"https://doi.org/{doi}" if doi else "", "url": u,
                    "abierto": u if x.get("isOpenAccess") == "Y" else None, "resumen": x.get("journalTitle") or "",
                    "idiomas": ["en"], "openalex": u})
        if len(out) >= n:
            break
    return out


def buscar(consulta, n=4):
    """[{titulo, autores, anio, revista, citas, tipo, doi, url, abierto, resumen}] o [] si no hay red."""
    consulta = (consulta or "").strip()
    if not consulta:
        return []
    clave = "papers:" + consulta.lower()[:200]
    c = kv_get(clave)
    if c and time.time() - c["fecha"] < CACHE_DIAS * 86400:
        return c["lista"][:n]

    def _completar_sin_openalex(base_lista):
        vistos_u = {(e.get("doi") or e.get("url") or "").lower() for e in base_lista}
        vistos_t = {e["titulo"].lower() for e in base_lista}
        with ThreadPoolExecutor(4) as ex:
            f_cr = ex.submit(_crossref, consulta, n)
            f_ax = ex.submit(_arxiv, consulta, n)
            f_dj = ex.submit(_doaj, consulta, n)
            f_hl = ex.submit(_hal, consulta, max(2, n // 2))
            extra_lotes = (f_cr.result(), f_ax.result(), f_dj.result(), f_hl.result())
        out = list(base_lista)
        for lote in extra_lotes:
            for e in lote:
                u_l = (e.get("doi") or e.get("url") or "").lower()
                t_l = (e.get("titulo") or "").lower()
                if not u_l or u_l in vistos_u or t_l in vistos_t or not e.get("resumen"):
                    continue
                vistos_u.add(u_l)
                vistos_t.add(t_l)
                out.append(e)
        if len(out) < 2:
            for e in _europepmc(consulta, n):
                if e["url"].lower() not in vistos_u and e["titulo"].lower() not in vistos_t:
                    vistos_u.add(e["url"].lower())
                    out.append(e)
        return out

    try:
        res = _consultar({"search": consulta, "per-page": 25, "select": CAMPOS,
                          "filter": "has_abstract:true,is_retracted:false"})
        # las revisiones resumen un campo entero: búsqueda aparte para que no queden enterradas
        res += _consultar({"search": consulta, "per-page": 10, "select": CAMPOS,
                           "filter": "has_abstract:true,is_retracted:false,type:review"})
    except Exception:
        extra = _completar_sin_openalex([])
        if extra:
            kv_set(clave, {"fecha": time.time(), "lista": extra[:8]})
        return extra[:n]
    ahora = datetime.now().year
    ws, ids = [], set()
    for w in res:
        if (w.get("title") and w["id"] not in ids and w.get("type") in
                ("article", "review", "preprint", "book-chapter", "book", "conference-paper", "proceedings-article")):
            ids.add(w["id"])
            ws.append(w)
    if not ws:
        extra = _completar_sin_openalex([])
        if extra:
            kv_set(clave, {"fecha": time.time(), "lista": extra[:8]})
        return extra[:n]
    # relevancia como filtro (lo no relacionado no entra por muchas citas que tenga), citas para ordenar;
    # lo poco citado solo entra si es reciente (aún no tuvo tiempo de ser citado)
    tope = max(w.get("relevance_score") or 0 for w in ws) or 1
    claves = set(re.findall(r"[a-z]{4,}", consulta.lower())) - {"about", "using", "between", "based", "versus", "with", "from", "into"}
    ws = [w for w in ws if (w.get("relevance_score") or 0) / tope >= 0.35
          and _coinciden(claves, w)
          and ((w.get("cited_by_count") or 0) >= 10 or (w.get("publication_year") or 0) >= ahora - 2)]
    for w in ws:
        w["_p"] = (1.5 * (w.get("relevance_score") or 0) / tope + math.log10(1 + (w.get("cited_by_count") or 0))
                   + (0.6 if w.get("type") == "review" else 0))
    clasicos = sorted(ws, key=lambda w: -w["_p"])
    recientes = [w for w in ws if (w.get("publication_year") or 0) >= ahora - 3]
    elegidos, vistos = [], set()
    for w in clasicos[:max(1, n - 1)] + recientes[:2] + clasicos[n - 1:]:
        if w["id"] in vistos:
            continue
        vistos.add(w["id"])
        elegidos.append(_fmt(w))
    if len(elegidos) < n:       # OpenAlex trajo pocos: Crossref/DOAJ/arXiv/HAL completan
        elegidos = _completar_sin_openalex(elegidos)
    kv_set(clave, {"fecha": time.time(), "lista": elegidos[:8]})
    return elegidos[:n]


def _linea_prompt(p, n):
    fuente = p.get("revista") or p.get("tipo") or ""
    resumen = (p.get("resumen") or "").strip()
    base = (f"[P{n}] {p.get('autores') or 'Varios'} ({p.get('anio') or 's. f.'}). "
            f"«{p.get('titulo') or ''}». {fuente}. {p.get('citas') or 0} citas.")
    return f"{base} Resumen: {resumen}" if resumen else base


def bloque_prompt(papers, desde=1):
    """Texto para el prompt: [P1] Autores (año). Título. Revista. Citas. Resumen."""
    return "\n".join(_linea_prompt(p, desde + i) for i, p in enumerate(papers))


def para_modulo(ref, n=6):
    """Papers de un módulo del currículo (necesita la consulta en inglés ya traducida)."""
    q = kv_get(f"consulta_en:{ref}")
    return {"consulta": q, "papers": buscar(q, n) if q else []}


def traducir_modulos(ctx, usuario=None, area_id=None):
    """Consulta académica en inglés para cada módulo (una llamada por área, solo los que faltan)."""
    import curriculo as cur
    from lecciones import SISTEMA_BASE
    hechos = 0
    for a in cur.areas(usuario).values():
        if a.get("idioma") or (area_id and a["id"] != area_id):
            continue
        faltan = [m for m in a["modulos"] if not kv_get(f"consulta_en:{m['ref']}")]
        if not faltan:
            continue
        ctx.fase(f"Preparando búsquedas científicas: {a['nombre']}")
        esquema = {"type": "object", "properties": {"consultas": {
            "type": "array", "minItems": len(faltan), "maxItems": len(faltan), "items": {"type": "string"}}},
            "required": ["consultas"]}
        lista = "\n".join(f"{i}. {m['t']} — temas: {', '.join(t['t'] for t in m['temas_obj'][:6])}"
                          for i, m in enumerate(faltan))
        r = ctx.chat([{"role": "system", "content": SISTEMA_BASE}, {"role": "user", "content": (
            f"Área: {a['nombre']}. Para cada módulo, escribe una consulta de búsqueda académica en INGLÉS (3-7 palabras, "
            "términos técnicos que usarían los artículos científicos y revisiones del campo; nada de 'introduction to'). "
            f"Una por módulo, en el mismo orden:\n{lista}\nJSON compacto.")}],
            max_tokens=60 * len(faltan) + 200, temperatura=0.2, esquema=esquema, mostrar=False)
        for m, q in zip(faltan, r["consultas"]):
            if q.strip():
                kv_set(f"consulta_en:{m['ref']}", q.strip())
                hechos += 1
    return {"traducidos": hechos}


ARXIV = "S4306400194"   # fuente arXiv en OpenAlex


def _sobre_el_tema(claves, w):
    """Más laxo que _coinciden: basta con que la mitad de los términos esté en el título o el resumen."""
    if not claves:
        return True
    texto = (w.get("title") or "") + " " + " ".join((w.get("abstract_inverted_index") or {}).keys())
    raices = {_raiz(x) for x in re.findall(r"[a-z]{4,}", texto.lower())}
    return sum(1 for c in claves if _raiz(c) in raices) >= max(1, (len(claves) + 1) // 2)


def _relevantes(ws, corte=0.45):
    """De lo que OpenAlex considera relevante (≥ corte del máximo), lo más citado primero."""
    if not ws:
        return []
    tope = max(w.get("relevance_score") or 0 for w in ws) or 1
    ws = [w for w in ws if (w.get("relevance_score") or 0) / tope >= corte]
    return sorted(ws, key=lambda w: -(w.get("cited_by_count") or 0))


def frontera(consulta, n=8):
    """Lo más vivo de un tema para el mapa de la frontera: revisiones recientes, trabajos muy citados y preprints.
    Usa OpenAlex cuando está disponible y cae en arXiv + DOAJ + Crossref si OpenAlex falla (429 / sin clave)."""
    consulta = (consulta or "").strip()
    if not consulta:
        return []
    clave = "frontera:" + consulta.lower()[:200]
    c = kv_get(clave)
    if c and time.time() - c["fecha"] < 7 * 86400:
        return c["lista"][:n]
    anio = datetime.now().year
    base = "has_abstract:true,is_retracted:false"
    try:
        grupos = [
            _relevantes(_consultar({"search": consulta, "per-page": 20, "select": CAMPOS,
                                    "filter": f"{base},type:review,from_publication_date:{anio - 4}-01-01"})),
            _relevantes(_consultar({"search": consulta, "per-page": 25, "select": CAMPOS,
                                    "filter": f"{base},from_publication_date:{anio - 2}-01-01"})),
            # preprints solo de arXiv (moderado): en otros repositorios abiertos se cuela mucho texto sin revisar
            _consultar({"search": consulta, "per-page": 15, "select": CAMPOS, "sort": "relevance_score:desc",
                        "filter": f"{base},type:preprint,primary_location.source.id:{ARXIV},"
                                  f"from_publication_date:{anio - 1}-01-01"}),
        ]
    except Exception:
        grupos = None
    claves = set(re.findall(r"[a-z]{4,}", consulta.lower())) - {"about", "using", "between", "based", "with", "from"}
    out, ids = [], set()
    if grupos:
        for k, g in enumerate(grupos):
            for w in g:
                if w["id"] in ids or not w.get("title") or not _sobre_el_tema(claves, w):
                    continue
                if k < 2 and (w.get("cited_by_count") or 0) < 5:
                    continue
                ids.add(w["id"])
                p = _fmt(w)
                p["clase"] = ("revisión", "reciente muy citado", "preprint nuevo")[k]
                p["openalex"] = w["id"]
                out.append(p)
    if not out:
        with ThreadPoolExecutor(3) as ex:
            f_ax = ex.submit(_arxiv, consulta, max(4, n // 2))
            f_cr = ex.submit(_crossref, consulta, max(4, n // 2))
            f_dj = ex.submit(_doaj, consulta, max(3, n // 2))
            lotes = (("preprint nuevo", f_ax.result()),
                     ("reciente muy citado", f_cr.result()),
                     ("revisión", f_dj.result()))
        for cl, items in lotes:
            for p in items:
                k_id = p.get("openalex") or p.get("url")
                if not k_id or k_id in ids:
                    continue
                ids.add(k_id)
                p = dict(p, clase=cl, openalex=k_id)
                out.append(p)
    # intercalar las tres clases para que ninguna se coma el cupo
    orden = sorted(out, key=lambda p: ({"revisión": 0, "reciente muy citado": 1, "preprint nuevo": 2}[p["clase"]],
                                        -(p.get("citas") or 0)))
    por = {}
    for p in orden:
        por.setdefault(p["clase"], []).append(p)
    mezcla = []
    while any(por.values()):
        for cl in ("revisión", "reciente muy citado", "preprint nuevo"):
            if por.get(cl):
                mezcla.append(por[cl].pop(0))
    if mezcla:
        kv_set(clave, {"fecha": time.time(), "lista": mezcla[:12]})
    return mezcla[:n]


_TIENDAS = ("buscalibre.", "amazon.", "mercadolibre.", "ebay.", "casadellibro.", "fnac.", "abebooks.", "alibris.",
            "barnesandnoble.", "walmart.")
API_OPENLIB = "https://openlibrary.org/search.json"


def _es_tienda(url):
    u = str(url or "").lower()
    return any(t in u for t in _TIENDAS)


_FORMATOS_BIB = {
    "about", "using", "between", "based", "with", "from", "into", "para", "como", "sobre",
    "manual", "gramatica", "gramática", "grammar", "textbook", "workbook", "guide", "guia", "guía",
    "course", "curso", "libro", "books", "applied", "intro", "introduction", "principles",
    "fundamentals", "handbook", "theory", "practice", "aprender", "learn"
}


def _claves_bibliografia(consulta):
    t = (consulta or "").lower().translate(str.maketrans("áéíóúüñ", "aeiouun"))
    return {w for w in re.findall(r"[a-z]{4,}", t) if w not in _FORMATOS_BIB}


def _crossref_libros(consulta, n=6):
    """Libros y manuales académicos reales desde Crossref (sin API key)."""
    url = API_CROSSREF + "?" + urllib.parse.urlencode({
        "query.bibliographic": consulta, "rows": 12, "filter": "type:book",
        "select": "title,author,issued,publisher,DOI,URL,is-referenced-by-count,score"})
    req = urllib.request.Request(url, headers={"User-Agent": "Academia/" + config.VERSION + " (mailto:academia@ejemplo.org)"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            items = json.loads(r.read()).get("message", {}).get("items", [])
    except Exception:
        return []
    if not items:
        return []
    tope = max((i.get("score") or 0) for i in items) or 1
    claves = _claves_bibliografia(consulta)
    out = []
    for i in items:
        titulo = _sin_etiquetas(" ".join(i.get("title") or []))
        if not titulo or (i.get("score") or 0) / tope < 0.38:
            continue
        palabras_tit = {_raiz(x) for x in re.findall(r"[a-z]{4,}", titulo.lower().translate(str.maketrans("áéíóúüñ", "aeiouun")))}
        hits = sum(1 for c in claves if _raiz(c) in palabras_tit)
        if claves and hits == 0:
            continue
        aut = [(a.get("family") or a.get("name") or "") for a in (i.get("author") or [])[:3]]
        if len(i.get("author") or []) > 3:
            aut.append("et al.")
        anio = ((i.get("issued") or {}).get("date-parts") or [[None]])[0][0]
        citas = i.get("is-referenced-by-count") or 0
        doi = "https://doi.org/" + i["DOI"] if i.get("DOI") else (i.get("URL") or "")
        if not doi or _es_tienda(doi):
            continue
        pub = i.get("publisher") or ""
        out.append({"titulo": titulo, "autores": ", ".join(a for a in aut if a), "anio": anio,
                    "revista": pub, "citas": citas, "tipo": "libro", "doi": doi, "url": doi,
                    "abierto": None, "resumen": pub,
                    "_p": 1.5 * (i.get("score") or 0) / tope + 0.8 * hits + math.log10(1 + citas)})
    out.sort(key=lambda w: -w["_p"])
    for w in out:
        w.pop("_p")
    return out[:n]


def _openlibrary(consulta, n=6):
    """Libros y textos clásicos reales en Open Library (sin API key)."""
    url = API_OPENLIB + "?" + urllib.parse.urlencode({
        "q": consulta, "limit": 12,
        "fields": "key,title,author_name,first_publish_year,edition_count,has_fulltext,language"})
    req = urllib.request.Request(url, headers={"User-Agent": "Academia/" + config.VERSION})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            docs = json.loads(r.read()).get("docs", [])
    except Exception:
        return []
    claves = _claves_bibliografia(consulta)
    out = []
    for d in docs:
        titulo = (d.get("title") or "").strip()
        key = d.get("key") or ""
        ed = d.get("edition_count") or 0
        if not titulo or not key.startswith("/works/"):
            continue
        palabras_tit = {_raiz(x) for x in re.findall(r"[a-z]{4,}", titulo.lower().translate(str.maketrans("áéíóúüñ", "aeiouun")))}
        hits = sum(1 for c in claves if _raiz(c) in palabras_tit)
        if claves and hits == 0:
            continue
        u = "https://openlibrary.org" + key
        aut = ", ".join((d.get("author_name") or [])[:3])
        if len(d.get("author_name") or []) > 3:
            aut += ", et al."
        langs = [c for c in (cur.normalizar_idioma(x) for x in (d.get("language") or [])) if c]
        out.append({"titulo": titulo, "autores": aut, "anio": d.get("first_publish_year"),
                    "revista": "Open Library", "citas": ed, "tipo": "libro", "doi": "", "url": u,
                    "abierto": u if d.get("has_fulltext") else None,
                    "resumen": f"{ed} edición(es) en Open Library" if ed else "",
                    "idiomas": langs,
                    "_p": (2.0 * hits) + (0.6 if d.get("has_fulltext") else 0) + math.log10(1 + ed)})
    out.sort(key=lambda w: -w["_p"])
    for w in out:
        w.pop("_p")
    return out[:n]


def _wikibooks(consulta, idioma="es", n=4):
    """Manuales y libros de texto abiertos reales de Wikibooks en un idioma dado (sin clave)."""
    lang = cur.normalizar_idioma(idioma, "es") or "es"
    q = (consulta or "").strip()
    if not q or len(lang) != 2:
        return []
    url = f"https://{lang}.wikibooks.org/w/api.php?" + urllib.parse.urlencode({
        "action": "query", "list": "search", "srsearch": q, "srlimit": min(8, n + 2), "format": "json"
    })
    req = urllib.request.Request(url, headers={"User-Agent": "Academia/" + config.VERSION})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            res = (json.loads(r.read()).get("query") or {}).get("search", [])
    except Exception:
        return []
    claves = _claves_bibliografia(q)
    out = []
    for x in res:
        tit = (x.get("title") or "").strip()
        if not tit or ":" in tit.split("/")[0]:     # excluye páginas administrativas (Wikibooks:, Categoría:, Usuario:)
            continue
        pals_tit = {_raiz(w) for w in re.findall(r"[a-z]{4,}", tit.lower().translate(str.maketrans("áéíóúüñ", "aeiouun")))}
        if claves and not any(_raiz(c) in pals_tit for c in claves):
            continue
        u = f"https://{lang}.wikibooks.org/wiki/{urllib.parse.quote(tit.replace(' ', '_'))}"
        snip = _sin_etiquetas(x.get("snippet"))[:240]
        out.append({"titulo": tit, "autores": f"Wikilibros ({lang.upper()})", "anio": None,
                    "revista": "Wikibooks", "citas": 0, "tipo": "libro", "doi": "", "url": u,
                    "abierto": u, "resumen": snip or f"Libro abierto de Wikibooks ({lang})", "idiomas": [lang]})
        if len(out) >= n:
            break
    return out


_PATRONES_TERCER_IDIOMA = (
    # Báltico/Eslavo latino/Urálico/Turco/Húngaro que suelen aparecer en DOIs de Crossref por siglas globales
    r"\b(kalbos|vadovėlis|lygis|mokymo|pratymų|podręcznik|język|uczebnice|nyelvtan|kielioppi|dilbilgisi|lärobok|lærebok|leerboek)\b"
)
_EN_MARCADORES = {"the", "and", "with", "for", "of", "to", "in", "on", "by", "from", "an", "introduction", "principles",
                  "fundamentals", "handbook", "textbook", "guide", "approach", "theory", "design", "systems",
                  "engineering", "using", "modern", "complete", "course", "science", "programming"}
_ES_MARCADORES = {"para", "como", "sobre", "de", "del", "las", "los", "el", "la", "con", "por", "en",
                  "introducción", "introduccion", "principios", "fundamentos", "manual", "guía", "guia",
                  "teoría", "teoria", "diseño", "curso", "gramática", "gramatica", "sistemas", "ingeniería"}


_CLAVES_OBJETIVO = {
    "zh": ("chin", "mandarin", "mandarín", "hsk", "pinyin", "hanzi", "中文", "汉语"),
    "ja": ("japon", "japan", "jlpt", "kana", "kanji", "nihongo", "日本語", "hiragana", "katakana"),
    "ko": ("corean", "korean", "topik", "hangul", "hangeul", "한국", "조선"),
    "pt": ("portugu", "lusof", "celpe", "brasileir"),
    "fr": ("franc", "french", "français", "delf", "dalf"),
    "de": ("aleman", "alemán", "german", "deutsch", "goethe"),
    "ru": ("ruso", "russian", "rusa", "torfl", "cirilic", "cirílic", "русск"),
    "en": ("ingles", "inglés", "english", "toefl", "ielts", "cambridge"),
    "es": ("espanol", "español", "spanish", "castellan", "dele"),
    "it": ("italian", "italiano"),
}


def _menciona_idioma_objetivo(titulo, detalle, target):
    claves = _CLAVES_OBJETIVO.get(target)
    if not claves:
        return True
    txt = f"{titulo or ''} {detalle or ''}".lower()
    return any(c in txt for c in claves)


def _idioma_aceptable(titulo, langs_meta=(), permitidos=()):
    """Filtra candidatos escritos en un idioma que la persona NO domina ni está estudiando."""
    if not permitidos:
        return True
    acept = {cur.normalizar_idioma(x) for x in permitidos if x}
    t = str(titulo or "")
    tl = t.lower()
    if re.search(r"[Ѐ-ӿ]", t) and "ru" not in acept:
        return False
    if re.search(r"[가-힯]", t) and "ko" not in acept:
        return False
    if re.search(r"[ぁ-ヿ]", t) and "ja" not in acept:
        return False
    if re.search(r"[一-龥]", t) and not ({"zh", "ja"} & acept):
        return False
    if re.search(_PATRONES_TERCER_IDIOMA, tl) and not ({"lt", "pl", "cs", "hu", "fi", "tr", "sv", "no", "nl"} & acept):
        return False
    if langs_meta:
        norm = {cur.normalizar_idioma(x) for x in langs_meta if cur.normalizar_idioma(x)}
        if norm and not (norm & acept):
            return False
    elif "es" in acept and "en" not in acept:
        palabras = set(re.findall(r"[a-z]{2,}", tl))
        if len(palabras & _EN_MARCADORES) >= 2 and not (palabras & _ES_MARCADORES):
            return False
    return True


def _orden_idioma(it, idiomas):
    langs = [cur.normalizar_idioma(x) for x in (it.get("idiomas") or []) if x]
    for i, c in enumerate(idiomas or ()):
        if c in langs:
            return i
    return len(idiomas or ()) + 1


def buscar_lecturas(consulta, n=8, idiomas=None):
    """Combina Open Library, Crossref (libros), Wikibooks y DOAJ (open access), con caché y filtro de idioma."""
    consulta = (consulta or "").strip()
    if not consulta:
        return []
    langs = tuple(dict.fromkeys([cur.normalizar_idioma(x) for x in (idiomas or ()) if cur.normalizar_idioma(x)]))
    clave = f"lecturas_v3:{','.join(langs) or 'all'}:{consulta.lower()[:180]}"
    c = kv_get(clave)
    if c and time.time() - c["fecha"] < CACHE_DIAS * 86400:
        return c["lista"][:n]
    wb_langs = list(langs[:2]) if langs else ["es", "en"]
    with ThreadPoolExecutor(3 + len(wb_langs)) as ex:
        f_cr = ex.submit(_crossref_libros, consulta, n)
        f_ol = ex.submit(_openlibrary, consulta, n)
        f_dj = ex.submit(_doaj, consulta, max(3, n // 2), langs or None)
        f_wbs = [ex.submit(_wikibooks, consulta, lg, 3) for lg in wb_langs]
        cr, ol, dj = f_cr.result(), f_ol.result(), f_dj.result()
        wbs = [x for fw in f_wbs for x in fw.result()]
    out, vistos_u, vistos_t = [], set(), set()
    # Intercala libros clásicos (Open Library), manuales/monografías (Crossref), libros abiertos (Wikibooks) y artículos OA (DOAJ)
    lotes = (ol, cr, wbs, dj)
    for par in range(max((len(l) for l in lotes), default=0)):
        for lista in lotes:
            if par >= len(lista):
                continue
            it = lista[par]
            u, tl = (it.get("url") or "").strip(), re.sub(r"\W+", " ", (it.get("titulo") or "").lower()).strip()
            if not u or u in vistos_u or tl in vistos_t or _es_tienda(u):
                continue
            if langs and not _idioma_aceptable(it.get("titulo"), it.get("idiomas"), langs):
                continue
            vistos_u.add(u)
            vistos_t.add(tl)
            out.append(it)
    if len(out) < 2:
        try:
            for w in _consultar({"search": consulta, "per-page": 10, "select": CAMPOS,
                                 "filter": "is_retracted:false,type:book|review"}):
                if w.get("title"):
                    it = _fmt(w)
                    it["tipo"] = "libro" if w.get("type") == "book" else "paper"
                    tl = re.sub(r"\W+", " ", it["titulo"].lower()).strip()
                    if it["url"] not in vistos_u and tl not in vistos_t and not _es_tienda(it["url"]):
                        if langs and not _idioma_aceptable(it.get("titulo"), (), langs):
                            continue
                        vistos_u.add(it["url"])
                        vistos_t.add(tl)
                        out.append(it)
        except Exception:
            pass
    if langs and len(out) > 1:
        out.sort(key=lambda it: _orden_idioma(it, langs))
    if out:
        kv_set(clave, {"fecha": time.time(), "lista": out[:12]})
    return out[:n]


def _consulta_modulo_en(ctx, area, modulo):
    q = kv_get(f"consulta_en:{modulo['ref']}")
    if q:
        return q
    if not ctx:
        return ""
    from lecciones import SISTEMA_BASE
    temas = ", ".join(t["t"] for t in modulo.get("temas_obj", [])[:6])
    esquema = {"type": "object", "properties": {"consulta": {"type": "string"}}, "required": ["consulta"]}
    try:
        r = ctx.chat([{"role": "system", "content": SISTEMA_BASE},
                      {"role": "user", "content": (
                          f"Área: {area['nombre']}. Módulo: {modulo['t']} ({temas}). "
                          "Escribe una consulta académica corta en INGLÉS (3-6 palabras clave) para buscar "
                          "libros de texto y lecturas del módulo. JSON compacto.")}],
                     max_tokens=90, temperatura=0.2, esquema=esquema, mostrar=False)
        q = str(r.get("consulta") or "").strip()
        if q:
            kv_set(f"consulta_en:{modulo['ref']}", q)
        return q
    except Exception:
        return ""


def _consultas_modulo_idioma(area, modulo, idiomas):
    """Genera consultas limpias por idioma conocido + objetivo, traduciendo los módulos en español a términos buscables."""
    target = cur.normalizar_idioma(area.get("idioma") or area.get("id"))
    t_en = cur.nombre_idioma(target, en_ingles=True) if target else area["nombre"]
    t_es = cur.nombre_idioma(target, en_ingles=False) if target else area["nombre"]
    mid = (modulo.get("id") or "").lower()
    mt = (modulo.get("t") or "").strip()
    m_tag = re.sub(r"\b(primeros pasos|situaciones cotidianas|independencia|consolidaci[oó]n|maestr[ií]a|dominio|pronunciaci[oó]n y |alfabeto )\b", "", mt, flags=re.I)
    m_tag = re.sub(r"[—–\-]+", " ", m_tag).strip()
    nivel_en = ""
    if mid in ("fonetica", "pinyin", "kana", "hangul", "cirilico"):
        nivel_en = "phonetics pronunciation alphabet"
    elif "horizonte" in mid or "examenes" in mid:
        nivel_en = "literature stylistics advanced grammar"
    elif re.search(r"\b(a[12]|b[12]|c[12]|n[1-5]|hsk\s*\d|topik\s*\d)\b", mt, re.I):
        nivel_en = re.findall(r"\b(?:a[12]|b[12]|c[12]|n[1-5]|hsk\s*\d|topik\s*\d)\b", mt, re.I)[0]
    consultas_bib, queries_es, queries_en = [], [], []
    if "es" in idiomas:
        consultas_bib.append(f"{t_es} gramática manual {nivel_en or m_tag}".strip())
        queries_es += [f"{t_es} {m_tag} gramática manual", f"aprender {t_es} {nivel_en or mt}"]
    if "en" in idiomas or not queries_es:
        consultas_bib.append(f"{t_en} {nivel_en or 'grammar textbook'}".strip())
        queries_en += [f"{t_en} {nivel_en or 'grammar'} textbook guide", f"learn {t_en} {nivel_en or 'workbook'}"]
    if target == "en" and "es" in idiomas:
        queries_es.insert(0, f"inglés {nivel_en or mt} gramática ejercicios")
    return target, consultas_bib[:2], queries_es[:2], queries_en[:2]


def libros_y_lecturas_modulo(ctx, area, modulo, max_items=4, excluir_urls=(), idiomas=None):
    """Descubre y selecciona libros/lecturas reales para un módulo sin inventar URLs ni títulos.
    Adapta búsqueda y filtrado a los idiomas del estudiante (idioma nativo + idiomas_sabe),
    evita repetir enlaces dentro de la ruta y permite descartar homónimos o idiomas ajenos."""
    import verificacion as vf
    idiomas_persona = (tuple(dict.fromkeys([cur.normalizar_idioma(x) for x in idiomas if cur.normalizar_idioma(x)]))
                       if idiomas is not None else ())
    excl = set(excluir_urls or ())
    cands, vistos = [], set()
    es_idioma = bool(area.get("idioma") or area.get("grupo") == "Idiomas")
    target = cur.normalizar_idioma(area.get("idioma") or area.get("id")) if es_idioma else ""
    permitidos = tuple(dict.fromkeys(list(idiomas_persona) + ([target] if target else []))) if idiomas_persona else ()
    q_idiomas_busq = idiomas_persona or ("es", "en")

    def _llamar_lecturas(q_txt, n_lim):
        try:
            return buscar_lecturas(q_txt, n=n_lim, idiomas=permitidos or None)
        except TypeError:
            return buscar_lecturas(q_txt, n=n_lim)

    def agregar(titulo, url, tipo, autores="", anio=None, abierto=None, detalle="", item_langs=()):
        u = str(url or "").strip()
        if not u.startswith(("http://", "https://")) or u in vistos or u in excl or _es_tienda(u):
            return
        if permitidos and not _idioma_aceptable(titulo, item_langs, permitidos):
            return
        if es_idioma and target and not _menciona_idioma_objetivo(titulo, detalle, target):
            return
        vistos.add(u)
        cands.append({"t": str(titulo or u).strip()[:240], "u": u[:500], "tipo": tipo,
                      "autores": str(autores or "")[:140], "anio": anio,
                      "abierto": abierto if str(abierto or "").startswith(("http://", "https://")) else None,
                      "detalle": str(detalle or "")[:350]})

    if es_idioma:
        _, q_bibs, q_es, q_en = _consultas_modulo_idioma(area, modulo, q_idiomas_busq)
        for q_b in q_bibs:
            for it in _llamar_lecturas(q_b, 6):
                agregar(it.get("titulo"), it.get("abierto") or it.get("url"), it.get("tipo") or "libro",
                        it.get("autores"), it.get("anio"), it.get("abierto"), it.get("resumen", ""), it.get("idiomas", ()))
        if len(cands) < 3:
            for f in vf.buscar_fuentes(q_es, q_en, n=6, academicas=False, leer=False, idiomas=q_idiomas_busq):
                agregar(f.get("titulo"), f.get("url"), "libro" if "book" in f.get("url", "").lower() else "web",
                        detalle=f.get("texto", ""))
    else:
        q_en = _consulta_modulo_en(ctx, area, modulo) or modulo["t"]
        q_nat = f"{modulo['t']} {area['nombre']}".strip()
        # Idioma distinto de inglés primero si el estudiante no marca inglés, o en paralelo inglés+nativo si lo domina
        consultas_ord = [q_en, q_nat] if ("en" in q_idiomas_busq or not idiomas_persona) else [q_nat, q_en]
        for q_b in dict.fromkeys(consultas_ord):
            for it in _llamar_lecturas(q_b, 8 if q_b == q_en else 6):
                agregar(it.get("titulo"), it.get("abierto") or it.get("url"), it.get("tipo") or "libro",
                        it.get("autores"), it.get("anio"), it.get("abierto"), it.get("resumen", ""), it.get("idiomas", ()))
            if idiomas_persona and len(cands) >= max_items:
                break
        if len(cands) < 3 and (modulo.get("nivel", 1) >= 4 or "horizonte" in (modulo.get("id") or "")):
            q_ax = " ".join(sorted(_claves_bibliografia(q_en))[:3]) or q_en
            for it in _arxiv(q_ax, n=4):
                agregar(it.get("titulo"), it.get("abierto") or it.get("url"), "paper",
                        it.get("autores"), it.get("anio"), it.get("abierto"), it.get("resumen", ""), it.get("idiomas", ()))
        if len(cands) < 3:
            q_web_en = [f"{q_en} documentation tutorial", q_en] if ("en" in q_idiomas_busq and q_en) else ()
            for f in vf.buscar_fuentes([f"{modulo['t']} {area['nombre']} guía manual", modulo["t"]],
                                       q_web_en, n=6, academicas=False, leer=False, idiomas=q_idiomas_busq):
                agregar(f.get("titulo"), f.get("url"), "web", detalle=f.get("texto", ""))

    if not cands:
        return []
    top_cands = cands[:8]
    ahora = time.time()
    elegidos, ia_respondio = [], False
    if ctx:
        from lecciones import SISTEMA_BASE
        esquema = {"type": "object", "properties": {"seleccion": {
            "type": "array", "minItems": 0, "maxItems": min(max_items, len(top_cands)),
            "items": {"type": "object", "properties": {
                "i": {"type": "integer", "minimum": 0, "maximum": len(top_cands) - 1},
                "tipo": {"type": "string", "enum": ["libro", "paper", "manual", "curso", "web"]},
                "por_que": {"type": "string"}},
                "required": ["i", "tipo", "por_que"]}}},
            "required": ["seleccion"]}
        lista = "\n".join(
            f"[{i}] ({c['tipo']}, {c.get('anio') or 's.f.'}) {c['t']}"
            + (f" — {c['autores']}" if c.get("autores") else "")
            + (f": {c['detalle'][:140]}" if c.get("detalle") else "")
            for i, c in enumerate(top_cands))
        idiomas_txt = ", ".join(cur.nombre_idioma(c) for c in (permitidos or q_idiomas_busq))
        try:
            r = ctx.chat([{"role": "system", "content": SISTEMA_BASE},
                          {"role": "user", "content": (
                              f"Área: {area['nombre']} · Módulo: «{modulo['t']}» (nivel {modulo['nivel']}).\n"
                              f"Idiomas válidos para este estudiante: {idiomas_txt}.\n"
                              f"Elige hasta {max_items} recursos REALES de esta lista que SÍ traten de «{area['nombre']}» "
                              f"y de «{modulo['t']}» en alguno de esos idiomas (prioriza libros, manuales y guías). "
                              "DESCARTA homónimos, libros de otro campo o textos en idiomas que no están en la lista. "
                              "Si ninguno aplica de verdad, responde seleccion: []. "
                              f"Explica en 1 frase corta en español para qué sirve cada elegido. Lista:\n{lista}\nJSON compacto.")}],
                         max_tokens=450, temperatura=0.2, esquema=esquema, mostrar=False)
            ia_respondio = True
            vistos_i = set()
            for x in r.get("seleccion", []):
                idx = x["i"]
                if idx in vistos_i or not (0 <= idx < len(top_cands)):
                    continue
                vistos_i.add(idx)
                base_c = top_cands[idx]
                item = {"t": base_c["t"], "u": base_c["u"], "tipo": x.get("tipo") or base_c["tipo"],
                        "por_que": str(x.get("por_que") or "").strip()[:220], "origen": "auto", "fecha": ahora}
                if base_c.get("autores"):
                    item["autores"] = base_c["autores"]
                if base_c.get("anio"):
                    item["anio"] = base_c["anio"]
                if base_c.get("abierto"):
                    item["abierto"] = base_c["abierto"]
                elegidos.append(item)
        except Exception:
            ia_respondio = False
    if not ia_respondio:
        for base_c in top_cands[:max_items]:
            item = {"t": base_c["t"], "u": base_c["u"], "tipo": base_c["tipo"], "origen": "auto", "fecha": ahora}
            if base_c.get("autores"):
                item["autores"] = base_c["autores"]
            if base_c.get("anio"):
                item["anio"] = base_c["anio"]
            if base_c.get("abierto"):
                item["abierto"] = base_c["abierto"]
            elegidos.append(item)
    return elegidos[:max_items]
