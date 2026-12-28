# 📱 Sistemas y dispositivos (manual completo)

> ¿Prefieres lo corto? → [Versión fácil](facil/CELULAR.md)

La Academia **corre en un PC** (Windows, macOS o Linux) y se **usa** desde cualquier navegador: el mismo PC, un
celular, una tablet (con lápiz) u otro computador de la casa.

## Dónde se puede instalar

| Sistema | Instalador | Arranque automático | Docker | Notas |
|---|---|---|---|---|
| Windows 10/11 | `INSTALAR.bat` | acceso directo oculto en Inicio | Docker Desktop (WSL2), NVIDIA sí | Python lo instala winget |
| macOS 12+ (Intel y Apple Silicon) | `Instalar.command` | LaunchAgent | Docker Desktop (sin GPU) | Mejor Ollama nativo: usa la GPU de Apple |
| Linux (x86 y ARM) | `./instalar.sh` | servicio de usuario systemd | Docker Engine, NVIDIA y AMD | `loginctl enable-linger` para que arranque sin iniciar sesión |
| Raspberry Pi 5 / mini PC ARM | `./instalar.sh` o Docker (imagen arm64) | systemd | sí | La IA conviene en otro PC más potente (modo remoto) |
| Celular / tablet | — (solo se **usa**) | — | — | La IA no corre en el celular |

## Usarla desde el celular o la tablet

### Opción 1 · Tailscale (opcional: cifrada, también fuera de casa)

Para abrirla en el navegador del celular es la opción más cómoda. Para la app de Android en casa no hace falta: ver «HTTPS en casa».

