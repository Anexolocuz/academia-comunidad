# 🎨 Apariencia y temas (manual completo)

> ¿Prefieres lo corto? → [Versión fácil](facil/APARIENCIA.md)

## Para quien la usa

**⚙️ Ajustes → Básico → 🎨 Apariencia** (se guarda en cada navegador, así el celular y el PC pueden verse distinto):

- **Modo:** automático (sigue al sistema), claro u oscuro.
- **Paleta:** 14, cada una con su muestra de color. Frontera es la de partida; quien ya había elegido una la conserva:

  | Paleta | Para quién |
  |---|---|
  | Frontera | La de partida: azul petróleo sereno |
  | Clásica | El azul de siempre |
  | Océano | Azules y turquesas |
  | Bosque | Verdes suaves, descansa la vista |
  | Lavanda | Soñadora y tranquila: violetas suaves |
  | Cerezo | Cercana y dulce: rosas de flor |
  | Tropical | Alegre: turquesa con coral |
  | Cítrica | Con energía: lima y limón |
  | Atardecer | Cálida: naranjas y corales |
  | Arcade | Atrevida: magenta de videojuego sobre violeta |
  | Medianoche | Elegante: azul noche con dorado |
  | Grafito | Sobria: grises con un toque naranja |
  | Sepia | Para leer mucho rato, como papel |
  | Alto contraste | Accesible: máximo contraste y bordes marcados |

- **Color de acento propio:** cualquier color; «Usar el de la paleta» lo quita. Se respeta tal cual: si es muy claro o muy oscuro,
  la interfaz solo ajusta el texto que va encima y el tono de los enlaces para que se sigan leyendo.
- **Tamaño de letra:** pequeña, normal, grande, muy grande (todo escala, también fórmulas y botones).

## Cómo funciona (para modificarla)

Todo el aspecto sale de **variables CSS** («tokens») definidas en `web/estilo.css` → `:root`:

| Token | Uso |
|---|---|
| `--fondo`, `--panel`, `--panel2` | fondo de la página, tarjetas, zonas secundarias |
| `--texto`, `--suave` | texto principal y secundario |
| `--borde` | bordes y separadores |
| `--acento`, `--acento-t` | color principal (botones) y el texto sobre él |
| `--acento-x` | el acento cuando hace de texto (enlaces); se calcula para que siempre se lea |
| `--bien`, `--mal`, `--medio` | aciertos, errores, avisos (cada paleta trae los suyos) |
| `--vivo`, `--apagado`, `.g0`–`.g3` | color de un área según los días con estudio de las últimas dos semanas; sale del acento y del gris de la paleta |
| `--borde-ctl`, `--control` | borde de los controles y su alto mínimo (44 px) |
| `--radio`, `--sombra` | esquinas y sombras |

El modo oscuro redefine los mismos tokens (`@media (prefers-color-scheme: dark)` y `[data-theme="dark"]`).
Una **paleta** solo cambia tokens: la interfaz (`aplicarApariencia()` en `web/app.js`) los pone en
`document.documentElement.style` según el modo activo. Así nunca se rompe el diseño.

## Crear una paleta nueva (y compartirla)

1. Copia `web/temas/bosque.json` como `web/temas/mi-paleta.json`:

   ```json
   {
     "nombre": "Mi paleta",
     "descripcion": "Una línea que la describa",
     "claro":  {"fondo": "#ffffff", "panel": "#ffffff", "panel2": "#f0f0f0", "texto": "#111111", "suave": "#555555",
                "borde": "#dddddd", "acento": "#7a3cff", "acento-t": "#ffffff",
                "bien": "#12663f", "mal": "#b3261e", "medio": "#7a4f00"},
     "oscuro": {"fondo": "#101010", "panel": "#1a1a1a", "panel2": "#242424", "texto": "#eeeeee", "suave": "#aaaaaa",
                "borde": "#333333", "acento": "#b18cff", "acento-t": "#120a24",
                "bien": "#74d3a0", "mal": "#ff9a91", "medio": "#edbd62"}
   }
   ```

2. Añádela a `web/temas/index.json`: `{"id": "mi-paleta", "nombre": "Mi paleta", "descripcion": "…"}`.
3. Recarga la página: aparece en Ajustes. No hace falta reiniciar.
4. **Contraste:** `python3 pruebas/unidad_apariencia.py` comprueba todas las paletas en claro y oscuro (texto, botones, avisos y tonos de
   actividad, AA) y que no falte ninguna clave. Mírala también en celular y PC.
5. Para compartirla con la comunidad: un pull request con el JSON y una captura ([CONTRIBUTING.md](../CONTRIBUTING.md)).

Solo se aceptan claves con letras, números y guiones; los valores son colores CSS.

## Llegar a más público: ideas en marcha

- **Capturas y GIF** en el README (claro y oscuro, celular y PC) — es lo que más convence.
- **Traducciones:** hoy la interfaz está en español; los textos viven en `web/app.js`. El siguiente paso es sacarlos
  a `web/idiomas/<código>.json` (se aceptan contribuciones).
- **Logo e icono:** `web/icono.svg` (+ PNG 180/192/512 para iPhone y Android). Si cambias el SVG, regenera los PNG:
  `for n in 180 192 512; do rsvg-convert -w $n -h $n web/icono.svg -o web/icono-$n.png; done`.
- **Accesibilidad:** paleta de alto contraste, escalado de letra, controles de 44 px, enlace para saltar al contenido, sección y vista actual
  marcadas para el lector de pantalla y sin animaciones si el sistema pide menos movimiento.
- **Letras:** Bricolage Grotesque (títulos) y Figtree (texto), incluidas en `web/fuentes/` con su licencia OFL; nada se pide a internet.
