# AutoUploadrr

**Español** · [English](README.md)

[![Release](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2Fdavbuild%2FAutoUploadrr%2Fmain%2Fbackend%2Fpyproject.toml&query=%24.project.version&prefix=v&label=release&color=007ec6&style=for-the-badge)](https://github.com/davbuild/AutoUploadrr/releases)
[![Docker](https://img.shields.io/badge/Docker-multi--arch-orange?style=for-the-badge)](https://github.com/davbuild/AutoUploadrr/pkgs/container/autouploadrr)
[![Downloads](https://img.shields.io/badge/dynamic/json?url=https%3A%2F%2Fgithub.com%2Fipitio%2Fbackage%2Fraw%2Findex%2Fdavbuild%2FAutoUploadrr%2Fautouploadrr.json&query=%24.downloads&label=downloads&color=97971a&style=for-the-badge)](https://github.com/davbuild/AutoUploadrr/pkgs/container/autouploadrr)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-Buy%20me%20a%20coffee-FF5E5B?style=for-the-badge&logo=ko-fi&logoColor=white)](https://ko-fi.com/davbuild/?amount=1)

Panel web para preparar y publicar releases en trackers UNIT3D a partir de archivos que ya tienes:
metadatos de TMDb, capturas, MediaInfo, `.torrent`, subida y siembra en qBittorrent. Todo en un contenedor.

## Arranque

Necesitas Docker con Compose. El contenedor lleva todo (API, panel, `ffmpeg`, MediaInfo); qBittorrent, Radarr y Sonarr son opcionales y los pones tú.
Hay dos composes: `docker-compose.yml` **construye la imagen** desde este código (lo que se describe a continuación), y
[`docker-compose.example.yml`](docker-compose.example.yml) usa una **imagen ya publicada**, sin `build` ni `.env` (ver [el ejemplo de NAS](#en-un-nas-junto-a-radarr-sonarr-y-qbittorrent-ejemplo-synology)).

```bash
cp .env.example .env      # edita el correo y la contraseña del primer administrador, y MEDIA_DIR
docker compose up -d
```

Abre `http://localhost:8000` (o el `AUR_PORT` de `.env`) y entra con el usuario de `.env`; **cambia la contraseña** en *Cuenta*. Ese usuario solo se crea mientras no
haya ninguno. `.env` ya apunta `AUR_IMAGE` a la imagen publicada, así que esto la descarga. Para construirla desde este código:
`docker compose -f docker-compose.yml -f docker-compose.build.yml up -d --build`.

### Qué ajustar la primera vez

El `docker-compose.yml` ya viene listo: un servicio, un volumen `aur-data` para los datos y tu carpeta de medios montada en `/media`. Lo que casi siempre toca cambiar está en `.env`:

| Variable | Qué poner |
|---|---|
| `AUR_BOOTSTRAP_ADMIN_EMAIL` / `_PASSWORD` | El primer administrador |
| `MEDIA_DIR` / `AUR_MEDIA_PATH` | La carpeta de tu equipo con los vídeos (por defecto `./media`) y la ruta donde se monta (`/media`). **Debe ser la misma ruta que ve qBittorrent**, para que pueda sembrar; en un NAS, [mira el ejemplo](#en-un-nas-junto-a-radarr-sonarr-y-qbittorrent-ejemplo-synology) |
| `AUR_UPLOAD_PATH` | Los archivos subidos desde el navegador se guardan en su subcarpeta `uploads` (por defecto `AUR_MEDIA_PATH`) |
| `AUR_DATA` / `AUR_UID` / `AUR_GID` | Datos de la app: el volumen `aur-data` o una carpeta tuya (`./config/autouploadrr`), y el usuario y grupo que ejecutan la app (por defecto 10001) |
| `AUR_PORT` / `AUR_BIND` | Puerto del panel, y `127.0.0.1` si solo lo vas a abrir desde esa máquina o detrás de un proxy |

Después, en el panel, *Ajustes* es donde se conecta lo demás. Orden recomendado:

1. **TMDb** (clave de API): fichas, carátulas y búsquedas.
2. **Hosts de imágenes** (ya vienen imgbox y Pixhost, sin clave) para las capturas (el primero que funcione se usa; ver [Límites conocidos](#límites-conocidos)).
3. **qBittorrent**: dirección, usuario y contraseña. Debe ver los archivos en la misma ruta que la app.
4. **Trackers** (UNIT3D): una instalación nueva ya trae los trackers de [`preset`](backend/app/preset) con su dirección, sus plantillas y la firma de AutoUploadrr (cámbiala o quítala en *Ajustes → General → Firmas globales*); pon en cada uno tu API key y tu URL de announce (con **Editar**), o añade otros. Para cada uno, dirección y API key; el botón **Probar** comprueba la clave sin subir nada. Marca cuáles van por defecto.
5. Opcional: **Radarr/Sonarr** (ver [más abajo](#avisar-a-radarr-y-sonarr)) y **Telegram**.

También puedes subir o pegar tu `config.py` de Uploadrr (se lee como datos, nunca se ejecuta) y se rellena casi todo.

### En un NAS junto a Radarr, Sonarr y qBittorrent (ejemplo Synology)

Lo normal es que cada aplicación monte las carpetas del NAS **en la misma ruta dentro y fuera del contenedor** (`/volume1/media:/volume1/media`) y que su configuración
viva en `./config/<app>`. AutoUploadrr encaja igual: así qBittorrent siembra los archivos que prepara la app y Radarr/Sonarr los importan sin traducir rutas. En `.env`:

```bash
MEDIA_DIR=/volume1/media
AUR_MEDIA_PATH=/volume1/media       # misma ruta que ven qBittorrent, Radarr y Sonarr
AUR_UPLOAD_PATH=/volume1/media                  # opcional; las subidas van a su subcarpeta uploads
AUR_DATA=./config/autouploadrr                   # base de datos y clave secreta, junto a la configuración de tus otras apps
AUR_UID=1000                                     # el usuario y el grupo que pueden escribir en esas carpetas (como PUID/PGID)
AUR_GID=1000
```

Si prefieres no construir nada, [`docker-compose.example.yml`](docker-compose.example.yml) es un compose listo para usar con una **imagen publicada** (sin `build` ni `.env`),
ya escrito con este estilo: cópialo como `docker-compose.yml` junto a tus otros contenedores, o pega su servicio en el compose de tu stack servarr (y activa su red `servarr`).
Cambia las líneas marcadas con `<-`: el usuario, el correo y la contraseña del primer administrador, y las rutas.

Antes de arrancar, crea la carpeta de datos y dale el dueño: `mkdir -p config/autouploadrr && chown 1000:1000 config/autouploadrr` (con `sudo` si hace falta). En el panel, qBittorrent
(`http://qbittorrent:8080`, o la IP del NAS si va con `network_mode: host`) y las carpetas de biblioteca de Radarr y Sonarr (`/volume1/media/Peliculas` y `/Series`) se ponen con
las mismas rutas que ya usan ellos. Los archivos nuevos los crea el usuario de la app con la máscara por defecto (`755`): si Radarr o qBittorrent corren con otro usuario y `UMASK=002`,
dales permiso con el grupo (`chmod g+ws` o una ACL de Synology en la carpeta de medios) para que puedan escribir ahí.

### HTTPS y proxy inverso

El panel habla HTTP plano. Si lo abres fuera de tu red, ponle delante tu propio proxy con HTTPS (Caddy, Traefik, nginx…), publica el panel solo en local (`AUR_BIND=127.0.0.1`)
e indica la dirección del proxy en `AUR_TRUSTED_PROXIES` (ver [Seguridad](#seguridad)). El panel no trae proxy propio.

## Flujo de un trabajo

En *Nuevo job* puedes pegar varias rutas, una por línea (hasta 50): se crea un trabajo por línea con las mismas
opciones, y las que fallen se quedan en la lista para corregirlas.

`Cola → Preparación → Revisión → Subida → Completado`

En la **Revisión** ves y corriges, antes de que nada llegue a un tracker: la ficha de TMDb, el tipo y la
resolución, las capturas, el BBCode de la descripción (editable, con vista renderizada) y exactamente qué
campos recibirá cada tracker, con los avisos que harían fallar la subida. Si la ficha de TMDb no es la buena (o no se
encontró), la buscas por título con carátulas y eliges la correcta, o pegas su ID o URL. Un release sin ficha de TMDb se
detiene siempre en revisión, aunque la hayas desactivado. Un trabajo `dry-run` prepara todo pero no sube nada.

**Plantillas de descripción:** en *Ajustes → General* (para todos) y en la ficha de cada tracker puedes escribir una plantilla BBCode con marcadores como `{title}`, `{year}`, `{overview}`, 
`{poster}`, `{trailer}`, `{screenshots}`, `{resolution}`, `{tmdb_url}` o `{imdb_url}` (la lista completa sale en los Ajustes). Es lo que se genera cuando no escribes tú la descripción: 
gana la plantilla del tracker, luego la general y, sin ninguna, el formato de siempre; lo que escribas a mano en la revisión manda sobre todas. Solo se sustituyen los marcadores conocidos 
(un marcador mal escrito se rechaza al guardar) y los vacíos no dejan huecos. La firma del tracker se añade siempre al final.

El **editor de BBCode** (en las plantillas y en la descripción de cada trabajo) tiene botones para negrita, cursiva, subrayado, tachado, centrar, enlace, imagen, vídeo de YouTube, cita, spoiler y lista
(también `Ctrl+B`, `Ctrl+I` y `Ctrl+U`), un botón por cada marcador que lo inserta donde tienes el cursor, y una vista previa que rellena los marcadores con datos de ejemplo. El `{trailer}` se genera como
`[center][youtube]ID[/youtube][/center]`, el vídeo de YouTube del tráiler de TMDb (si el tráiler no es de YouTube, queda un enlace).

La descripción puede ser la misma para todos los trackers o distinta para alguno (casilla «Usar una descripción distinta
solo para…»); la firma de cada tracker se añade siempre al final. Cada tracker puede tener sus reglas en *Ajustes → Editar*
(capturas mínimas, descripción mínima, longitud máxima del nombre, IMDb obligatorio, **grupos prohibidos**, nombres **estilo scene** y un **formato obligatorio del nombre** como expresión regular) y se avisa en la revisión de las que un release incumpla.
El **formato del nombre** de cada tracker puede ser con puntos (`Paper.Birds.2010.1080p.WEB-DL.DDP2.0.H.264`, el de siempre) o con espacios (`Paper Birds 2010 1080p WEB-DL DDP2.0 H.264`):
solo cambia lo que recibe ese tracker (el nombre del release en el panel y el del archivo no se tocan), los puntos que forman parte de un valor (`2.0`, `5.1`, `H.264`) se conservan y las reglas del nombre se comprueban con el nombre ya cambiado.

**Nombre por plantilla:** en *Ajustes → General → Plantilla del nombre* (para todos) o en la ficha de cada tracker se escribe el nombre con tu propio orden (`{title} {year} {resolution} {audio}…`), con una plantilla para Encode/WEB/HDTV, otra para disco y Remux y otra para juegos. **Rellenar con el orden recomendado** pone el de la guía de NOBS. La plantilla de un tracker manda sobre la general, y se puede desmarcar para que reciba el nombre de siempre. Las reglas de capturas y descripción se ajustan en cada tracker, y la revisión avisa de lo que las incumple (audio sin idioma, enlaces de capturas al visor, ficheros con caracteres prohibidos…).

El tipo que recibe el tracker (Full Disc, Remux, Encode, WEB-DL, WEBRip o HDTV) se deduce del nombre (`REMUX`, `x264`, `COMPLETE`…),
de una carpeta de disco (`BDMV`, `VIDEO_TS`) y, si sigue sin estar claro, de MediaInfo (librería `x264`/`x265` o tasa de bits). Es una
deducción: en la revisión puedes cambiar el **Tipo en el tracker** y la **Fuente** (la que va en el nombre) por separado.

Las series se reconocen como episodio (`S01E05`), varios episodios en un archivo (`S01E01E02`, `S01E01-E03`), pack de temporada
(`S01`), varias temporadas (`S01-S03`) o serie completa. Una carpeta llamada solo con el nombre de la serie que contenga episodios de una
misma temporada se trata como pack. Al tracker un pack le llega con episodio 0; MediaInfo y las capturas se sacan del primer episodio
(no del archivo más grande) y las carpetas de muestras y extras se ignoran. La revisión indica qué tipo de contenido se ha detectado.

En *Nuevo job*, el apartado **¿Ya está en los trackers?** busca la película o serie en TMDb (o toma un ID/URL) y pregunta a los trackers marcados si ya tienen algún release —con 
su calidad, tamaño, semillas y enlace—, **antes de preparar nada**. Para series puedes indicar la temporada. Un tracker que no responde se marca como «no se pudo comprobar» 
en lugar de darlo por libre. Es de solo lectura: complementa la comprobación de duplicados que se hace al preparar y al subir.

**Packs incompletos:** al preparar una carpeta de episodios se comprueba que no falte ninguno. Se avisa de los huecos dentro de la numeración (`3, 6–7`), de un pack que empieza 
tarde y, si TMDb conoce la serie, se compara con los episodios **ya emitidos** de esa temporada (los que aún no han salido no cuentan como faltantes; si el pack llega más lejos de lo 
emitido también se avisa). Las temporadas se juzgan por separado y los archivos con varios episodios cuentan. El aviso sale en la revisión y en el registro, y un pack con avisos 
**siempre se detiene en revisión** aunque el trabajo no la pidiera; al aprobar se pregunta si quieres subirlo de todos modos.

**Variantes de juego:** el nombre puede llevar (Beta), (Proto 1), (Alpha), (Pre-Release), (Sample), (Demo), (Auto Demo), (Kiosk), (Taikenban), (Debug), (Switch Online), (Virtual Console), (Alt) o (Rev 1). En *Ajustes → General* marcas cuáles no se suben a los trackers (por defecto todas: nada de esto se sube sin que lo confirmes): el juego se prepara y va a RomM igualmente, pero el trabajo queda como *Descartado* y «Subir de todos modos» lo sube. En una subida masiva (*Cada película o juego por separado*) cada archivo se juzga por su nombre.

**Packs de películas o juegos:** una carpeta con varias películas (o varios juegos) puede subirse de dos formas, a elegir al crear el trabajo (*Si es una carpeta con varios archivos, subir como*): **pack completo**, un solo torrent con todos los títulos (es también lo que hace «Automático»), o **cada película o juego por separado**, un trabajo y un torrent por título, como si hubieras puesto cada uno en una línea. Un pack tiene título y descripción propios, sin ficha de TMDb ni de IGDB: en la revisión se escribe el título (de él sale el nombre del release) y un texto sobre qué es y qué contiene; la descripción generada añade la lista de títulos, un árbol con todos los archivos del pack (carpetas y tamaños, hasta 400 líneas) y las capturas. Las capturas se reparten entre los títulos (una de cada uno mientras haya títulos de sobra; en juegos, imágenes de IGDB de los que se reconocen) y se pueden regenerar en la revisión. **Radarr y RomM se respetan por título**: con *mover a la biblioteca* cada película va a su carpeta de Radarr y cada juego a la carpeta de su plataforma de RomM, y el torrent del pack se arma entonces con enlaces a cada uno (en el mismo volumen, sin duplicar espacio; en otro, se copia y se avisa). Una película o juego que no se pueda colocar se queda donde está y la revisión lo avisa.

Si una subida sale bien en unos trackers y falla en otros, el trabajo queda como completado con los fallos a la vista, y
*Reintentar los fallidos* repite solo esos: los que ya funcionaron no se vuelven a subir.

**Subir a otro tracker después:** en un trabajo completado, el bloque *Subir a otro tracker* lista los trackers configurados que aún no tiene. Marcas los que quieras y, con «Revisar antes de subir» (por defecto),
el trabajo vuelve a *esperando revisión* para que cambies el nombre o la descripción de cada tracker nuevo antes de aprobar; sin esa casilla se sube en cuanto pulsas. Se reutiliza el mismo release (no se
prepara nada otra vez), los trackers donde ya se subió no se repiten y el trabajo conserva el resultado de todos. Necesita que los archivos sigan en su carpeta; la API es `POST /api/jobs/{id}/trackers`.

## Avisos del navegador

En *Cuenta → Avisos del navegador* puedes activar avisos de escritorio cuando un trabajo llega a revisión, se completa o falla. Funcionan **mientras el panel está abierto**
en alguna pestaña y no la estás mirando (se consulta cada 15 s); con el panel cerrado no llega nada, para eso están los avisos de Telegram. Al pulsar el aviso se abre el
trabajo. El navegador solo los permite en HTTPS o en `localhost`, y la preferencia es de cada navegador. El título de la pestaña muestra siempre cuántos trabajos esperan
revisión, p. ej. «(2) AutoUploadrr».

## Notificaciones por Telegram

En *Ajustes → Notificaciones (Telegram)*: crea un bot con **@BotFather** (`/newbot`), escríbele `/start`, pega el token
y pulsa *Detectar chat* para rellenar el chat ID. *Enviar mensaje de prueba* comprueba todo sin guardar. Puedes elegir
si avisa cuando un trabajo espera revisión, se completa o falla, y añadir la dirección del panel para incluir un enlace.
**Desde el propio chat** (activado por defecto; se apaga en el mismo apartado): el aviso de revisión trae botones para aprobar (con confirmación),
cancelar, cambiar tipo, fuente y resolución o la coincidencia de TMDb; un trabajo fallido se reintenta con un botón.
`/trabajos` muestra lo que corre y lo que espera, `/pendientes` solo lo que espera algo de ti. El bot solo obedece al chat configurado, y únicamente si es un
número: usa un chat privado con el bot (en un grupo cualquier miembro podría aprobar subidas) y deja la dirección del panel vacía si no quieres que los mensajes abran el navegador.
La descripción, las capturas y los duplicados siguen revisándose en el panel.

Un fallo de Telegram nunca afecta a un trabajo (queda anotado en su registro). El token se guarda cifrado y no se muestra.

El panel lista los trabajos de 20 en 20 y tiene un buscador (por nombre del release, título, origen o `#número`) que se
combina con el filtro por estado.

## Datos y copias de seguridad

| Qué | Dónde | Notas |
|---|---|---|
| Base de datos, claves cifradas, `.torrent` | volumen Docker `aur-data` (`/data`) | **Haz copia de todo `/data`**, incluido `.secret_key`. Sin esa clave las API keys guardadas no se pueden descifrar. La base de datos es SQLite: ponla en un **disco local** (nunca en una carpeta de red NFS o SMB, donde los bloqueos de SQLite fallan). |
| Tus archivos | `MEDIA_DIR` (por defecto `./media`), montado en `AUR_MEDIA_PATH` (por defecto `/media`) | Los archivos subidos desde el navegador van a `<AUR_MEDIA_PATH>/uploads` (o a `<AUR_UPLOAD_PATH>/uploads`). |

### Carpeta vigilada

En *Ajustes → Carpeta vigilada* eliges una carpeta dentro de los medios (por ejemplo `media/inbox`, que en Docker es `/media/inbox`):
cada archivo de vídeo o carpeta con vídeos que aparezca se convierte en un trabajo con los trackers que elijas. Se revisa cada 30
segundos, espera a que lleve un minuto sin cambios, ignora ocultos, parciales y enlaces simbólicos, y no repite lo ya visto
(*Olvidar lo ya visto* lo vuelve a recoger). **Siempre pide revisión**: la carpeta vigilada nunca sube nada por su cuenta.

### Capturas más pequeñas

Las capturas se guardan como PNG con la compresión al máximo (*Ajustes → General → Optimizar las capturas*): el mismo fotograma, sin pérdida, en
un archivo menor, que sube antes y cabe mejor en los límites de los hosts. La opción `optimize_images` de tu `config.py` se importa a este ajuste.

### Capturas HDR y a medida

Los vídeos HDR (HDR10, Dolby Vision, HLG) salen apagados si se guardan tal cual, así que las capturas se **convierten a SDR** con tone-mapping
(curva Hable, BT.709); se puede desactivar en *Ajustes → General*. Si el `ffmpeg` no sabe hacerlo, se toma la captura sin convertir y el registro
lo dice. En la revisión, **En estos instantes** captura fotogramas exactos (`90`, `1:30`, `1:02:03`; de 1 a 12, separados por comas) en lugar
de repartirlos por el vídeo. Dolby Vision perfil 5 (sin capa base HDR10) no se convierte bien con este método.

### Espacio en disco

En *Ajustes → Cola y espacio* puedes fijar un **espacio libre mínimo** (GB): no se aceptan subidas desde el navegador que dejen el disco con
menos libre que eso, y el panel avisa cuando está por debajo. 0 lo desactiva.

### Limpieza del historial

En *Ajustes → Mantenimiento* puedes borrar automáticamente (cada hora) los trabajos **terminados** con más de N días,
junto con su registro y sus capturas y `.torrent` temporales. Viene desactivada (0). Nunca toca trabajos activos ni
pendientes de revisión, y no borra los vídeos: qBittorrent puede estar sembrándolos.

### Probar un tracker

En *Ajustes → Trackers*, el botón **Probar** hace consultas de solo lectura al tracker: comprueba que responde, que la API key vale
y si los ids de categoría, tipo y resolución significan lo que esperamos (los compara con el nombre que el propio tracker da a
torrents que ya tiene). Un id sin ningún torrent de muestra queda «sin confirmar»; uno que no cuadra se marca para corregirlo en
*Editar → Ids*. No sube nada.

### Copias de seguridad de la base de datos

En *Ajustes → Copias de seguridad* puedes activar una copia diaria de la base de datos (trabajos, usuarios, ajustes) en `/data/backups`,
elegir cuántas se conservan (7 por defecto), crear una ahora y descargar o borrar las que ya hay. Se hacen con la copia en caliente de SQLite,
así que son válidas aunque haya trabajos en marcha. **La copia no incluye `.secret_key`** (un archivo con los datos y su clave a la vez dejaría el cifrado
en nada): guárdala aparte, porque sin ella las API keys guardadas no se pueden descifrar. **Restaurar:** botón *Restaurar* junto a cada copia. Antes la comprueba (que no esté dañada, que sea de esta aplicación, que tenga usuarios y que sus ajustes se puedan
descifrar con la clave secreta actual), la deja preparada y el cambio se hace **al reiniciar el servidor** —nunca con la base abierta—: el panel ofrece *Reiniciar ahora*
(avisa si hay trabajos en marcha; apaga el servidor y Docker lo arranca de nuevo gracias a `restart: unless-stopped`) o puedes reiniciar tú el contenedor. La base de datos
sustituida se guarda como `pre-restore-*` en la misma lista (esas no se borran solas), así que se puede deshacer restaurándola. Si algo falla al arrancar, no se toca la base de
datos actual y el panel lo cuenta. La copia diaria vive en el mismo volumen que los datos: descarga alguna de vez en cuando para tenerla fuera.

### Copias cifradas y rotación de la clave secreta

**Copias cifradas:** en *Ajustes → Mantenimiento y diagnóstico → Copias de seguridad* puedes marcar *Cifrar las copias con una contraseña*. Las copias nuevas se guardan como `.db.enc`
(clave derivada con scrypt, contenido sellado con AES; una contraseña equivocada o una copia dañada se detectan) y nunca queda al lado la versión sin cifrar. La contraseña
es **distinta de la clave secreta de la aplicación a propósito**: es la que escribes y guardas fuera, y sin ella la copia no se abre ni hay forma de recuperarla. Para restaurar una cifrada
se usa la contraseña guardada o se te pide otra.

**Rotar la clave secreta:** *Cambiar la clave secreta…* genera una clave nueva y re-cifra de una vez (en una sola transacción: o todo o nada) las claves de trackers, TMDb, qBittorrent y
Telegram y los secretos del doble factor. Se cierran todas las sesiones salvo la tuya. Pide tu contraseña. Si la clave se cayó a medias (proceso cortado entre el re-cifrado y el cambio de
archivo) el siguiente arranque la termina o la deshace solo. **Las copias hechas antes de rotar solo se pueden restaurar con la clave anterior**, que no se conserva (para eso se rota);
una clave definida en `AUR_SECRET_KEY` no se puede cambiar desde el panel.

### Reintentos automáticos

Si el tracker no responde un momento (sin conexión, 429/503, tiempo agotado, 5xx), la comprobación de duplicados y la subida se repiten
solas hasta 2 veces (ajustable en *Ajustes → Reintentos con los trackers*), esperando 15 s, 30 s… Una subida **nunca se repite a ciegas**:
solo se reintenta de inmediato si el tracker seguro no la procesó (sin conexión, 429, 503); tras un tiempo agotado o un 500/502/504 se
comprueba primero si el release ya está en el tracker (y entonces se da por subido) y, si no se puede comprobar, queda como fallida.
Un rechazo normal (422, clave incorrecta…) no se reintenta. Cada espera queda en el registro del trabajo.

### API con token (autobrr, scripts, Prometheus)

En *Cuenta → Tokens de API* creas un token (se muestra una sola vez; la base de datos solo guarda su huella) y lo usas en lugar de iniciar sesión:

```bash
curl -X POST http://panel:8000/api/jobs -H "Authorization: Bearer aur_…" -H "Content-Type: application/json"   -d '{"source":"/media/Mi.Pelicula.2020.1080p.WEB-DL.mkv","trackers":["TRACKER"],"review":true}'
```

Un token actúa como su dueño pero **solo puede crear y consultar trabajos** (`POST/GET /api/jobs` y `GET /api/jobs/{id}`; y `GET /api/metrics` si el dueño es administrador): no puede
aprobar subidas, leer ajustes ni crear más tokens. Se revoca desde la misma pantalla y desaparece si se borra el usuario; cambiar la contraseña
**no** lo revoca. Acepta `Authorization: Bearer`, `X-Api-Key` o, para programas que solo saben enviar usuario y contraseña, *Basic* con el token como contraseña.

No hay webhook de entrada: Sonarr y Radarr no crean trabajos en AutoUploadrr. Es AutoUploadrr quien los avisa a ellos (ver *Avisar a Radarr y Sonarr* más abajo).

### Documentación de la API (Swagger)

*Cuenta → Tokens de API → Documentación de la API (Swagger)* abre `/api/docs`: todas las rutas agrupadas, con sus parámetros y respuestas, y **Try it out** para probarlas con tu sesión
(la página añade sola la cabecera `X-AUR-CSRF` que piden las peticiones que cambian algo). `/api/openapi.json` es el esquema OpenAPI, por si quieres generar un cliente. Las dos
exigen haber iniciado sesión (un visitante va a la pantalla de acceso; un token de API no sirve, solo la sesión), porque listan todas las rutas. Swagger UI viaja dentro del panel
(el build lo copia a `docs-assets`), así que funciona sin Internet y con la política de seguridad del panel; si ejecutas el backend sin haber compilado el panel, la página no tiene sus archivos.
Para llamar a la API desde fuera, el botón **Authorize** acepta un token `aur_…` (recuerda que solo vale para crear y consultar trabajos).

### Importar desde qBittorrent

En *Ajustes → Importar desde qBittorrent* eliges una **categoría** de qBittorrent: cada minuto se consulta y, por cada torrent que termine allí, se crea un
trabajo que apunta a sus archivos y **siempre espera tu revisión**. Sirve para el flujo «descargo con qBittorrent, marco la categoría, reviso y subo».
No se importa dos veces el mismo torrent (*Olvidar lo ya importado* lo vuelve a ofrecer), los torrents que siembra esta app (etiquetados con el nombre
del tracker) se ignoran, y la categoría no puede ser la misma en la que esta app siembra sus subidas. La ruta que da qBittorrent debe existir dentro de las
carpetas de medios; si la ve distinta, usa la *traducción de rutas* de *Ajustes → Automatización*. No requiere tocar qBittorrent, solo las credenciales que ya configuraste.

### Estadísticas

En el Panel, el apartado desplegable **Estadísticas** (7, 30 o 90 días) muestra los trabajos completados y fallidos por día en un gráfico, cuántas subidas a trackers fueron 
correctas o rechazadas, el tiempo medio de un trabajo completado, el resultado **por tracker** y los **errores más frecuentes** (agrupados aunque cambien los números, 
direcciones o nombres de archivo). Los *dry-run* no cuentan como subidas, los días son UTC y cada persona ve solo sus trabajos (un administrador ve todos).

### Atajos de teclado en la revisión

Con un trabajo abierto en revisión: **Ctrl + Intro** (o Cmd + Intro) aprueba y sube, igual que el botón (con el mismo aviso si quedan avisos sin resolver); **J** y **K** pasan 
al siguiente o al anterior de los trabajos pendientes de revisión (arriba se ve «2 de 5 en revisión» con flechas); **?** muestra la ayuda y **Esc** cierra. Las letras solo 
actúan cuando no estás escribiendo en un campo, y nunca con Ctrl/Cmd/Alt, para no pisar los atajos del navegador.

### Avisos que desaparecen solos

Los resultados que no hace falta conservar (*Ajustes guardados*, *Tracker guardado*, el resultado de una acción en lote, un cambio en *Usuarios*) salen como avisos 
en la esquina que se cierran solos (más tiempo si son errores o largos). El mismo mensaje no se apila. Mientras cargan el Panel, un trabajo o los Ajustes se ven 
barras grises de relleno en lugar de «Cargando…».

### Subir archivos desde el navegador

En *Nuevo job* puedes **arrastrar vídeos** (o elegirlos) a la zona punteada: se envían al servidor en streaming con barra de progreso, se guardan en
la subcarpeta `uploads` (sin sobrescribir nada: si el nombre existe se añade `-1`, `-2`…) y su ruta se añade sola a la lista de trabajos. Solo vídeos (`.mkv`, `.mp4`, `.m2ts`…),
nunca más del máximo configurado (`AUR_MAX_UPLOAD_GB`, 50 por defecto, 0 = sin límite) ni de lo que deje libre el disco respetando el espacio mínimo de *Cola y espacio*. Un envío cortado no deja
restos, y los `.part` de más de un día se borran al arrancar. Los archivos subidos son tuyos: no se borran al borrar el trabajo.

### Acciones en lote

En el Panel, la casilla de cada fila (y la de la cabecera, que marca toda la página) selecciona trabajos y aparece una barra para **reintentar, cancelar, cambiar la prioridad 
o borrar** todos a la vez. Cada trabajo sigue las reglas de su propia acción (solo se borran los terminados, solo se reintentan los fallidos o cancelados, cada persona solo 
toca los suyos): los que no pueden se cuentan con su motivo y se quedan seleccionados, y los demás siguen adelante. Máximo 100 por vez. Cambiar de página o de filtro 
quita la selección.

### Controles de la cola

- **Pausar la cola** (botón en el Panel, solo administradores): deja de empezar trabajos; los que están en curso terminan y nada se cancela. Se
  recuerda al reiniciar.
- **Prioridad** (Alta / Normal / Baja) en el detalle de cada trabajo: los de prioridad alta empiezan antes; a igual prioridad, por orden de llegada.
- **Subidas a la vez** (*Ajustes → Cola y espacio*): límite aparte, además de `AUR_WORKERS`. 0 = sin límite. Un trabajo que espera su turno
  sigue en cola y lo anota en su registro. Se aplican sin reiniciar.

### Diagnóstico

En *Ajustes → Mantenimiento y diagnóstico*, **Ejecutar el diagnóstico** comprueba de una vez TMDb, los hosts de imágenes, qBittorrent, Telegram, cada tracker 
(clave, conexión y ids), ffmpeg (y si puede convertir HDR), MediaInfo y las carpetas con su espacio libre. Cada línea sale como correcta, aviso, 
fallo u omitida, con qué arreglar. Solo lee: no sube imágenes de prueba (de los hosts solo comprueba que responden, no la clave), no manda mensajes ni 
añade nada a qBittorrent, y sus mensajes nunca repiten claves ni el texto de un error de red. Usa lo que está guardado.

### Avisar a Radarr y Sonarr

En *Ajustes → Automatización → Radarr y Sonarr* pones la dirección, la clave de API y el perfil de calidad de cada uno (**Probar y cargar perfiles** comprueba la conexión). Con
eso, el botón **Añadir a Radarr/Sonarr** del detalle de un trabajo (una vez preparado, con ficha de TMDb) y, si lo activas, el aviso automático al empezar la subida
(es decir, cuando el título ya está revisado) hacen esto: añaden la película a Radarr o la serie a Sonarr **apuntando a la carpeta de tus archivos**, **sin vigilarla y sin
buscar nada**, y les mandan reescanear esa carpeta para que registren lo que ya hay. No se mueve ni se renombra ningún archivo (pueden estar sembrándose) y, si el
título ya estaba en su biblioteca, no se toca. Para las series, Sonarr usa el id de TVDB, que se pide a TMDb. Radarr y Sonarr deben ver esas carpetas **en la misma ruta** que AutoUploadrr;
si no, se usan al revés las reglas de *traducción de rutas* de *Ajustes → Automatización*. Los trabajos de prueba (dry-run) no avisan solos. Probado con Radarr y Sonarr reales en el entorno de pruebas (con tus instalaciones, no).

#### Que Radarr y Sonarr renombren el archivo

Cada programa tiene la opción **Que Radarr/Sonarr renombre los archivos antes de subir**. Con ella, **antes de preparar el release**, AutoUploadrr:
1. busca el título en TMDb a partir del nombre del archivo (lo mismo que ya hacía al preparar);
2. lo registra en Radarr (película) o Sonarr (serie) **sin vigilar y sin buscar**, apuntando a la carpeta del archivo, y espera a que reconozcan el archivo;
3. les pide que lo **renombren con su formato** y espera a que terminen;
4. **prepara el release con el archivo ya renombrado**: el nombre nuevo alimenta los metadatos, MediaInfo y las capturas salen del archivo con su nombre nuevo, y el `.torrent` se crea con él.

Si no hay coincidencia en TMDb en ese momento (o tú la corriges en la revisión), la comprobación se repite justo antes de subir con la ficha ya elegida; si la corriges, el título
equivocado que se había registrado se **quita de Radarr/Sonarr** (nunca se borran archivos). Si algo falla (el programa no responde, no reconoce el archivo, tarda demasiado, tiene
desactivado «Renombrar películas/episodios», o ya tenía ese título en **otra carpeta**, en cuyo caso renombraría sus archivos y no estos), **no se sube nada** y el trabajo falla con el
motivo; se reintenta desde el panel y, si el programa ya había renombrado el archivo, el reintento lo encuentra. Los dry-run no se renombran, porque cambia nombres de verdad. Ten en cuenta:
- **Radarr y Sonarr traen «Renombrar películas/episodios» desactivado** (*Ajustes → Gestión de medios*). Hay que activarlo; si no, AutoUploadrr lo avisa en vez de no hacer nada.
- El nombre es el de **su formato** (*Ajustes → Gestión de medios → Nomenclatura*). El de serie de Radarr, `{Movie Title} ({Release Year}) {Quality Full}`, **no lleva el grupo**
  (`-GRUPO`) ni el códec; si los quieres en el nombre del release, añade `{Release Group}` y similares a su formato. La calidad (`Bluray-1080p`…) la decide Radarr mirando el vídeo.
- **Mover a la biblioteca** (opción aparte, con carpeta de biblioteca: `/media/movies`, `/media/tv`…): en vez de renombrar donde está, el programa **importa (mueve) el archivo** a su biblioteca, con su carpeta y nombre; el release se prepara y se siembra desde ahí. Solo para archivos sueltos (una carpeta o pack se renombra donde está) y, si la biblioteca ya tiene archivo de ese título/episodio, falla sin sobrescribir. Probado con Radarr y Sonarr reales.
- Renombran **archivos, no la carpeta** que los contiene (sigue llamándose igual). Con un solo archivo el `.torrent` es de ese archivo y lleva el nombre bueno.
- Para una serie suelta, el episodio se queda en la misma carpeta; en un pack, Sonarr puede ordenar los episodios en carpetas de temporada.
- Con esta opción activa ya no hace falta el aviso automático: el registro lo hace el propio renombrado.
- Probado con servidores simulados **y con un Radarr 6 real** (entorno de pruebas: registro, renombrado y recuperación tras un corte). **Sonarr real, sin probar.**

### Buscar películas y series y ver dónde están

*Buscar* (en el menú) busca en TMDb y, con **¿Dónde verla?**, muestra las plataformas que tienen el título en el país elegido (se recuerda; por defecto el de tu
navegador): con suscripción, gratis, gratis con anuncios, alquiler y compra. Necesita la clave de TMDb de Ajustes. Los datos de plataformas son de JustWatch,
a través de TMDb. TMDb da **un enlace a su página de «dónde ver»** (ese es el enlace principal de cada título) pero no la dirección propia de cada plataforma:
para Netflix, Prime Video, Apple TV, YouTube, Google Play, Filmin y Max se añade un enlace que **busca el título** en ella, que puede dejar de funcionar si
la plataforma cambia sus direcciones; el resto aparece sin enlace propio. Al abrir la página aparecen las **tendencias de la semana** de TMDb, y cada título tiene **Recomendaciones** (lo que TMDb relaciona con él, o sus títulos parecidos si no tiene recomendaciones), cada una con su «¿Dónde verla?». El checkbox **Solo las que ya están en plataformas** (activado por defecto, se recuerda) quita de la búsqueda, las tendencias y las recomendaciones los títulos que ninguna plataforma tiene en ese país, y cada tarjeta muestra en cuáles está; alquiler y compra también cuentan como «estar en una plataforma». Si TMDb falla al consultar un título, ese título se deja en la lista en vez de descartarlo. Para ello el servidor consulta las plataformas de cada resultado (hasta unos 24 por lista) y guarda las respuestas unas horas. Solo informa.

### Avisos push (con el panel cerrado)

*Cuenta → Avisos push* activa las notificaciones del navegador en ese dispositivo, también con el panel cerrado: llegan al dueño del trabajo y a los
administradores cuando un trabajo llega a revisión, se completa o falla. El servidor genera su propia clave VAPID la primera vez (guardada cifrada, así que
la rotación de la clave secreta la cubre), el aviso viaja cifrado por el servicio de tu navegador (Google, Mozilla, Microsoft o Apple) y solo lleva el título del trabajo.
Necesita **HTTPS o localhost** (si entras desde otra máquina, sírvelo detrás de HTTPS) y que el servidor pueda salir a Internet. Solo se aceptan direcciones de esos
servicios, y que resuelvan a IPs públicas: el servidor nunca llama a una dirección escrita a mano. Cada usuario puede tener hasta 20 dispositivos; los que el servicio
da por muertos se olvidan solos. Con el service worker y el manifiesto el navegador también ofrece «instalar» el panel como aplicación.

**Sin probar con un navegador y un servicio push reales**: el cifrado y la firma se comprueban en las pruebas (se descifra el aviso como lo haría el navegador), pero el
panel integrado de las pruebas no permite notificaciones ni registrar el service worker, así que la activación de extremo a extremo queda por ver en tu navegador.

### Idioma y accesibilidad

El selector **ES/EN** de la barra superior cambia el idioma del panel y se recuerda en el navegador; la primera vez sigue al idioma del navegador. Todo el panel está
traducido, también los avisos de revisión y los errores fijos del servidor. Siguen en español lo que el servidor escribe con datos libres (por ejemplo el texto de un error de un servicio externo) y el registro de actividad en lo que no sea un mensaje habitual. Para traducir un texto nuevo se envuelve con `t("…")` y se añade su versión en `frontend/src/locales/en.ts` (los mensajes del servidor con números o nombres, en `locales/patterns.ts`); una prueba
avisa si falta alguna.

Para el teclado y los lectores de pantalla hay un enlace *Saltar al contenido*, el foco pasa al contenido al cambiar de página y el título de la pestaña
dice en qué página estás. Se pasó axe-core sobre todas las pantallas en tema claro y oscuro sin fallos; no se ha probado con un lector de pantalla.

### Métricas y registro del servidor

`GET /api/metrics` devuelve métricas en el formato de texto de Prometheus: trabajos por estado, resultados por tracker (sin contar los
ensayos), cola (en espera, en pausa), etapas activas, disco libre y total, sesiones abiertas y peticiones HTTP por método y clase de
estado. Solo la lee un administrador, y como token de API sirve el de un administrador:

```yaml
scrape_configs:
  - job_name: autouploadrr
    metrics_path: /api/metrics
    authorization: { credentials: "aur_…" }   # token creado en Ajustes → API
    static_configs: [{ targets: ["autouploadrr:8000"] }]
```

*Ajustes → Mantenimiento → Registro del servidor* muestra los últimos 2000 mensajes que ha anotado el servidor (filtro por nivel, búsqueda,
actualización automática y descarga como texto). Se guardan solo en memoria y se borran al reiniciar. Antes de guardarse se ocultan las claves
en URLs (`key=`, `api_key=`, `token=`…), los `Bearer`, los passkeys de `/announce/…`, el token del bot de Telegram, la cookie de sesión y los
tokens de API. Los tokens de API **no** pueden leer el registro, solo las métricas.

### Restos de trabajos

En *Ajustes → Mantenimiento*, **Buscar restos** lista las carpetas de medios (`job-N-…`) y de archivos temporales que ya no pertenecen
a ningún trabajo, con su tamaño. Las marcas para borrar las eliges tú (los temporales vienen marcados; los medios, no) y se pide
confirmación. Solo se tocan carpetas con nombre de trabajo dentro de las de medios y temporales: nunca tus propias carpetas ni enlaces
simbólicos. Un archivo puede estar sembrándose en qBittorrent aunque su trabajo ya no exista: mira la lista antes.

## Doble factor y auditoría

**Doble factor (TOTP):** en *Cuenta → Doble factor* cada usuario puede exigir, además de la contraseña, un código de 6 dígitos de una app de
autenticación (Aegis, Google Authenticator, 1Password, Authy…). Se añade la cuenta **escaneando un código QR** (o escribiendo la clave a mano si no puedes; el QR se dibuja en el propio servidor, sin servicios externos) y se confirma con un
código; entonces salen **8 códigos de recuperación** de un solo uso, que se muestran una única vez. Equivocarse con el código cuenta como equivocarse
con la contraseña (5 fallos = 15 minutos de espera), un código no se acepta dos veces y desactivarlo pide contraseña y código. La clave se guarda cifrada.
Si alguien pierde el móvil y los códigos, un administrador puede quitarle el doble factor en *Usuarios*. Los tokens de API son otra credencial y no lo usan.

**Auditoría** (*Auditoría*, solo administradores): registra accesos (buenos, fallidos y bloqueos), cambios de contraseña, altas y bajas de usuarios, cambios de ajustes
(qué campos, nunca sus valores) y de trackers, tokens, creación, aprobación, cancelación, reintento y borrado de trabajos, y qué trackers recibieron cada subida.
Cada entrada lleva usuario, dirección IP (la real si configuraste `AUR_TRUSTED_PROXIES`) y detalle, sobrevive al borrado del usuario y se conserva 365 días.

## Seguridad

- Sirve el panel detrás de HTTPS si lo abres fuera de tu red. No lo expongas en claro.
- **Límites de peticiones:** una misma dirección no puede pasar de 1200 peticiones por minuto a la API (`AUR_RATE_LIMIT_PER_MINUTE`, 0 = sin límite; no cuentan la comprobación de salud ni el
  registro en vivo), y las rutas más delicadas o caras tienen el suyo, contado por persona: cambiar contraseña y desactivar el doble factor (10 por hora, para que una sesión robada no pueda adivinar
  contraseñas ni códigos), rotar la clave (5 por hora), diagnóstico (6 por minuto), subida de archivos, copias, búsquedas en TMDb, etc. Pasado el límite se responde 429 con el tiempo
  de espera (`Retry-After`). Tras un proxy de confianza se cuenta la dirección real de cada visitante. El bloqueo del login (5 fallos = 15 minutos) sigue aparte.
- Las contraseñas usan bcrypt, y las claves de trackers, hosts y qBittorrent se guardan cifradas y nunca se devuelven por la API.
- Tras 5 intentos fallidos de un mismo correo (o 20 desde una misma dirección) el login espera 15 minutos. Detrás de un proxy inverso
  todas las peticiones parecen venir de la misma dirección: indica la del proxy en `AUR_TRUSTED_PROXIES` (por ejemplo
  `["172.18.0.0/16"]`) y el límite pasará a contar la dirección real de cada visitante (cabecera `X-Forwarded-For`, que solo se
  cree si la petición llega desde un proxy de esa lista). Sin ella, el límite se comparte entre todos los visitantes.
- La sesión del panel va en una **cookie `HttpOnly`** (`SameSite=Strict`, y `Secure` cuando entras por HTTPS, también tras un proxy de confianza que lo indique): ningún script, 
  ni uno inyectado en la página, puede leerla, a diferencia de un token en `localStorage` como antes (al actualizar hay que volver a entrar una vez). Como el navegador la envía sola, 
  toda petición que cambia datos y viene de la cookie debe llevar además la cabecera `X-AUR-CSRF` y, si trae `Origin`, ser del mismo sitio (protección CSRF). Los scripts con 
  `Authorization: Bearer` o con un token de API no usan la cookie y no se ven afectados. El `token` que devuelve el login sigue ahí para ellos.
- Todas las respuestas llevan cabeceras de seguridad: **Content-Security-Policy** (solo recursos propios; imágenes de https; sin scripts en línea), `X-Frame-Options: DENY`, `nosniff`, 
  `Referrer-Policy`, `Permissions-Policy` y, por HTTPS, `Strict-Transport-Security`.
- Cada acceso es una **sesión** que se puede ver y cerrar: *Cuenta → Sesiones abiertas* lista dispositivo, dirección IP, cuándo entró y su última actividad, marca la actual y permite 
  cerrar una o todas las demás; un administrador puede cerrar todas las de otro usuario en *Usuarios*. Cerrar una sesión surte efecto al instante (el token solo vale mientras 
  exista su sesión), y las caducadas se limpian solas. Al actualizar desde una versión anterior hay que volver a entrar una vez.
- Cambiar una contraseña cierra todas las demás sesiones de esa cuenta; restablecerla (administrador) o borrar al usuario también.
- Las rutas locales solo valen dentro de `AUR_MEDIA_ROOTS`.

## Configuración (`.env`)

| Variable | Para qué |
|---|---|
| `AUR_BOOTSTRAP_ADMIN_EMAIL` / `_PASSWORD` | Primer administrador; solo se usa si aún no hay usuarios |
| `AUR_SECRET_KEY` | Clave fija para tokens y cifrado (si no, se genera en `/data`). Cambiarla invalida lo guardado |
| `AUR_TRUSTED_PROXIES` | Direcciones o rangos de tus proxies inversos, como lista JSON, para que el límite de intentos de login use la IP real del visitante |
| `AUR_PORT` / `AUR_BIND` | Puerto del panel (por defecto 8000) y dirección en la que se publica (por defecto `0.0.0.0`; `127.0.0.1` para dejarlo solo en esta máquina) |
| `AUR_IMAGE` | Imagen que ejecutar (por defecto `ghcr.io/davbuild/autouploadrr:latest`; fija una versión) |
| `AUR_MAX_UPLOAD_GB` | Tamaño máximo de un vídeo subido desde el navegador (por defecto 50; 0 = sin límite) |
| `AUR_RATE_LIMIT_PER_MINUTE` | Peticiones por minuto que puede hacer una misma dirección a la API (por defecto 1200; 0 = sin límite) |
| `AUR_WORKERS` | Trabajos simultáneos |
| `AUR_SEED_DEFAULTS` | `false` para que una instalación nueva empiece vacía, sin los trackers, plantillas y hosts predefinidos (por defecto `true`) |
| `MEDIA_DIR` | Carpeta del equipo montada en `/media` |

Todos los ids y ajustes predefinidos (trackers, ids de UNIT3D y de juegos, plantillas, códigos de idioma, firma y ajustes generales) están en la carpeta [`backend/app/preset`](backend/app/preset): [`general.toml`](backend/app/preset/general.toml) y una subcarpeta con su `presets.toml` por cada tracker (para añadir uno basta con crear la suya). Se aplica a instalaciones nuevas y a trackers que añadas después; lo ya guardado en el panel no cambia.

## Actualizar

```bash
git pull
docker compose pull && docker compose up -d      # para construirla desde este código: ver docker-compose.build.yml
```

Esto **reinicia el contenedor**: hazlo cuando no haya trabajos en curso. Los trabajos
sin terminar se reanudan solos. Los datos están en el volumen `aur-data`
y en `MEDIA_DIR`, así que sobreviven. Para quitar todo: `docker compose down` (conserva los datos) o `docker compose down -v` (**borra también la base de datos y la clave secreta**).

## Versiones

Cada compilación sabe qué versión es: el pie del panel muestra la versión y el commit, y `GET /api/version` (con sesión) lo devuelve. Los cambios de cada versión están en
[`CHANGELOG.md`](CHANGELOG.md).

## Límites conocidos

- Solo trackers **UNIT3D** y solo **qBittorrent**. Los ids de categoría, tipo y resolución son los de fábrica de UNIT3D;
  si un sitio los numera distinto, se corrigen en la ficha del tracker (*Ajustes → Editar → Ids*).
- Para sembrar, qBittorrent debe ver los archivos en la **misma ruta** que la app (`/media/…`).
- Un tracker UNIT3D **reescribe el `.torrent`** que recibe (lo marca privado y le pone su `source`), y eso cambia su hash: solo su copia es reconocida por su announce. Por eso, tras una
  subida correcta AutoUploadrr baja la copia del tracker (su enlace de descarga, solo si es de la misma dirección que el tracker) y siembra y ofrece **esa**; si no puede, avisa en el registro y
  usa la generada, que puede no ser reconocida (en ese caso baja el `.torrent` de la web del tracker y comprueba en qBittorrent).
- El host de imágenes **imgbox** no tiene API oficial: se sube siguiendo los mismos pasos que su web (página de inicio → token → envío), sin clave. Si imgbox cambia esos pasos la subida falla con un mensaje claro y se usa el siguiente host de la lista. **No se ha podido probar contra el servicio real** (cuando lo intenté devolvía «queue full»); solo contra un servidor simulado.
- El registro de cada trabajo y los errores del panel y de la API están en español (incluidas las validaciones de formularios y el «no se pudo conectar»
  del navegador). Los mensajes que devuelven servicios externos (un tracker, TMDb, Telegram, qBittorrent) se
  muestran tal cual.

## Entorno de pruebas

Para probar AutoUploadrr con Radarr, Sonarr, qBittorrent y un tracker de mentira sin tocar tu instalación ni ningún tracker real, hay un Docker Compose aparte:

```bash
docker compose -f docker-compose.test.yml up -d --build      # el servicio `setup` lo conecta todo solo
docker compose -f docker-compose.test.yml logs setup         # qué ha conectado y qué falta
```

Panel en `http://localhost:8010`. Todo está explicado en [`test-env/README.md`](test-env/README.md): puertos, accesos, qué probar y cómo limpiarlo.

## Licencia

Copyright © 2026 [davbuild](https://github.com/davbuild), autor original.

[GPL-3.0 o posterior](LICENSE). Puedes usarlo, modificarlo y redistribuirlo; las versiones que distribuyas deben ir con su código y bajo la misma
licencia. Con los términos adicionales de [`NOTICE`](NOTICE) (sección 7 de la GPL), toda copia o versión modificada debe conservar el nombre del
autor original, en el código y en el pie del panel, e indicar que está modificada.

## Desarrollo

```bash
cd backend  && uv sync --group dev && uv run ruff check . && uv run mypy app && uv run pytest -n auto   # API, pipeline y adaptadores
cd frontend && npm install && npm run typecheck && npm test && npm run build  # panel (Vite + React)
```

Las pruebas de extremo a extremo (`frontend/e2e`, Playwright) recorren el panel en Chromium contra una instancia desechable; cómo lanzarlas está en `frontend/e2e/README.md`.
