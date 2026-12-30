# Entorno de pruebas

Un entorno aparte y desechable para probar AutoUploadrr con Radarr, Sonarr, qBittorrent y un tracker UNIT3D de mentira, todo en un mismo
Docker Compose y con la misma carpeta `/media` en todos (así todos ven las mismas rutas). No toca tu instalación real: otro nombre de proyecto
(`aur-test`), otros puertos y otros volúmenes. Las claves son valores inventados, solo para esto.

| Servicio | Dirección desde tu máquina | Dentro de la red de Docker |
|---|---|---|
| AutoUploadrr (construido desde este código) | http://localhost:8010 | `http://autouploadrr:8000` |
| Radarr | http://localhost:17878 | `http://radarr:7878` |
| Sonarr | http://localhost:18989 | `http://sonarr:8989` |
| qBittorrent | http://localhost:18081 | `http://qbittorrent:8080` |
| Tracker de mentira | http://localhost:18099 | `http://tracker:8099` |

Panel: `test@example.com` / `test-password-123`. qBittorrent: `admin` / `adminadmin`. Radarr y Sonarr no piden acceso. Claves de API de prueba:
`0123456789abcdef0123456789abcde1` (Radarr) y `…cde2` (Sonarr). El tracker de mentira acepta cualquier clave.

## Arrancar

```bash
mkdir -p test-env/media/downloads test-env/media/movies test-env/media/tv      # en Linux: sudo chown -R 10001:10001 test-env/media
docker compose -f docker-compose.test.yml up -d --build
docker compose -f docker-compose.test.yml logs setup                            # qué ha conectado el servicio `setup` y qué falta
bash test-env/sample-media.sh                                                   # dos vídeos de prueba en /media/downloads (la carpeta de qBittorrent)
```

La primera vez descarga las imágenes (Radarr, Sonarr, qBittorrent) y construye la de AutoUploadrr. El servicio `setup` espera a que la app esté
sana y entonces configura todo sin que hagas nada; Radarr y Sonarr tardan un minuto en arrancar y los espera hasta 3 minutos. El tracker y
qBittorrent se configuran **primero y por separado**, así que aunque Radarr o Sonarr no estén listos, esos dos quedan hechos. Si el log de `setup`
dice «Missing: …», repítelo cuando estén arriba (se puede ejecutar las veces que quieras):

```bash
docker compose -f docker-compose.test.yml run --rm setup            # o con --rename / --auto
```

`setup` (`configure.py`) deja AutoUploadrr listo: crea las carpetas de biblioteca de Radarr (`/media/movies`) y Sonarr (`/media/tv`), conecta
ambos con su perfil de calidad, conecta qBittorrent (usuario `admin`, contraseña `adminadmin`), añade el tracker `STUB` y lo marca por defecto.
Opciones: `--rename` (Radarr/Sonarr renombran antes de subir) y `--auto` (los avisa solos al empezar la subida). Para tener fichas de TMDb,
exporta `TMDB_API_KEY` antes del `up` (o antes de repetir `setup`) (no se guarda en ningún fichero del repositorio) o ponla en Ajustes.

## Qué probar

1. **Subida a un tracker:** Panel → Nuevo job → ruta `/media/downloads/Blade.Runner.1982.1080p.BluRay.x264-TEST.mkv`, tracker `STUB`. Sin `dry-run`
   sube de verdad al tracker de mentira: lo ves en http://localhost:18099 con todos los campos que habría recibido, y qBittorrent lo siembra.
2. **Avisar a Radarr/Sonarr:** abre el trabajo ya preparado → **Añadir a Radarr** (o **Añadir a Sonarr** para la serie). Aparece en su biblioteca, sin
   vigilar y sin buscar nada.
3. **Renombrar antes de subir:** ejecuta `docker compose -f docker-compose.test.yml run --rm setup --rename` (activa también «Renombrar películas/episodios» en Radarr y Sonarr, que
   vienen desactivados) y crea otro trabajo con una **ficha de TMDb** (hace falta la clave `TMDB_API_KEY`): el archivo cambia de nombre en `test-env/media/downloads/` antes de
   prepararse el release.
4. **Importar desde qBittorrent:** en Ajustes activa la importación de la categoría `autouploadrr`.
5. **Swagger:** http://localhost:8010/api/docs.

## Limpiar

```bash
docker compose -f docker-compose.test.yml down -v      # borra también los volúmenes de este entorno (no los de la instalación real)
rm -rf test-env/media
```

## Qué no incluye

Prowlarr o un indexador: Radarr y Sonarr se usan solo para registrar lo que AutoUploadrr ya preparó, no para buscar. Un tracker UNIT3D real (el de
mentira solo responde lo que AutoUploadrr necesita; no valida torrents ni tablas de ids, así que el botón «Probar» del tracker dirá que no puede confirmar los ids).

## Probar el flujo completo

Con `setup --move` ejecutado y TMDb configurado, `python test-env/run-flow.py` crea dos vídeos de muestra (una película y un episodio), lanza los dos trabajos, aprueba la revisión y comprueba que cada archivo acaba en la biblioteca de Radarr (`/media/movies`) o Sonarr (`/media/tv`) y que la subida termina. Sale con error si algo falla. Para repetirlo, reinicia antes el tracker de mentira (`docker restart aur-test-tracker`): si no, avisa de duplicado, y vacía `test-env/media` y los títulos de Radarr/Sonarr.
