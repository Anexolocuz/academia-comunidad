# Cambios

Formato: [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) · versiones [SemVer](https://semver.org/lang/es/).
El número de la versión actual está en [`VERSION`](VERSION) (ver [docs/VERSIONES.md](docs/VERSIONES.md)).

## [Sin publicar]

## [1.7.0] - 2026-12-28

### Cambiado
- **Nueva interfaz (`web/`):** cinco secciones (Hoy, Aprender, Noticias, Progreso y Más; `web/nav.js`) en lugar de los menús de iconos, con todas
  las vistas dentro. Hoy se reescribió (`web/hoy.js`): la sesión en una lista y, al lado (debajo en el celular), «Tu camino a la frontera»: lo lleno es lo
  que dominas y la viveza del color, los días con estudio de las últimas dos semanas (`dias14` en `/api/mapa`). Letras propias incluidas.
- **Paleta de partida «Frontera».** La paleta, el modo y el acento que cada persona eligió se conservan.

### Añadido
- **HTTPS en casa sin Tailscale (`app/certificado.py`, `instalar.py`):** si se acepta, el instalador crea un certificado propio en `datos/tls/` y
  muestra la orden del cortafuegos sin ejecutarla. Con Enter o `--auto` queda apagado. El servidor lo renueva con la misma clave y ese puerto solo
  atiende la red privada. No necesita `openssl`. Prueba: `pruebas/unidad_certificado.py`.
- **Siete paletas más** (Lavanda, Cerezo, Tropical, Cítrica, Arcade, Medianoche y Grafito; con Frontera, 14 en total) y selector con muestras.
- **Accesibilidad:** contraste AA en todas las paletas (corregidos los acentos claros de Atardecer, Bosque, Océano y Clásica), controles de 44 px,
  navegación con teclado y menos animaciones si el sistema lo pide. Guía de primer uso en tres pasos.
  Prueba: `pruebas/unidad_apariencia.py`.
- **🗣️ Voces de una noticia (`app/voces.py`, `web/voces.js`):** quién habla y su relación con el tema (solo con citas que el programa encuentra en la
  fuente), espectro de lo establecido a lo opinable y opinión pública con conteos y citas enlazadas. Va aparte de la verificación: no cambia el
  respaldo de las afirmaciones. Conectores opcionales y apagados: Hacker News, Bluesky, Mastodon y X. Prueba: `pruebas/unidad_voces.py`.
- **📱 Vincular celular (`app/vincular.py`, `web/vincular.js`, Ajustes → Sistema):** código de un solo uso (10 min) con QR y enlace
  `academia://vincular`, token propio por dispositivo del que solo se guarda el hash, y lista para revocar. Solo se genera desde el PC que corre
  la Academia, solo se canjea por HTTPS y un celular vinculado nunca administra. HTTPS propio opcional para la red de casa (`puerto_tls`, apagado
  por defecto). Incluye qrcode-generator 2.0.4 (MIT) en `web/vendor/`. Prueba: `pruebas/unidad_vincular.py`. Ver `docs/DISPOSITIVOS.md`.
- **Dos colas de IA configurables (`app/ia.py`):** opcionalmente, una cola prefiere las tareas rápidas y otra las largas. En Ajustes → Sistema se elige cuántas tareas hace cada una a la vez, hasta cuántos minutos cuenta como rápida y si se ayudan entre sí. Apagado por defecto. El máximo de tareas a la vez sube de 4 a 8.
- **«📥 Reencolar todas las rutas» en la vista ⏳ Cola** (`POST /api/ruta/reencolar_todas`): vuelve a encolar las lecciones que faltan de todas las rutas y metas activas, o solo de las que ya se estaban preparando; antes muestra cuántas son y cuánto tardarían.
- **Las lecciones encoladas sobreviven al reinicio aunque la persona lleve más de 48 h sin entrar** (`app/servidor.py`, `app/salud.py`): antes se perdían en silencio.
- **Control de calidad configurable y regeneración de ejercicios (`app/calidad.py`, `app/config.py`, `app/servidor.py`, `web/app.js`):**
  - Nuevo motor `calidad.py` con tres niveles independientes (`qa_reglas` activa por defecto sin IA; `qa_local` y `qa_externo` apagados por defecto con `qa_externo_cmd`: `claude`/`agy`), tabla `calidad_hallazgo` aislada por usuario y CLI `python3 app/calidad.py --revisar-todo [<usuario>]`.
  - Reglas sin IA para detectar pista de longitud (`pista > PISTA_MAX`), fuentes vacías, fugas de prompt reales, esquema de quiz roto e igualdades numéricas erróneas (tolerando notación LaTeX `\,`, `{,}`, espacios finos `\u202f` y porcentajes).
  - Nueva ruta `GET /api/calidad`, banner de hallazgos en la vista de cada lección (`#calidadLeccion`), botón **«🧩 Regenerar solo quiz y tarjetas»** (`POST /api/leccion/ejercicios`) y controles QA en Ajustes → Avanzado.
  - Pruebas en `pruebas/unidad_calidad.py` (20 casos) y `pruebas/unidad_actividades.py` (8 casos).
- **Acciones (`app/acciones.py`, `app/servidor.py`, `web/acciones.js`):**
  - Actualización de precios **sin bloqueo (*stale-while-revalidate*)**: `GET /api/acciones` responde de inmediato con lo guardado en SQLite y, si hay símbolos vencidos (incluidos los pares de divisas para la cartera), actualiza en segundo plano sin duplicar descargas en vuelo (*singleflight*).
  - Botón **«🔄 Actualizar precios»** real (`POST/GET /api/acciones/refrescar`) con barra de progreso en vivo, enfriamiento anti-ráfagas (`20 s`), pausa automática de refrescos cuando la pestaña está oculta y lectura de frescura/estado del mercado (🟢 abierto / 🌙 cerrado + hora del dato) en lista y detalle.
  - Cliente HTTP reutilizable para Yahoo Finance (`http.client` con *keep-alive* + `gzip` + reintentos con *backoff* ante `HTTP 429`/errores) y vigencia inteligente según el horario de cierre de cada bolsa (`currentTradingPeriod` + zona horaria: 5 min abierta, 1 h tras el cierre, 4 h en fin de semana).
  - Consultas por lotes de hasta 80 símbolos vía `/v7/finance/quote` (cookie + *crumb* cacheados y respaldo automático a `/v8/finance/chart`) más precios y variaciones de **pre-mercado y post-mercado** (`🌅 pre`, `🟢 abierto`, `🌆 post`, `🌙 cerrado`) en lista y detalle.
  - **Clasificación y agrupación manual o con IA** (`POST /api/acciones/clasificar`, `POST /api/acciones/clasificar_ia`): edición por persona de tema, sector, tipo de energía y ubicación (lista principal o grupo plegable), unificación automática de sectores en español (`Utilities` → `Servicios públicos`, `Industrials`/`Productos industriales` → `Industria`, `Energy` → `Energía`, respaldo para `9508.T`), y conversión correcta de peniques `GBp` en `cartera()`.
  - **Familia `💻 Tecnología y microchips` (`app/familia_tecnologia.py`)**: 84 empresas y ETFs verificados contra Yahoo Finance (diseño de chips, memoria, fundiciones y equipos de litografía, software EDA, nube/IA, ciberseguridad y fondos temáticos), con botón «💻 Agregar tecnología y microchips», soporte de sufijos `.AS` (Países Bajos) y `.TW` (Taiwán), y ampliación de `MAX_TOTAL` a 800.
- **Acciones (`app/acciones.py`, `app/servidor.py`, `web/acciones.js`, `web/estilo.css`):**
  - Botón **«📰 Descargar todas las noticias»** (`POST/GET /api/acciones/noticias`) que actualiza en segundo plano (sin IA) las noticias directas e indirectas de todas las acciones bajo vigilancia principal con barra de progreso en vivo.
  - Estrella **⭐/☆** editable en cada fila de la lista y en el detalle de la acción (`POST /api/acciones/estrella`, columna `estrella` en `accion_vigilada`; si no se ha tocado hereda el núcleo de la familia).
  - Marcado de **disponibilidad en Colombia con brokers locales** (`disponibilidad_colombia`): chips en la lista (`🇨🇴 BVC`, `🇨🇴 MGC · <NEMOCO>`, `🇨🇴 EE. UU.`), nueva agrupación por disponibilidad en Colombia y tarjeta dedicada en el reporte de la acción con nemotécnico local, moneda (`COP`/`USD`) y lista de brokers/apps (`trii`, `e-trading Bancolombia`, `Corredores Davivienda`, `Credicorp Capital`, `Casa de Bolsa`, `BTG Pactual`, `tyba`).
  - Filtro local en vivo sobre la lista vigilada (`#acFiltroTxt` + chips de alertas, pronóstico, estrella y BVC/MGC), cambio de rango en el gráfico sin recargar la vista, SMA 50 en velas, moneda y ganancia individual en posición, y `brier_base` + desglose por horizonte en `calibracion()`.

### Seguridad
- **Perfiles independientes (`app/servidor.py`, `app/lecciones.py`):** `GET /api/config` solo da la configuración completa a quien
  administra (antes cualquier perfil recibía las cuentas permitidas, las direcciones internas y la clave de acceso, que ahora no sale
  por la API para nadie); `/api/yo` ya no lista las demás cuentas por Tailscale; la cola no muestra qué área o noticia pidió otra
  persona; y crear un área con el mismo nombre que la de otra persona ya no la reemplaza. Prueba: `pruebas/unidad_perfiles.py`
  recorre todas las rutas de la API como una persona sobre los datos de otra.

### Corregido
- **Rechazos que no llegaban (`app/servidor.py`):** si se rechazaba una petición sin leer su cuerpo, la conexión se cortaba y se perdía la respuesta;
  un celular revocado veía un fallo de red en vez del 401.
- **Cola de IA (`app/ia.py`):** una tarea que esperaba más de una hora a que otra app soltara la IA se borraba; lo reintentado no volvía al
  diario de la cola; una tarea podía correr dos veces; la consulta al servidor de IA bloqueaba toda la cola; errores 500 al azar al
  recorrerla. Prueba: `pruebas/unidad_cola.py`.
- **Base de datos (`app/base.py`, `app/eventos.py`):** una escritura fallida dejaba la transacción abierta y la base bloqueada para los demás hilos.
- **Práctica con código (`app/ejecucion.py`):** los programas detenidos a la fuerza ya no dejan unidades `run-*.scope` fallidas en systemd.
- **Control de calidad sin IA:** se aplica también al abrir, rehacer, actualizar o profundizar una lección y al módulo a máxima profundidad.
- **Peticiones mal formadas:** un cuerpo que no es un objeto JSON responde 400 en vez de 500, y un `Content-Length` negativo ya no cuelga `/acceso`.
- **Fallos de IA, nube de reserva, lecciones sin ejercicios y verificación (`app/ia.py`, `app/nube.py`, `app/lecciones.py`, `app/salud.py`, `app/servidor.py`, `app/verificacion.py`, `web/app.js`):**
  - `ia.py` detecta chunks SSE con `finish_reason: "error"` / `failed: true` o respuestas vacías y lanza `RuntimeError` con el error real en lugar de disfrazarlo como `ValueError: la IA no devolvió un JSON válido`; añade `ia.modelo_disponible()` y rastreo de `ultimo_error`/`ultimo_ok`, que `salud.py` y `foto_salud()` reportan de inmediato si falta el modelo en `llama-swap`.
  - `nube.configurada()` verifica todos los proveedores configurados en `candidatos()` (no solo el principal) para permitir usar el proveedor de reserva.
  - `lecciones.generar_leccion()` con `maxima=True` completa `ejercicios` si una lección `v3` (`completa=1`) quedó con `ejercicios IS NULL`, en lugar de devolver `ya=True` dejando la tarea en bucle; `_leccion_a_fondo()` pasa `"\n\n".join(textos)` completo (no solo el cierre) al generar quiz y tarjetas, y `_pregunta_valida()` en `_sanear_ejercicios()` exige 4 opciones no vacías ni duplicadas con índice entero válido.
  - `opciones_sesgadas()` alinea su umbral al `±15 %` de `REGLA_OPCIONES`; `verificacion.verificar_leccion()` extrae texto equilibrado de todas las secciones (`Matices`, `Más a fondo`, `Horizonte`, hasta 15 800 caracteres) con `_recortar_equilibrado()`.
  - `r_visto()` tolera `ejercicios = "null"` sin `AttributeError`; `#quizEspera` y la verificación en `web/app.js` permiten reintentar sin quedar bloqueados.
- **Acciones (`app/acciones.py`, `app/servidor.py`):**
  - `ESQUEMA_PRONOSTICO` acepta `0..100` en `p_sube` y `probabilidad` de escenarios (el código ya los acota después), evitando fallos cuando la IA emite `0`.
  - `_clasificar_tanda` reduce lotes de 30 a 12 noticias (con respaldo a 6 si falla el JSON) para evitar truncamiento de `max_tokens=4000`.
  - `acciones_diarias` con `acciones_pronostico_diario: False` ahora sí llama a `actualizar_noticias()` para mantener vivas noticias y alertas.
  - `cotizar()` descarga `range=5d` cuando la serie de 2 años tiene menos de 24 h (conservando dividendos), `evaluar()` cierra por fecha calendario, `margen_ia()` agrupa por semanas para evitar ventanas diarias solapadas, `cartera()` calcula el riesgo sobre días comunes o covarianza por pares con festivos distintos, y `noticias_fuertes()` limita a 2 alertas distintas por símbolo en 24 h.
- **Retomar lecciones sin partes escritas (`app/lecciones.py`, `app/ciencia.py`):** al reanudar una lección que quedó en `completa=0` después de planearse pero antes de terminar la Parte 1, `fuentes` no conservaba `resumen` ni el tipo real de cada paper y `ciencia.bloque_prompt` lanzaba `KeyError: 'resumen'` en bucle. Ahora `_hidratar_papers` recupera `resumen` y `tipo` desde el caché de OpenAlex antes de la Parte 1 y `bloque_prompt` usa lectura defensiva con `.get()`. Pruebas de regresión en `pruebas/unidad_retomar.py`.

## [1.6.0] - 2026-11-22

### Añadido
- 📚 **Apartado independiente de contenidos ya preparados (`contenidos/`)**: paquete opcional separado del código base (`contenidos/README.md`, `contenidos/indice.json`, `contenidos/rutas/` y `contenidos/lecciones/*.json.gz`) con 6 áreas propias públicas, 16 rutas vivas enriquecidas y cientos de lecciones a fondo ya preparadas, junto con `contenidos/importar.py` (`--listar`, `--area`, `--usuario`, `--sobrescribir`) para cargarlas sin tocar instalaciones nuevas ni datos existentes.
- 🧠🎓🌍 **Complemento completo al currículo mundial y a la ciencia del aprendizaje** (contraste con CINE/UNESCO por continentes y con taxonomía de Bloom + técnicas de estudio):
  - **Psicología y ciencia del aprendizaje** (`curriculo/psicologia.json`): dos módulos nuevos al final (sin alterar identificadores existentes): `dominios_aprendizaje` (Taxonomía de Bloom: áreas cognitiva, psicomotora y afectiva + las 4 fases cerebrales del aprendizaje) y `tecnicas_estudio` (estudio activo, Técnica Feynman aplicada, multisensorialidad y codificación dual, bloques Pomodoro y cuidado biológico: sueño, hidratación y límites del hipocampo).
  - **Áreas nuevas de Fundamentos a Horizonte**: Francés (`frances.json`, A1–C2, `fr-FR`), Portugués (`portugues.json`, A1–C2, `pt-BR`), Educación, pedagogía y sistemas educativos (`educacion.json`: CINE/UNESCO por continentes, educación inicial, pedagogía por dominios, educación dual/técnica y evaluación), Agricultura y sistemas agropecuarios (`agricultura.json`: huerta, agronomía, pecuaria, agritech), y Habilidades para la vida y economía doméstica (`vida_practica.json`: cocina e inocuidad, costura y mantenimiento del hogar, Life Orientation, consumo y hogar autónomo).
  - **Módulos nuevos en áreas existentes**: `clasicas` en `lengua.json` (latín, griego clásico y raíces grecolatinas); `manualidades_caligrafia`, `escenicas` (teatro y danza) y `audiovisual` (fotografía y cine) en `artes.json`.
  - **Interfaz y menús (`web/index.html`, `web/estilo.css`, `web/app.js`)**:
    - Barra superior organizada con menús desplegables (**📊 Análisis** y **🧰 Más**) en lugar de iconos sueltos.
    - **Ajustes (`#ajustes`)** dividido en 5 pestañas (`Áreas`, `Perfil y estudio`, `Noticias`, `Apariencia`, `Sistema`); **Áreas** separadas en **Activas** (aparecen en Tu ruta) e **Inactivas** (ocultas de Tu ruta) con movimiento en vivo, búsqueda y filtro por grupo.
    - **Tu ruta (`#ruta`)** muestra solo áreas activas e incorpora búsqueda por área/tema, filtro por grupo, ordenación y vista en tarjetas o lista; dentro de cada área, pestañas (`Módulos`, `Ruta viva`, `Recursos`) y filtros por nivel/estado + expandir/contraer todo.
    - **Cola de la IA (`#cola`)** en formato de listas compactas con pestañas (`En cola`, `Fallaron`, `Recientes`, `Recursos del PC`), búsqueda, filtros por origen/tipo, agrupación opcional, reordenación y paginación.
    - Pestañas, búsqueda, filtros y ordenación en **Objetivos**, **Noticias**, **Cómo aprendes**, **Horizonte** y **Mis pruebas** para evitar desplazamientos infinitos.
    - Soporte de voz (`🔊`) en tablas de vocabulario para idiomas de alfabeto latino y tarjetas para Francés (`fr-FR`) y Portugués (`pt-BR`).
    - Corrección de grupos en áreas creadas por la IA (`app/lecciones.py`: `GRUPOS` alineado con el currículo e indicación explícita de disciplina) y selector de grupo en cada área propia (`POST /api/area/grupo`).
- 🔄 **Actualizar comparando, ⚡ forzar para rehacer todo** (rutas y lecciones). En la ruta, «Actualizar» compara la
  evidencia de hoy con la de la última revisión y solo llama a la IA si hay algo nuevo (y se centra en eso); la revisión
  diaria hace lo mismo. En la lección, «Actualizar» busca fuentes nuevas, decide qué partes cambian y reescribe solo esas
  (citas viejas intactas, fuentes nuevas numeradas después, versión anterior guardada, ejercicios y autor conservados).
  «⚡ Forzar» mantiene el comportamiento anterior. La comparación de rutas usa claves estables (sin citas ni cobertura,
  que cambian solas). Las fuentes que agrega la IA local quedan marcadas «agregada»: no salen en las recomendaciones
  verificadas y la lección se vuelve a verificar. Pruebas en `pruebas/unidad_actualizar.py`.
- 📦 **Preparación de la ruta por módulo**: la tarjeta «Ruta viva» (áreas y metas) muestra cuántos módulos y temas ya
  tienen la lección preparada (p. ej. «Módulos 3/8 · Temas 41/57») y, por módulo, qué temas faltan y cuáles ya están en
  cola. `GET /api/ruta/estado` devuelve `preparacion` {modulos, modulos_listos, temas, temas_listos, detalle}. Solo
  cuentan los temas aún no dominados.
- 📚📰 **Lecturas y noticias recomendadas** en cada ruta y cada lección (`app/recomendaciones.py`,
  `GET /api/recomendaciones?area=|tema=`): lecturas del módulo, fuentes de otras lecciones verificadas del mismo módulo
  y recursos del área; noticias del mes con más impacto en el área (solo áreas propias). Sin IA al consultarlas.
- 🗺️ **Áreas nuevas en el currículo, de Fundamentos a Horizonte** (contraste con la CINE de la UNESCO y las áreas
  obligatorias de la educación básica y media en Colombia): Lengua castellana y literatura, Historia, Ciencias sociales y
  ciudadanía, Economía, Educación artística, Educación física y salud, Ciencias de la Tierra y del ambiente, y Religiones
  del mundo (estudio comparado). Inglés completo de A1 a C2 (sonidos y alfabeto fonético, A1, A2, B1, más temas en B2, C1 y C2 y
  exámenes internacionales); más temas y exámenes en Alemán (nuevo C1-C2), Ruso, Japonés, Chino y Coreano;
  Microbiología e inmunología y Biología vegetal; Ácidos, bases y disoluciones; Astronomía y astrofísica; nivel 4 de
  Ética, Filosofía y Tecnología (los temas existentes conservan su identificador: lo nuevo va al final).
- ✅ `pruebas/validar_curriculo.py`: identificadores únicos, prerrequisitos que existen, sin ciclos, niveles 1-5 y
  temas casi repetidos entre áreas.
- ✍️ La lección dice quién la escribió (IA local, Claude o Gemini) en lugar de «la IA local» siempre.
- 🤝 **Taller de lecciones externas** (`privado/lecciones_externas/`, no se publica): `taller.py` reparte la cola entre Claude Code
  y Gemini (Antigravity) con reservas exclusivas por tema, valida con las mismas reglas del servidor (formato a fondo,
  esquema de ejercicios, pista de largo ≤ 1,1, fuentes) e importa por `/api/leccion/importar`. Guía en `GUIA.md`.
- 📥 **`POST /api/leccion/importar`** (solo desde el PC): guarda lecciones escritas fuera de la cola (p. ej. por Claude)
  con el formato a fondo y ejercicios validados; quedan en versión 3 y no se reescriben.
- 🧮 **`POST /api/recalificar`**: recalifica pruebas de nivel con las claves auditadas (mismo núcleo `_calificar_prueba`)
  y anula preguntas de chequeo con clave falsa. El Índice ignora preguntas del Reto sin opción correcta o ambiguas.
  Los veredictos guardan el texto de la opción correcta (el Reto baraja las opciones).
- 🔍 **Auditoría de claves** (`app/auditoria.py`, tabla `auditoria_pregunta`). Revisión a mano de las 130 preguntas ya
  respondidas: 15 claves falsas (Bases de datos: 12 de 14 corridas una posición), 2 sin opción correcta, 3 ambiguas,
  1 mal planteada; la lógica de calificación estaba bien. El Reto y `/api/hermes/examen` aplican los veredictos
  (clave corregida o pregunta fuera). Nada recalifica resultados antiguos. `GET/POST /api/hermes/auditoria`.
- 🧑‍🏫 **`GET /api/hermes/material?tema=`**: todo para que Hermes evalúe bien un tema, sin IA y en ~10 000 caracteres
  (lo esencial de la lección, tarjetas, preguntas auditadas, erratas, verificación e historial con las opciones
  equivocadas que eligió la persona). Skills `tutor-examinador` y `academia` actualizadas: comprobar la clave antes de
  calificar y registrar el veredicto.
- ⏱ **Cola con tiempos estimados**: cuándo empieza y a qué hora termina cada tarea, lo tuyo y toda la cola
  (`ia.estimar`, mediana real por tipo; `trabajo_hecho.inicio` nuevo).
- 🎯 **Sin suerte en las evaluaciones** ([docs/INDICE.md § Sin suerte](docs/INDICE.md)). En el banco real la correcta
  era la opción más larga el 71 % de las veces («elige la más larga» acertaba el 66 % sin saber nada). Ahora:
  el Reto se arma neutral al largo (la correcta es la más larga ~1/4 y la más corta ~1/4; fuera las de pista > 1,1;
  medido en el banco real «elige la más larga» baja a ~19 %); la pregunta aparece sola y se dice «la sé / creo / no sé»
  antes de ver las opciones («no sé» vale lo que daría adivinar en promedio: no premia ni castiga la honestidad);
  calibración y falsa seguridad al final del reto y en 🧠 Tu Índice. Quiz de lección: seguridad obligatoria y acertar
  con «Adivino» no cuenta (vuelve como tarjeta). Prueba de nivel: seguridad obligatoria, opciones barajadas y solo
  cuentan los aciertos firmes (sin pista ni «adivino»); un tema suelto exige 2 firmes y ningún error. Regla de largo
  parejo (`REGLA_OPCIONES`) en todos los prompts de opción múltiple; la prueba diferida descarta sin IA las preguntas
  con pista. Columnas nuevas `reto_respuesta.pista` y `.seguridad` (se agregan solas). 9 pruebas nuevas (25 en
  `pruebas/unidad_indice.py`), entre ellas la de 200 retos neutrales y la de que decir «no sé» no protege el puntaje.
- 🧠 **Índice y ⚡ Reto** ([docs/INDICE.md](docs/INDICE.md)): un número tipo CI (empieza en 100, escalones de 15, rango
  55-175) medido contra los niveles del currículo (Fundamentos 85 … Horizonte 145), no contra otras personas. Se mueve
  con cada respuesta (Elo sobre un modelo 3PL que descuenta adivinar), con ± por información de Fisher que crece con
  la inactividad en vez de bajar el número. El Reto: 10 preguntas de opción múltiple de las lecciones propias, cerca
  del nivel de cada área, opciones barajadas en el servidor (la correcta nunca sale antes de responder), 60 s cada una,
  sin repetir en 30 días; al terminar, cambio del Índice, récord, hasta 3 temas para estudiar con su lección y lo
  fallado como tarjetas FSRS (origen `reto`). Solo se guardan respuestas crudas (`reto`, `reto_respuesta`) y el Índice
  se recalcula reproduciéndolas. Nuevo `app/indice.py`, `web/indice.js`, `GET /api/indice`, `POST /api/reto/nuevo`,
  `GET /api/reto`, `POST /api/reto/responder`, vista `#/indice` y ⚡ Reto en el menú principal.
- 🧪 16 pruebas nuevas (`pruebas/unidad_indice.py`: modelo, convergencia, piso, banco, que no se filtre la respuesta,
  tiempo, doble respuesta, no repetir, perfiles independientes) y 3 chequeos en `pruebas/humo.py`.
- ↕️ **Ordenar la cola de la IA**: en la vista ⏳ Cola, botones para reorganizar lo que espera por nombre (A → Z / Z → A) o por
  el tiempo que lleva esperando (menor → mayor / mayor → menor). Respeta los grupos «te espera» y «de fondo», cada persona
  ordena solo lo suyo (el administrador, todo) y no toca lo que ya corre. Nuevo `POST /api/cola/ordenar` y `Cola.reordenar`.
  Cada tarea en espera muestra cuánto lleva esperando.

### Cambiado
- 🧵 **Fondo de a una** (`fondo_a_la_vez`, 1 por defecto, en Ajustes → IA): con 2 slots, dos lecciones a la vez iban a
  media velocidad y lo que pedías esperaba detrás. Ahora las lecciones salen una por una y el otro slot queda libre para
  ti. Total por hora algo menor; con 2 se recupera (por ejemplo, de noche).
- ☀️ **Hoy**: el Índice con el botón ⚡ Reto va arriba; la racha deja de mostrarse ahí (sigue en 📈 Cómo aprendes) y el
  bloque de concentración queda plegado.
- El carril de la API en la nube admite hasta 10 tareas a la vez (`ia.MAX_NUBE`, antes 6).

### Corregido
- 🧾 Quitar tareas de la cola (limpiar, importar una lección) ahora también las borra del diario de la cola; antes
  quedaban y al reiniciar contaban como «no reconstruibles». La importación rechaza preguntas con pista de largo.
- 🔀 **La cola rotaba el orden** (1 2 3 → 2 3 1 → 3 1 2): una tarea que esperaba por la GPU (Hermes la usa) volvía al
  final de su grupo. Ahora conserva su puesto (`Cola._sacar`/`_puesto`). «Actualizar una ruta» va justo antes de las
  lecciones de su área, no las 22 juntas delante (~3 h de búsquedas antes de la primera lección).
- ♻️ **Las lecciones a medias se retoman** desde la parte siguiente tras un reinicio (antes se volvían a planear y se
  perdían las partes escritas), conservando su versión, plan, fuentes y numeración de citas.
- `/api/hermes/examen` mandaba solo la explicación en las preguntas abiertas: ahora incluye la respuesta modelo.
- 💥 **El panel y `/api/hermes/resumen` respondían `KeyError: 'investigacion'`** desde la primera vez que se registró
  tiempo en las vistas de paper o verificar: el navegador envía el método `investigacion` y `analitica.METODOS` no lo
  tenía. Ahora existe («🔬 Papers y verificación») y cualquier método desconocido cuenta como «Otro» en vez de tumbar
  el panel (`pruebas/unidad_analitica.py`).
- 📝 **Prueba de nivel con «Cannot read properties of undefined (reading 'map')»**: con el motor Hermes el esquema
  JSON solo viaja como texto y el modelo escribió `opplicaciones` en lugar de `opciones`. Nueva validación
  `ia.errores_esquema` en toda salida con esquema (claves requeridas, tipos, rangos, enum, mínimo de elementos; el
  exceso de elementos no se rechaza): si no cumple, se reintenta una vez con el error y, si vuelve a fallar, la tarea
  falla con un mensaje claro en vez de guardar datos rotos. También atrapa los pronósticos de acciones que traían
  listas donde iban índices (`TypeError: '<=' not supported`). La prueba dañada (Ciberseguridad) se reparó.
  `p_sube` del pronóstico pasa a `number` (la IA a veces da decimales y la columna es REAL).
- 🧮 **Esquema de ejercicios**: `correcta` admite texto en las preguntas abiertas (el prompt pide la respuesta modelo
  y el esquema exigía un entero).
- \\ **Lecciones que fallaban con `Invalid \\escape`**: LaTeX fuera de la lista de `proteger_latex` (`\\_`, `\\{`,
  `\\%`, `\\hbar`…). `parsear_json` hace un segundo intento duplicando toda barra que no inicie un escape JSON válido
  (`pruebas/unidad_esquema.py`).
- 🗺️ **Rutas «preparar todo» en orden de prioridad**: se encolaban en orden alfabético (Administración y Biología
  delante de las áreas en prioridad 3) y al arrancar la cola conservaba el orden viejo. Ahora `rutas_a_preparar`
  ordena por la prioridad de Ajustes (las metas justo después de las áreas en 3) y `ordenar_rutas` reordena lo que
  espera, también en el orden del temario.
- ⏱️ **El tiempo de estudio se atribuía a la vista de destino**: al cambiar de vista, `enrutar()` cambiaba el método
  antes de enviar lo acumulado, así que los minutos de una lección o un repaso quedaban con el método de la pantalla
  siguiente (a menudo ninguno). Ahora se envía primero. El tiempo en ⚡ Reto cuenta como estudio (método `reto`).
- 🔀 **Quiz de las lecciones con opciones barajadas** al mostrarlas: las IA dejan la correcta casi siempre en las
  primeras posiciones, y eso se podía aprender sin saber el tema.
- 🔬 «Qué sabe el sistema de ti» y la exportación incluyen las tablas del Reto (`reto`, `reto_respuesta`).
- 🧹 **Limpiar la cola ya se respeta al reiniciar**: `reanudar()` reconstruía de la base todo lo pendiente y deshacía la limpieza. Ahora el botón deja una marca (`cola_limpiada:<usuario>`) y el siguiente arranque no re-encola el trabajo de esa persona (ni las noticias comunes si el administrador limpió «de todos»). La marca se consume una vez.

## [1.5.0] - 2026-10-31

### Seguridad
- 🔒 **RSS sin entidades XML**: `noticias._items` rechaza cualquier fuente que declare entidades (`<!ENTITY …>`), que es lo que
  permite la «bomba» de expansión de entidades. Ningún RSS legítimo las necesita.
- 🔒 **Refrescar una fuente guardada también exige dirección pública**: `noticias._bajar` ya no usa `urlopen` directo; comprueba
  `url_publica` y usa el abridor que revalida cada redirección. Antes, una fuente que fue pública al añadirla podía redirigir
  después hacia el router u otro equipo de la red (o apuntar a `file://`) al refrescarse.
- 🧪 Dos pruebas del reporte y del tablero ya no dependen de la hora ni del día de la semana en que se corren (fallaban entre las 00:00 y las 04:00 y los fines de semana; el código estaba bien: el día de estudio empieza a las 4 a. m.).
- 🧪 3 pruebas nuevas (`NoticiasSeguridad`): RSS normal, rechazo de entidades y rechazo de direcciones no públicas (96 en total).

### Nuevo
- ↕️ **Reordenar la cola de la IA** (⏳ Cola): cada tarea que espera tiene ⏫ al principio de su grupo, ▲ ▼ un puesto, ⏬ al final,
  ⚡ urgente (las de fondo pasan a «te espera» y van primero, como si las esperaras tú) y ✖ quitar. Cada persona mueve solo lo suyo;
  el administrador, cualquiera. No afecta a lo que ya corre (`POST /api/cola/mover`, `Cola.mover` en `app/ia.py`).
- 🧹 **Botón «Limpiar» en ⏳ Cola de la IA**: quita lo que ESPERA en la cola (no lo que corre ahora). Cada persona limpia solo lo suyo
  (y puede olvidar sus tareas fallidas); el administrador, además, la cola de todos y las tareas comunes del sistema
  (`POST /api/cola/limpiar`, `Cola.vaciar` en `app/ia.py`).
- 🤝 **Hermes como motor de IA (opcional, apagado por defecto)**: `motor: "hermes"` en la configuración hace que la Academia mande
  sus peticiones a la API local de un perfil de Hermes (`hermes_url`, clave en `datos/secretos.json`, grupo «hermes») en vez de a
  llama-swap. Cambia solo el destino de la llamada (`app/ia.py`): la cola, los permisos, las cortesías con otras apps y el
  análisis del JSON siguen siendo los de la Academia; el esquema JSON viaja en el mensaje porque esa API no admite
  `response_format`. Con `motor: "local"` (por defecto) nada cambia. Guía: [docs/HERMES_MOTOR.md](docs/HERMES_MOTOR.md).
- ⚡ **Energía eléctrica del mundo y su competencia** (`app/familia_energia.py`, segunda familia de 💹 Acciones): 229 símbolos en
  16 grupos (generadoras independientes y nuclear, eléctricas reguladas de EE. UU., equipos de red y turbinas, solar, viento y
  baterías, Canadá, Reino Unido, Península Ibérica, Italia-Francia-Alemania, resto de Europa, Japón y Corea, China y Hong Kong,
  India, Sudeste asiático-Oceanía-Medio Oriente, Latinoamérica y fondos del sector). Cada símbolo se comprobó contra Yahoo Finance.
- **Grupos plegables en la lista de acciones** (columna `grupo`): el universo eléctrico no mezcla ni satura la lista principal;
  sus precios se renuevan de fondo cada 15 min, sin alertas de movimiento y sin IA diaria. El tope de 60 solo cuenta la lista
  principal (tope total 400).
- Las familias ahora llevan `clave`, `descripcion`, `ancla` y `nucleo`: el `nucleo` (lo que la persona pidió expresamente) entra a
  la lista principal con alertas y pronóstico diario; el `ancla` (^GSPC en el S&P 500) también. «➕ Vigilar a todos» las agrega
  de fondo cuando son muchas y el botón «⚡ Agregar la energía eléctrica del mundo» las ofrece desde la lista.
- El resumen de Hermes no lista los grupos plegables salvo que alerten.
- 🗂️ **Agrupar toda la lista de acciones, en dos niveles y configurable por persona** («⚙️ Cómo ver mi lista»): primer nivel por
  tema (familia), tipo de energía, dividendos, sector, país de la bolsa, moneda o sin agrupar; segundo nivel (subdividir) por lo mismo.
  Cada grupo muestra cuántas pagan dividendos y su rendimiento promedio. Se guarda en `kv acciones_vista:<persona>` y se valida
  (`ac.vista_de` / `ac.guardar_vista`, `POST /api/acciones/vista`).
- 🔆 **Tipos de energía** dentro de ⚡ energía eléctrica (`familia_energia.FUENTES`): renovables, nucleares, no renovables fósiles,
  mixtas e integradas, redes, equipos y almacenamiento e hidrógeno. Cada uno de los 229 símbolos está en uno solo (lo comprueba una prueba).
- 💰 **Dividendos** (`ac.dividendos_de`): se bajan de Yahoo con el precio (`events=div`, 2 años) y se calculan sobre los últimos 12 meses
  o el promedio anual de 24: si paga, monto anual por acción, **rendimiento (anual ÷ precio de hoy)**, pagos y el último. Ordenar cada
  grupo por «Dividendo, de mayor a menor» pone primero las que más rinden; las que no pagan van al final. Incluye pagos especiales y, en
  los fondos, sus distribuciones. Aparece como etiqueta en cada fila, en el panel de competencia y en el detalle de cada acción.

## [1.4.0] - 2026-10-29

### Nuevo
- 🧬 **Dominio medido** (fase F3, en **modo sombra**: solo mide y muestra, no cambia `avance.estado`, los repasos ni lo que te toca hoy): estado 0 a 5 por tema (no visto, expuesto, recuerda, comprende, aplica, domina) a partir de la evidencia —quiz, tarjetas, Feynman, tutor examinador, código sin ver la solución, entregas—, visible en cada lección y en 📊 Tablero. **Pruebas diferidas** a los 3, 14 y 45 días del primer dominio: preguntas de aplicación en un caso nuevo, distintas del quiz y de las pruebas anteriores, con una **segunda lectura independiente** que descarta las que otra llamada no contesta igual; se responden una sola vez, se corrigen sin IA y llevan confianza declarada. Solo se generan cuando la persona las pide y ya toca (nada se genera en masa). Métrica `prueba_diferida` (59). `app/estados.py`, `web/diferida.js`.
- 📬 **Resumen semanal por Telegram** (sin IA): `GET /api/hermes/semanal` arma el resumen ejecutivo de la semana (los cinco semáforos, minutos frente a la semana anterior, metas con fecha estimada y un siguiente paso) y el cron de Hermes `semanal-academia` (domingos 7 p. m., script `~/.hermes/scripts/semanal-academia.sh`) lo entrega a tu Telegram. Los semáforos ahora se calculan en el servidor (`adaptacion.semaforos`): una sola fuente para el reporte y el mensaje.
- 🎤 **Tutor examinador** (con Hermes): `GET /api/hermes/examen` entrega las preguntas de la lección con su respuesta modelo y los errores típicos (sin gastar IA) y `POST /api/hermes/evidencia` recibe lo que Hermes vio (puntaje 0-1, pistas, repreguntas, confianza declarada). Es evidencia directa en la línea de tiempo y alimenta la métrica `examen_tutor` (58); no cambia el dominio todavía. Una pregunta floja con respuesta modelo pasa a tus tarjetas. Skill nueva `tutor-examinador` en la colección compartida (Claude Code y Hermes).
- 💻 **Práctica con código** (`app/ejecucion.py`, `web/codigo.js`; `practica_codigo`, apagada por defecto): ejercicios de Python que se corrigen **ejecutando tu código** contra casos de prueba (visibles y ocultos), en un entorno aislado (bubblewrap sin red ni archivos tuyos + cgroup de systemd con tope de memoria, procesos y tiempo). El ejercicio solo se muestra si su solución de referencia pasa todos los casos y la plantilla vacía falla alguno. Si falta el aislamiento, la función se apaga: nunca ejecuta sin aislar. Métrica nueva `codigo_aprobado` (57). Pruebas hostiles en `pruebas/aislamiento.py` (17).
- 📊 **Tablero** (📊 arriba y desde 🔬): cada meta con su avance, los temas que faltan y la **fecha estimada** a tu ritmo real (con rango entre tu ritmo más rápido y más lento, su nivel de confianza y lo que necesitarías por semana para terminarla en 12 meses); temas dominados frente a explorados en 12 semanas; minutos, retención y calendario de actividad; y cuánto recuerdas según la edad del aprendizaje. El ritmo cuenta solo los temas dominados **estudiando** y por la fecha de su **primer** dominio (no por la última vez que se tocaron).
- 🔘 Botones: «⬇️ Descargar noticias ahora» (solo el administrador), «🧠 Analizar noticias pendientes» y «📚 Profundizar lecciones antiguas» (en Tu ruta).

### Nuevo
- 🎯 **Confianza declarada en los quizzes** («seguro», «dudo», «adivino», opcional) y dos métricas nuevas, `calibracion_brier` y `sobreconfianza` (56 en total): miden si tu seguridad coincide con tu acierto. Solo registran: no cambian el dominio ni el repaso. `POST /api/confianza`.
- 📄 **Reporte profesional**: portada, resumen ejecutivo con semáforos (icono y palabra, no solo color), tendencias de 12 semanas (minutos y retención por semana, calendario de actividad, vista en tabla), calibración, dominado frente a explorado, y hoja A4 para imprimir (tema claro, secciones que no se parten, numeración de páginas).
- 🔘 Botones que faltaban: escribir la síntesis de noticias del periodo, rehacer el mapa de relaciones de una acción y ordenar la lista de acciones.
- 🔎 [`docs/REVISION_2026-10-29.md`](docs/REVISION_2026-10-29.md): revisión completa (vistas, botones, formas de verificar el conocimiento, métricas, reportes) con lo comprobado y lo que sigue, amarrado a las fases del plan.

### Corregido
- El análisis de la IA del reporte mostraba «## ## Título» con los símbolos a la vista (el prompt enumeraba los títulos en una línea): se arregla al guardar y al mostrar.
- El análisis de la IA podía estar desactualizado sin avisar (escrito semanas antes, bajo cifras de hoy): ahora se guarda una foto de las cifras y el reporte avisa cuando tiene 7 días o más o las cifras cambiaron mucho.

### Nuevo
- 🎚️ **Del peor al mejor caso** en 💹 Acciones: cinco zonas excluyentes donde puede terminar el precio (peor caso, pesimista, central, optimista, mejor caso) que suman 100 %, cada una con su porcentaje, su rango de precio y su variación, y con **lo más probable** y **lo menos probable** marcados. Salen de la volatilidad actual y de lo que pasó en las ventanas de los últimos 2 años; en el pronóstico se ajustan a la probabilidad de subir ya anclada. Los escenarios concretos de la IA ahora llevan su zona (`caso`) y se ordenan del peor al mejor; se aclara que su probabilidad no suma 100 % porque pueden ocurrir juntos. Sin pronóstico (o en los antiguos) se muestra la versión solo estadística.
- 🕯️ **Velas japonesas y martillos**: el gráfico se puede ver como línea o como velas (se recuerda tu elección), con marcas ▲▼◆ sobre los patrones, y una sección que explica cada patrón detectado (martillo, hombre colgado, martillo invertido, estrella fugaz, doji, doji libélula y lápida, envolvente alcista y bajista) con **lo que pasó en ese mismo activo** las veces anteriores a 5 sesiones. La apertura se guarda ahora en la serie (sexta columna); las series antiguas se vuelven a bajar solas.
- 🧬 **De qué se compone** un fondo o índice: qué empresas y qué porcentaje pesa cada una (las 25 mayores, el total, el resto y la fecha de los datos), con caché de una semana (`accion_composicion`). Un índice usa el fondo que lo copia (S&P 500 → SPY, Nasdaq-100 → QQQ, Dow Jones → DIA, Russell 2000 → IWM).
- ⚔️ **Alternativas y competencia del S&P 500**: panel con los fondos que lo copian (SPY, VOO, IVV, SPYM), otras formas de comprar el mercado (RSP de peso igual, VTI), los índices rivales (Nasdaq-100, Nasdaq Composite, Dow Jones, Russell 2000), sus fondos (QQQ, DIA, IWM) y MSCI World (URTH), con rendimientos y volatilidad comparados y un botón «Vigilar a todos» (`POST /api/acciones/familia`, sin gastar IA). Para no ocupar la GPU, solo el ^GSPC entra en el pronóstico diario; los demás se pronostican a pedido.

## [1.3.0] - 2026-10-29

### Corregido
- ☁️ Los avisos de cuota diaria de Google («billing details») ya no se toman por límite mensual (descansaban 15 días en vez de 3 horas). Nuevo: el administrador ve qué modelos están en pausa y puede pulsar «Reintentar ahora».
- 🔎 Búsqueda de fuentes más pertinente: se descartan los resultados que solo comparten una palabra suelta con la consulta (p. ej. «cambio de paradigma» o una lista de entrenadores al buscar Zero Trust) y las portadas de sitios, y dentro de cada nivel de fiabilidad se ordena por pertinencia. Con la misma consulta, la lección pasa de blogs y páginas sin relación a documentos primarios (NIST, CISA, universidades).
- ☁️ Si un servicio de IA acepta el formato JSON pedido pero no lo aplica (caso de Ollama Cloud, que devolvía otras claves y rompía la lección con `KeyError`), la Academia valida el resultado contra el esquema y reintenta una vez con el esquema escrito en la instrucción.
- ☁️ La cola de IA ya no espera a que otra app suelte la tarjeta gráfica (ni a que termine un juego) cuando la tarea va a la API.
- ☁️ Si la API llega a su límite de uso (429 o cuota agotada) prueba el modelo de respaldo y, si tampoco, pasa sola a la IA local y descansa
  15 minutos (3 horas si el límite es diario) sin insistir; un modelo caído no vuelve a ser el primero durante 10 minutos.
- ☁️ La API ya no se queda colgada si el equipo no tiene salida por IPv6 (`app/red.py`: IPv4 primero y conexión con límite de 10 s), reintenta
  con pausas cuando el servicio está saturado (503) y quita el prefijo `models/` de los nombres de modelo de Gemini.

### Nuevo
- 📎 «Aportar una fuente» en cada lección: pegas el texto de una página que bloquea a las IA (copiado con el modo lector del navegador); la Academia lo guarda por tema, lo resume, saca las referencias y enlaces que cita y contrasta sus afirmaciones con otras fuentes verificadas. Además entra como primera fuente cuando se escribe o reescribe esa lección. El análisis se hace siempre en tu equipo (`app/aportadas.py`).
- 🔬 Crossref como respaldo y complemento de OpenAlex en los documentos científicos: si OpenAlex no responde o trae menos de los pedidos, se completan con Crossref (API pública de los DOI, sin clave), sin repetir.
- ☁️ API de reserva y límites mensuales: si la API principal llega a su límite se prueba una de reserva (otro proveedor, por ejemplo Gemini) antes de pasar a la IA local. Un límite mensual o de créditos hace descansar ese modelo 15 días (cada persona puede cambiar los días y desactivar la reserva); el diario, 3 horas; el que no dice periodo, 15 minutos. Las pausas largas se guardan y sobreviven a un reinicio.
- ⚙️ Carril propio para la API de la nube (`trabajos_nube`, 0 a 6; 0 = como antes): trabaja a la vez que las tareas locales (`trabajos_paralelos`). El carril de la nube solo toma lo que la API puede hacer; el local toma primero lo que solo puede hacerse en el equipo y, de lo demás, únicamente cuando el carril de la nube está lleno o la API no responde (límite, fallo o pausa), así lo que falte pasa solo a lo local. Se ajusta en Configuración → IA.
- 🔬 **Eventos y métricas** (fase F1 del plan; [`docs/METRICAS.md`](docs/METRICAS.md), `app/eventos.py`, `app/metricas.py`, `web/metricas.js`, `web/eventos.js`): una **línea de tiempo de
- 🧪 **Banco de pruebas de la IA** (fase F2 del plan; [`docs/MEDICION.md`](docs/MEDICION.md), `app/medicion.py`): compara modelos y niveles de razonamiento con la misma tarea, los mismos temas y las mismas fuentes congeladas; califica con comprobaciones objetivas (citas inexistentes, enlaces inventados, estructura, fórmulas, repeticiones), un juez anónimo en dos rondas y lectura ciega de la persona; los fallos cuentan como dato; reanudable; sin datos personales. 16 pruebas en `pruebas/unidad_medicion.py`.
  eventos** por persona (proyección idempotente de las tablas existentes, sin tocar las rutas que las escriben), **54 métricas** con origen directo o indirecto, fórmula, ventana,
  decisión que alimentan, muestra y **confianza** (las de poca muestra no deciden nada), y la vista 🔬 «Qué sabe el sistema de ti»: cada persona ve solo lo suyo, puede marcar
  una métrica como errónea, ignorarla o apagar una familia, y ver su tendencia. Los eventos de la interfaz (tiempo en cada vista, a dónde va, si sigue la sugerencia de «Hoy») no
  llevan texto de la persona y se apagan con la familia «Decisión y comportamiento». Fórmula única de «minutos por tema dominado». 18 pruebas nuevas en `pruebas/unidad_metricas.py`.
- 📖 **La API solo prepara las lecciones por defecto** (con sus fuentes: escribirlas, contrastarlas, consultas de papers, ruta rápida, reexplicaciones); cada persona puede ampliar a rutas, noticias o pruebas, o a todo, con atajos de un toque. Lo personal nunca sale.
- 🆓 **Plan gratuito** en la API de IA (encendido de fábrica): costo 0, sin topes en dólares, cuenta llamadas y tokens, aviso de privacidad del nivel gratuito; el límite del proveedor pasa la tarea al respaldo y a la IA local.
- 🩺 **Salud, alarma y línea base** (fase F0 del plan; [`docs/SALUD.md`](docs/SALUD.md), `app/salud.py`, `app/vigia.py`, `web/salud.js`): tablero 🩺 con los problemas
  detectados, la cola, la IA, la GPU, el disco y la rutina diaria; **vigía** (proceso aparte del servicio) que avisa por el canal que se le indique si el servicio
  cae (en menos de 5 minutos) o algo falla, sin repetir avisos y con aviso de recuperación; **cola de IA que sobrevive a los reinicios** (diario en la base,
  `reanudar()` ahora también rehace revisión de rutas y fronteras, y lo que alguien esperaba y no se pudo reconstruir queda a la vista); **línea base de uso**
  por persona (minutos, días activos, minutos por tema dominado…), cada número con su origen. 12 pruebas nuevas en `pruebas/unidad_salud.py`.
- 🗺️ [`docs/PLAN_MEJORAS.md`](docs/PLAN_MEJORAS.md): plan para medir el dominio y ordenar solo (eventos, métricas, clasificador, ordenador, dominio medido, señales de aporte).
- ♊ **Gemini 3.8 Flash** listo en la API opcional, con esfuerzo de razonamiento (`low|medium|high`), sin `temperature` (Gemini 3 no la admite), margen para los tokens de razonamiento y precios de lanzamiento.
- ☁️ **API de IA opcional** (`app/nube.py`, `app/secretos.py`, `web/nube.js`; manual: [`docs/API_IA.md`](docs/API_IA.md)): conecta OpenAI, Anthropic,
  Gemini, OpenRouter, Groq, Cerebras, Together, Fireworks, DeepSeek, Mistral, xAI, SambaNova, NVIDIA NIM, Ollama Cloud u otro servicio compatible. Apagada por
  defecto y por persona; grupos de tareas a elegir, tope de gasto por persona y global con costo medido, «Ver modelos» y «Probar», se
  reajusta sola a cada servicio (parámetros y JSON), tu nombre se quita siempre y lo personal (tutor, apuntes, entregas, ideas, cartera)
  nunca sale; si falla o se acaba el tope, la tarea sigue en la IA local. La clave vive en `datos/secretos.json` (600).
- ⏱️ **Modo corto**: sesión de 5-30 minutos en «Hoy» (pulso, repaso que cabe y una parte de una lección).
- 🔔 **Avisos opcionales** (`app/avisos.py`; [`docs/AVISOS_Y_MODO_CORTO.md`](docs/AVISOS_Y_MODO_CORTO.md)): recordatorio diario con cantidades por Telegram
  (vinculado con un código), ntfy o webhook; apagados por defecto.
- 🧭 [`docs/PROPOSITO.md`](docs/PROPOSITO.md): razón de ser, misión, visión, meta medible (señales de dominio), qué es y qué
  no es, principios, límites, riesgos y preguntas abiertas. Deja escrito el requisito de una **API de IA opcional**
  (apagada por defecto, por persona, sin datos personales, con aviso, tope de gasto y regreso a la IA local); aún no
  está implementada.

### Mejorado
- 📖 Las lecciones a fondo ya no conservan **citas a fuentes que no existen**: al cerrar la lección se quitan los `[n]`
  y `[Pn]` que apuntan más allá de las fuentes realmente encontradas (la IA a veces cita de más y una cita falsa da una
  apariencia de respaldo que no tiene). No toca índices de código ni matemáticas (`x[3]`). Con pruebas unitarias.
- Revisión de seguridad con Bandit: sin hallazgos reales (las URL configurables son solo de administración; los SQL
  dinámicos solo usan nombres de tabla fijos); el hash de la caché de verificación se marca como no criptográfico.

## [1.2.0] - 2026-10-28

### Nuevo
- 💹 **Acciones bajo vigilancia** (`app/acciones.py`, `web/acciones.js`; botón 💹 y tarjeta en «Hoy»): lista por persona
  con búsqueda (Yahoo Finance, también Bolsa de Colombia `.CL`), precio, cambio, mini-gráfico y alertas (cruza un
  precio o se mueve más de x % en el día). Detalle con gráfico (media de 50 días y cono del rango estadístico),
  indicadores y lectura en palabras; **noticias directas e indirectas** (mapa de relaciones de la IA: competidores,
  proveedores, clientes y factores; Google Noticias, Yahoo y las noticias de la Academia) leídas y clasificadas por la
  IA (vía, impacto, plazo); **pronóstico por escenarios** a 7/30/90 días agrupado de muy probable a muy poco probable,
  con la probabilidad de subir anclada a la tasa base histórica (±20 puntos); **aciertos medidos** al vencer (dirección,
  Brier, dentro del rango) y estimación propia opcional para comparar tu calibración con la de la IA. Cada día: precios,
  noticias y pronóstico (`acciones_pronostico_diario`). Hermes: `/api/hermes/acciones`, `/api/hermes/alertas` (solo lo
  nuevo, para un cron en horario de bolsa) y alertas en el resumen de la mañana.

### Mejorado
- 💹 Acciones v2: **💼 Mi cartera** (cantidad y precio de compra; valor y ganancia en COP, pesos por acción, sector y
  moneda, volatilidad de la cartera y cuánto riesgo le quita la diversificación, avisos de concentración); **beta**
  frente al S&P 500 o al COLCAP y movimiento propio del día; **alerta por noticia fuerte** (impacto ±2, también por
  Telegram); **margen que aprende** (con 5+ pronósticos cerrados, si la IA no supera a la estadística se le acerca);
  conceptos del pronóstico enlazados a temas de tu Academia.
- Cola de la IA: al reanudar tras un reinicio también vuelven las noticias a fondo, las síntesis que falten y los
  pronósticos del día. `/api/prioridad` informa también el trabajo del día y el masivo (para que otras apps de IA alternen turnos).
- Barra de arriba en el celular: lo menos usado va a «⋯». Pruebas unitarias nuevas: `pruebas/unidad.py`.
- ⚡ «Hoy» 2,6 s → 0,14 s y la cola ⏳ 1,1 s → 0,19 s: `curriculo.areas()` en caché por persona, invalidada por
  triggers de SQLite (tabla `areas_version`).
- 📦 Respuestas con gzip: `app.js` 270 → 80 KB y el mapa 300 → 64 KB (se nota en el celular).
- 🔎 Búsqueda web con frenado automático ante motores suspendidos (hasta 6 s entre consultas, vuelve sola a 1,2 s).
- 🧹 Los cortes de conexión del navegador ya no llenan el registro de errores.
- 🎯 **La meta del proyecto, explícita**: prepararte en semanas o meses para presentar algo lo más innovador posible,
  dominando desde lo básico hasta la frontera con todas las sub-ramas necesarias.
  - **🌳 Mapa de sub-ramas** por meta (al crearla y con un botón): el árbol completo (sub-ramas del campo, de campos
    vecinos y los fundamentos que se usan) con lo esencial marcado y el dominio de cada una; los módulos del catálogo
    que las cubren entran a la meta y las ramas sin cobertura se vuelven módulos «🌳» nuevos.
  - **🚀 Laboratorio de innovación**: 4-6 ideas que atacan los problemas abiertos de la frontera y cruzan la meta con
    lo que ya sabes, cada una con **chequeo de novedad contra trabajos publicados reales** (OpenAlex y arXiv: los más
    parecidos, qué aporta la idea y cómo hacerla más nueva); **⭐ elegir proyecto** (su ruta crítica va primero en el
    plan, ×2); **🎤 preparar la presentación** (título, resumen, estructura, guion de 10 min, preguntas difíciles del
    público con cómo responderlas, plan de validación semanal y qué dominar antes); **🧑‍⚖️ revisión de pares**
    simulada (teórico, experimental y escéptico). «💡 Tu propia idea» también se compara con la literatura.
- ⚖️ **Lo que pides pasa antes** (`modelos_cedibles`, `supermemory_estado_url`): una tarea pedida por una persona entra
  cuando el modelo de otra app lleva 20 s sin procesar y esa app no está a mitad de un trabajo; las demás apps pueden
  consultar `GET /api/prioridad` para no empezar trabajo nuevo mientras alguien espera. Nada se corta a medias.
- Búsqueda web responsable: las consultas a SearXNG van en fila (una cada 1,2 s), con caché de 6 h y pausa de 5 min si
  los motores avisan de suspensión; la búsqueda agresiva usa ~11 consultas bien elegidas en vez de ~27 (una ráfaga
  había hecho que Brave, Google y Wikipedia suspendieran el buscador, también para Hermes y Open WebUI).
- Calidad: las preguntas del diagnóstico previo ya no cuentan en la nota del quiz; las noticias solo suman fuentes de
  la MISMA historia; las rutas vivas agregan como máximo 5 temas y 1 módulo por revisión y el referente del mercado
  se renueva partiendo del anterior (no salta por azar); las rutas vivas se encolan después de las noticias; los
  papers clave de la frontera se emparejan por título; citas múltiples [P7, P11] enlazadas.
- 🔎 **Fuentes verificadas y comparador** (`app/verificacion.py`): cada fuente lleva su **fiabilidad** (🏛️ académica u
  oficial · 📚 referencia, medio de calidad, universidad o verificador de datos · 🌐 general · ⚠️ baja; redes sociales
  fuera). **Búsqueda agresiva**: varias consultas en español e inglés, dirigidas a Wikipedia, .edu y .gov, verificadores
  de datos y OpenAlex, máximo 2 por dominio, diversidad de tipos y lectura del texto completo. **Comparador**: por cada
  afirmación, veredicto (confirmada, con matices, en disputa, contradicha, sin evidencia), qué fuentes la apoyan o la
  contradicen, confianza ponderada por fiabilidad y en qué difieren las fuentes.
  - **Lecciones**: las fuentes con que se escriben salen de esa búsqueda (ordenadas por fiabilidad) y cada lección
    trae «🔎 Fuentes contrastadas» (automático con `verificar_lecciones`, o con un botón).
  - **Noticias**: se buscan más fuentes (mínimo 5, antes 3), también primarias y verificadores; cada fuente con su
    fiabilidad y cada afirmación con su respaldo (alto/medio/bajo); la comparación pesa más lo oficial y académico.
  - **🔎 Verificar** (barra superior): pega una afirmación o pregunta («¿es cierto que…?») y la contrasta.
- 💾 **Nada se pierde al cerrar una ventana**: las **pruebas de nivel** se guardan en el servidor con cada respuesta al
  tocarla; se retoman donde ibas desde el módulo, «Hoy» o **📝 Mis pruebas** (también en otro equipo), con su
  resultado guardado. **🎯 Ubícame** guarda su avance (se retoma o se reinicia). Todo resultado de la IA queda 7 días
  en la base (`trabajo_hecho`): sobrevive a cerrar la ventana, cambiar de equipo o reiniciar el servidor. Escape y
  cambiar de vista cierran las ventanas.
- 🔄 **Rutas vivas** (`app/revision.py`): cada ruta (área o meta) se revisa sola contra el referente del mercado de
  hoy y la investigación reciente (en las metas, su frontera): agrega los temas y módulos «🆕» que falten (al final:
  los ids de lo estudiado no cambian), marca 📉 lo que pesa menos y prepara las lecciones de lo nuevo. Las rutas del
  catálogo crecen por persona en una capa propia (tabla `ruta_extra`), sin tocar la de los demás.
  - Cada día (actualización diaria) para todas las rutas con prioridad > 0 y las metas activas, con
    `mercado_cada_dias` (nivel profesional vs. mercado; antes 1 área cada 30 días) y `revision_rutas_cada_dias`
    (por defecto 30 y 7; se pueden poner en 1).
  - Botones en cada área y cada meta: **📥 Preparar toda la ruta** (todas las lecciones pendientes, de fondo y detrás
    de lo diario; queda recordado y se re-encola cada día lo que falte) y **🔄 Actualizar ahora** (mercado o frontera +
    revisión + lecciones de lo nuevo).
- 🎓 **Programa de dominio** (`app/dominio.py`): una meta ya no termina en un resumen, sino cuando puedes aplicar,
  leer la investigación actual, seguir una conferencia y proponer algo propio.
  - **📅 Plan con plazo** (2 semanas a 1 año, también al crear la meta): con tu ritmo real dice cuántos min/día hacen
    falta, si cabe en tu meta y en lo que de verdad estudias, hitos semana a semana y si vas adelantado o atrasado.
    Los temas de las metas con plazo van primero en el plan del día (×3).
  - **🔭 Frontera viva**: mapa del estado del arte hecho con investigación real (OpenAlex: revisiones de los últimos
    4 años, lo más citado de los últimos 2 y preprints de arXiv) y la web: líneas activas con su madurez, problemas
    abiertos, vocabulario de las charlas, conferencias y papers clave en orden de lectura, con citas enlazadas. Se
    hace sola al crear la meta, **se renueva cada 30 días**, dice qué cambió y agrega los temas nuevos a la ruta
    (módulo «🔭 Frontera viva»).
  - **📄 Lectura guiada de papers**: idea central, por qué importa, cómo leerlo, requisitos enlazados a tu ruta,
    glosario y 6 preguntas (problema, método, resultado, límites, conexión, crítica) que la IA corrige.
  - **💡 Tu aporte**: tu idea o pregunta de investigación contrastada con los problemas abiertos y los papers:
    originalidad, viabilidad, si ya existe, siguiente paso y cómo presentarla.
  - **🎯 Ubícame en esta meta**: búsqueda binaria de pruebas de nivel sobre toda la ruta de la meta (infiere
    requisitos también entre áreas).
- 📚 La lectura por defecto vuelve a ser la **lección completa** (la meta es dominar): **paso a paso** automático para
  quien no termina las lecciones; la ruta rápida pasa a ser **🗺️ Vista previa** (mapa de 10 min antes de estudiar
  y repaso después).
- 🧭 **Aprendizaje adaptativo** (motor `app/adaptativo.py`): la Academia optimiza «aprendizaje por minuto».
  - **⚡ Ruta rápida** de cada lección (10-15 min con lo esencial de cada parte, un ejemplo y 3 preguntas para
    fijarlo); se prepara sola de fondo para quien no alcanza a terminar las lecciones completas.
  - **Lectura a la medida**: modos ⚡ Rápida / 📗 Esencial (pliega «más a fondo», matices, ejemplos extra,
    investigación y horizonte) / 📚 Completo, y **👣 Paso a paso** (una parte a la vez). Tiempo estimado a tu
    velocidad. El modo se elige solo según si terminas las lecciones (Ajustes → Básico para fijarlo).
  - **«¿Lo entendiste?» al final de cada parte**; si no, **🔄 Explícamelo de otra forma** (🪶 más simple,
    🔧 con un ejemplo, 🗺️ en un esquema) con tu duda, y la lección vuelve a tu plan hasta que la superes.
  - **⚡ Diagnóstico antes de leer**: la mitad del quiz; si aciertas todo, se confirma con la otra mitad y el tema
    queda dominado sin leer; si no, se marcan 📌 las partes donde enfocarte.
  - **Dominio vivo**: la memoria real (FSRS) de cada tema se ve en la Ruta (🧠 %); los **requisitos que se te están
    olvidando** de lo que vas a estudiar se refuerzan antes, con su motivo en «Hoy».
  - **Ritmo real**: temas nuevos por día según los minutos que de verdad te cuesta cada tema.
  - **Prioridad por valor**: pesan más los temas que desbloquean más camino hacia tus áreas y los requisitos de tus metas.
  - **🔭 Horizonte**: cuánto falta para cada nivel profesional por área (a tu meta diaria, a tu ritmo real y
    enfocándote) y botón **🎯 Enfocarte** (áreas elegidas a prioridad 3, el resto en mantenimiento).
  - **🎯 Ubícame en un área**: pruebas de nivel en búsqueda binaria (3-4 en vez de una por módulo); al superar un
    módulo, sus requisitos de la misma área quedan como sabidos.
  - **📥 Lo que estudiaste fuera** (Coursera, Platzi, DataCamp, universidad…): la IA lo relaciona con tu ruta y
    propone una prueba de nivel por módulo para verificarlo.
  - **👉 Tu siguiente paso** arriba de «Hoy»: una sola acción, la que más rinde ahora (chequeo, pulso, repaso
    vencido, el tema a reforzar o el siguiente nuevo), con su porqué.
  - **Errores del quiz → tarjetas**: cada pregunta fallada se guarda como tarjeta (desde el quiz de la lección) y
    vuelve en el repaso hasta dominarla.
  - **Hermes**: `GET /api/hermes/siguiente` (lo que más rinde hoy, para Telegram), `GET/POST /api/hermes/repaso`
    (repaso de tarjetas por chat con FSRS) y secciones «Adaptación» y «Reforzar» en `/api/hermes/resumen`.
- 🔬 **Todo el día a máxima profundidad** (Ajustes → Básico, por persona): la actualización diaria prepara TODAS
  las lecciones del plan del día a máxima profundidad (sin tope de adelantadas) y antes que las noticias, para
  levantarse y leer sin abrir cada sesión. Las lecciones nuevas que se abran ese día también nacen a máxima.

## [1.1.0] - 2026-10-12

### Nuevo
- 🌍 **Noticias por región**: segmento Global + regiones (de fábrica Latinoamérica, México, Colombia, Perú, Chile,
  Argentina y España, con fuentes nuevas probadas). Cada persona da a cada región una prioridad 0-3 (Ajustes →
  Básico) que decide qué ve, en qué orden y qué se prepara a fondo para ella; `regiones_por_defecto` para perfiles nuevos.
- El administrador agrega o quita regiones y fuentes RSS desde Ajustes → Avanzado (con prueba de la fuente); se
  guarda en `datos/regiones.json`. Solo se descargan las regiones que alguien usa; la síntesis común sale de Global.
- La región aparece como bandera en cada noticia.

### Seguridad
- Descargar las noticias a mano (`/api/noticias/actualizar`) ahora es solo para administradores.

## [1.0.2] - 2026-10-12

### Cambiado
- Currículo: ejemplos genéricos en algunos temas (redes, firmware, apps móviles, Linux, PL/SQL).
- El filtro de publicación ya no distingue mayúsculas.
- Fechas en el formato de español de cada navegador; Docker usa UTC por defecto (pon tu `TZ` en `.env`).

### Seguridad
- Identificadores y colores de las áreas creadas por la IA se limpian antes de llegar a la interfaz (evita XSS por
  inyección de instrucciones a la IA).
- El lector de artículos solo abre direcciones públicas de internet, también al seguir redirecciones (evita que un
  enlace de RSS haga abrir tu router u otros equipos de tu red).
- `datos/` se crea solo para tu usuario (700) y `configuracion.json` (puede tener la clave) con permisos 600.
- Los intentos de clave van de a uno (1 s cada uno), también si llegan muchos a la vez.
- Carpetas por usuario sin nombres especiales (`..`).

## [1.0.1] - 2026-10-12

### Arreglado
- Windows: el instalador, la prueba de humo y el servidor ya no fallan al escribir emojis cuando la salida no es una
  consola UTF-8 (tuberías, CI, registros).
- La publicación de la versión (imagen Docker y ZIP) se dispara con la etiqueta.

## [1.0.0] - 2026-10-12

Primera versión pública para la comunidad.

### Lo que trae
- Rutas de 20 áreas (~940 temas) y áreas propias creadas con IA; lecciones a fondo por partes con fuentes web y
  documentos científicos (OpenAlex); quizzes, Feynman, práctica con entrega por foto o cuaderno.
- Repetición espaciada FSRS-4.5, pulso diario, chequeo semanal, plan adaptativo, niveles profesionales y nivel de mercado.
- Noticias por área con comparación entre medios y explicación a fondo; lecturas guiadas en idiomas.
- Perfiles independientes por persona (Tailscale) y panel «Cómo aprendes».

### Nuevo
- 🪄 **Configuración automática**: escaneo del PC con confirmación sí/no (hardware, servidores de IA y modelos con
  visión, SearXNG, Tailscale, Docker), qué se puede usar, cómo completarlo y configuración recomendada aplicable con
  otro sí/no. El escaneo se guarda en `datos/escaneo.json` y se borra solo a las 24 h. También en el instalador
  (`--auto` para hacerlo sin preguntas) y en `python3 app/escaneo.py`.
- 🐳 **Docker**: imagen sin root y de solo lectura, perfiles `ollama` y `buscador`, GPU NVIDIA/AMD, asistentes
  `docker/arrancar.sh` y `docker/arrancar.ps1`, valores de partida `ACADEMIA_INICIAL_*`.
- ⚙️ Ajustes en **Básico** y **Avanzado**.
- 🎨 Apariencia: 6 paletas (`web/temas/*.json`, ampliables), color de acento y tamaño de letra; iconos PNG para iPhone/Android.
- 📱 macOS con doble clic (`Instalar.command`); `ACTUALIZAR.bat` sin `wmic` (Windows 11).
- 📚 Cada manual en versión fácil (`docs/facil/`) y completa; nuevos DOCKER, DISPOSITIVOS, APARIENCIA, VERSIONES.
- 🏷️ Versión única en `VERSION` (app, instalador, etiqueta git, imagen Docker y ZIP).
- 🧪 `pruebas/humo.py` (arranque y seguridad) y pruebas en GitHub para Windows, macOS y Linux.
- Licencia AGPL-3.0-or-later y enlace al código fuente en Ajustes.

### Seguridad
- Solo se confía en conexiones desde `redes_locales` (este PC); la cabecera `Tailscale-User-Login` ya no se puede
  falsificar desde la red.
- `clave_acceso` opcional para entrar desde la red de casa (cookie HMAC, `HttpOnly`, `SameSite=Strict`); sin ella,
  los demás equipos reciben 403.
- Protección CSRF (escrituras solo JSON y del mismo origen) y contra DNS rebinding (`Host` conocido).
- Probar/detectar servidores de IA y el escaneo solo para administradores.
- Enlaces solo `http(s)` (RSS y respuestas de la IA); cabeceras `nosniff`, `SAMEORIGIN`, `no-referrer`.

### Cambiado
- Sin referencias a una instalación concreta: los presets propios van en `privado/presets.json` (no se publica).
- Las imágenes del cuaderno y las entregas se reubican solas si mueves la carpeta `datos/` (otro PC o Docker).