1. Instala Tailscale en el PC y en el celular (https://tailscale.com/download), con la misma cuenta o una invitada a tu tailnet.
2. En el PC: `tailscale serve --bg --https=15443 http://127.0.0.1:8092` (el instalador lo ofrece; el escaneo te da tu dirección).
3. En el celular abre `https://<tu-pc>.<tu-tailnet>.ts.net:15443/`.
4. Opcional: en `datos/configuracion.json` → `usuarios_permitidos` pon las cuentas de Tailscale que pueden entrar
   (cada una tiene su propio perfil y progreso).

### Opción 2 · Red de casa con clave (sin Tailscale, sin cifrado)

1. En `datos/configuracion.json`: `"host": "0.0.0.0"` y `"clave_acceso": "una frase larga"`. Reinicia.
   (Docker: ver [DOCKER.md](DOCKER.md) → «Red de casa sin Tailscale».)
2. Permite el puerto 8092 en el cortafuegos del PC **solo para la red privada** (Windows lo pregunta la primera vez:
   marca solo «Redes privadas»).
3. En el celular abre `http://<IP-del-PC>:8092` (la IP sale en `ipconfig` / `ip addr`) y escribe la clave.

Quien entra con clave usa el perfil de `usuario_local` y no puede cambiar la configuración.

### Vincular un celular con un código QR

Es el camino para la app de Android de la Academia (en preparación): el celular recibe su propio token y entra directo a un perfil.
Desde el navegador del celular no hace falta: usa la opción 1 o la 2.

1. Abre la Academia **en el PC donde corre**, en `http://localhost:8092`, y ve a **Ajustes → Sistema → 📱 Vincular celular**. Por
   Tailscale, desde otro equipo o a través de un proxy la pantalla no deja generar ni revocar.
2. Elige el perfil y pulsa **Generar código**. Vence en 10 minutos, sirve una vez y anula el código anterior.
3. Escanéalo con la app, o abre en el celular el enlace que aparece debajo. La pantalla avisa cuando el celular queda vinculado.
4. En la misma pantalla está la lista de dispositivos, con su último uso y el botón **Revocar**.

Hace falta una **dirección cifrada** (`https://`): la de «HTTPS en casa», la de Tailscale de la opción 1 (las dos se detectan solas) o la que
pongas en `url_publica`.
Sin ella no se generan códigos, porque el token viajaría a la vista de cualquiera en la red.

Revocar anula el token de ese celular. Si el celular también tiene Tailscale con una cuenta permitida, puede seguir entrando por ahí:
para impedirlo, quita la cuenta de `usuarios_permitidos` o el equipo de tu tailnet.

#### HTTPS en casa con certificado propio (camino principal para la app; apagado hasta que lo aceptes)

**Encenderlo:** corre el instalador (`python3 instalar.py`; en una instalación que ya existe responde «no» a volver a configurar la IA) y acepta
**«¿Encender HTTPS en casa?»**. El instalador:

1. Crea `datos/tls/clave.pem` (permiso 600) y `datos/tls/cert.pem`. Si ya existen, los conserva. No necesita `openssl` ni internet.
2. Pone `puerto_tls` en `datos/configuracion.json` (8443 o el siguiente libre) y reinicia la Academia.
3. **Muestra la orden para abrir ese puerto en el cortafuegos, solo para la red privada. No la ejecuta:** la corres tú.

Con `--auto` o con Enter no se enciende. **Apagarlo:** repite el instalador y responde «no» (o pon `"puerto_tls": 0` y reinicia), y cierra el
puerto en el cortafuegos.

- El puerto solo atiende direcciones de red privada: una conexión que llegue de internet se corta sin responder.
- El certificado dura 10 años y se renueva solo, al arrancar, cuando le faltan menos de 90 días. Conserva la clave, así que la huella no cambia
  y no hay que vincular otra vez.
- **Respalda `datos/tls/` con tus datos.** Si se pierde la clave, hay que crear otra y vincular de nuevo todos los celulares. Quien la copie podría
  hacerse pasar por tu PC en tu red.
- En Windows el permiso 600 no existe: la clave queda protegida por los permisos de la carpeta donde instalaste.
- Si pones tu propio certificado con esos nombres, la Academia lo usa pero no lo renueva.
- En Docker no está disponible: el contenedor solo publica el puerto local.

| | Certificado propio con huella en el QR | Tailscale (`tailscale serve`) |
|---|---|---|
| En el celular | nada más que la app | hay que instalar Tailscale y crear una cuenta |
| Funciona fuera de casa | no | sí |
| Certificado | propio; se renueva solo con la misma clave | público, se renueva solo |
| En el PC | un puerto abierto en la red de casa y en el cortafuegos | ningún puerto abierto a la red |
| Navegador y app instalada (PWA) | el navegador muestra advertencia; solo la app sabe comprobar la huella | sin avisos |

Se pueden tener los dos: el QR lleva todas las direcciones y la app prueba en orden.

#### Contrato para la app

- Enlace: `academia://vincular?v=1&n=<PC>&u=<dirección>&c=<código>&fp=<huella>`. `u` puede repetirse: se prueban en orden. `fp` solo está si
  hay certificado propio: SHA-256 en hexadecimal de la clave pública (SPKI). Se aplica **solo** a las direcciones que no terminan en `.ts.net`.
- El certificado propio es autofirmado y su nombre no es la dirección del PC. La app debe comprobar **la huella** en su propio `TrustManager` y
  rechazar cualquier otra; `CertificatePinner` de OkHttp solo no basta, porque antes exige una autoridad reconocida.
- Canje: `POST <dirección>/api/vincular/canjear` con `{"codigo": "…", "nombre": "…"}`, `Content-Type: application/json` y `Content-Length`
  (el servidor no lee cuerpos `chunked`). Responde `token` y `dispositivo`, y deja la cookie `dispositivo` para el WebView. Código inválido,
  vencido o usado: 403.
- Después: cabecera `Authorization: Bearer <token>` o la cookie, siempre por HTTPS. **401** significa revocado: hay que vincular otra vez.
  **403** puede ser una conexión sin cifrar o una cuenta de Tailscale distinta de la del perfil.

### Instalarla como app

| Dispositivo | Cómo |
|---|---|
| Android (Chrome, Samsung Internet, Edge) | menú ⋮ → **Instalar app** / Agregar a pantalla de inicio |
| iPhone / iPad (Safari) | botón Compartir → **Agregar a inicio** |
| PC (Chrome, Edge, Brave) | icono de instalar en la barra de direcciones |

Con Tailscale (HTTPS) se instala como app completa (pantalla completa, icono propio). Por HTTP en la red de casa,
los navegadores solo permiten un acceso directo.

### Tablets con lápiz

El 📓 cuaderno funciona con S Pen, Apple Pencil y lápices de Windows. En Ajustes → Básico activa **«solo lápiz»**
para que el dedo desplace y no raye. iPhone sin lápiz: déjalo apagado y dibuja con el dedo.

### Pantallas y accesibilidad

- Diseño adaptable de 320 px (celular) a pantallas grandes; respeta la muesca y la barra de gestos.
- **Tamaño de letra** (hasta 130 %), **alto contraste**, modo claro/oscuro automático: Ajustes → Apariencia.
- Voz 🔊 para leer lecciones e idiomas: usa las voces del sistema (Android: Google TTS; Windows: Configuración → Voz;
  macOS/iOS: Contenido leído).
