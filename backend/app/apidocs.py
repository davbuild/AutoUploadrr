"""The API documentation: a Swagger UI page and the OpenAPI description it reads, both only for people who are signed in.

FastAPI's own /docs and /openapi.json are switched off: they are public (they list every route) and load their files from a CDN, which the panel's
security policy refuses. Here the page is served from the panel's own files (copied by the frontend build into docs-assets), its start-up code
is a separate script (the policy forbids inline scripts) and the schema needs a session.
"""

from __future__ import annotations

from fastapi import APIRouter, FastAPI, Request
from fastapi.openapi.utils import get_openapi
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app import version
from app.api.deps import signed_in

TITLE = "AutoUploadrr API"

DESCRIPTION = """\
La misma API que usa el panel. Todo lo que ves aquí se puede probar con **Try it out** estando con la sesión iniciada: va con tu cookie.

**Desde fuera del panel (scripts, autobrr, Prometheus):** crea un token en *Cuenta → Tokens de API* y mándalo como `Authorization: Bearer aur_…`.
Un token **solo** puede crear y consultar trabajos (`POST/GET /api/jobs`, `GET /api/jobs/{id}`) y, si es de un administrador, leer
`GET /api/metrics`. El resto de rutas exigen iniciar sesión (`POST /api/auth/login`).

Las peticiones que cambian algo con la cookie de sesión llevan la cabecera `X-AUR-CSRF: 1` (esta página la añade sola).
"""

TAGS = [
    {"name": "auth", "description": "Iniciar y cerrar sesión, contraseña y doble factor."},
    {"name": "jobs", "description": "Crear, listar, cancelar, reintentar y aprobar trabajos; su registro de actividad."},
    {"name": "review", "description": "El paso de revisión: ficha de TMDb, detalles, descripción, capturas y duplicados."},
    {"name": "settings", "description": "Ajustes, trackers, copias de seguridad, clave secreta y diagnóstico. Solo administradores."},
    {"name": "tmdb", "description": "Buscar en TMDb, tendencias, recomendaciones, plataformas y dónde ver un título."},
    {"name": "justwatch", "description": "Novedades en plataformas de streaming por día (datos de JustWatch) y la lista de plataformas de un país."},
    {"name": "igdb","description": "Buscar juegos en IGDB (para elegir el juego en la revisión)."},
    {"name": "arr", "description": "Avisar a Radarr y Sonarr de lo nuevo y probar su conexión."},
    {"name": "romm", "description": "Probar la conexión con RomM y ver si su biblioteca de juegos está lista."},
    {"name": "tokens", "description": "Tokens de API."},
    {"name": "sessions", "description": "Las sesiones abiertas de tu cuenta."},
    {"name": "queue", "description": "Pausar la cola y ver su estado."},
    {"name": "uploads", "description": "Subir vídeos desde el navegador a la carpeta de subidas del servidor."},
    {"name": "duplicates", "description": "Comprobar en los trackers si un título ya está, antes de preparar nada."},
    {"name": "tracker-library", "description": "Lo subido a cada tracker y lo que de la biblioteca de Radarr/Sonarr aún podría subirse."},
    {"name": "push", "description": "Avisos push de este dispositivo."},
    {"name": "audit", "description": "Registro de auditoría. Solo administradores."},
    {"name": "system", "description": "Versión, métricas de Prometheus y registro del servidor."},
]

PAGE = """<!doctype html>
<html lang="es">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>AutoUploadrr · API</title>
<link rel="icon" href="/docs-assets/favicon-32x32.png">
<link rel="stylesheet" href="/docs-assets/swagger-ui.css">
</head>
<body>
<div id="swagger-ui"></div>
<script src="/docs-assets/swagger-ui-bundle.js"></script>
<script src="/api/docs/init.js"></script>
</body>
</html>
"""

INIT_JS = """\
window.ui = SwaggerUIBundle({
  url: "/api/openapi.json",
  dom_id: "#swagger-ui",
  deepLinking: true,
  persistAuthorization: true,
  tryItOutEnabled: false,
  docExpansion: "none",       // folded: with every section open Swagger renders nothing once the API passes ~130 operations
  // the panel refuses changing requests that do not carry this header (a cross-site page cannot add it)
  requestInterceptor: function (request) {
    request.headers["X-AUR-CSRF"] = "1";
    request.credentials = "same-origin";
    return request;
  },
});
"""

router = APIRouter()


@router.get("/api/docs", include_in_schema=False)
def docs_page(request: Request) -> Response:
    """The documentation page. Someone who is not signed in is sent to the panel to sign in first."""
    if not signed_in(request):
        return RedirectResponse("/", status_code=303)
    return HTMLResponse(PAGE, headers={"Cache-Control": "no-store"})


@router.get("/api/docs/init.js", include_in_schema=False)
def docs_script() -> Response:
    return Response(INIT_JS, media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@router.get("/api/openapi.json", include_in_schema=False)
def openapi_json(request: Request) -> Response:
    if not signed_in(request):
        return JSONResponse({"detail": "No has iniciado sesión"}, status_code=401)
    return JSONResponse(request.app.openapi())


def build_schema(app: FastAPI) -> dict:
    """The OpenAPI description with the build's version, the tag texts and how to sign in."""
    if app.openapi_schema:
        return app.openapi_schema
    number = version.info()["version"]
    schema = get_openapi(title=TITLE, version="0.0.0-dev" if number == "dev" else number, description=DESCRIPTION, routes=app.routes, tags=TAGS)
    schema.setdefault("components", {})["securitySchemes"] = {
        "bearer": {"type": "http", "scheme": "bearer", "description": "El token de la sesión que devuelve el acceso, o un token de API (`aur_…`) en las rutas que admiten."},
        "session": {"type": "apiKey", "in": "cookie", "name": "aur_session", "description": "La cookie del panel; el navegador la manda sola."},
    }
    schema["security"] = [{"session": []}, {"bearer": []}]
    app.openapi_schema = schema
    return schema


def install(app: FastAPI) -> None:
    app.openapi = lambda: build_schema(app)          # type: ignore[method-assign]
    app.include_router(router)

