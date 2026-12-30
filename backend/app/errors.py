"""Error answers in Spanish: what the panel shows when a request is refused.

Messages written by this app are already in Spanish. This module covers the two sources it does not write itself:
Pydantic's validation errors (a missing field, a number out of range...) and Starlette's stock answers (404, 405).
Both keep the `{"detail": "..."}` shape the panel reads.

Sentences are built as «field»: what is wrong, so they read correctly whatever the gender or number of the field's name.
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

# Field names as a person would say them; anything not listed is shown as the API calls it.
FIELDS = {
    "email": "correo", "password": "contraseña", "new_password": "contraseña nueva", "current_password": "contraseña actual",
    "code": "código", "name": "nombre", "source": "origen", "trackers": "trackers", "base_url": "URL base",
    "api_key": "API key", "announce_url": "URL de announce", "description": "descripción", "descriptions": "descripciones",
    "tmdb_id": "id de TMDb", "kind": "tipo", "count": "cantidad", "urls": "URLs", "items": "lista", "content": "contenido",
    "days": "días", "priority": "prioridad", "role": "rol", "times": "instantes", "query": "búsqueda",
    "screenshots": "capturas", "screenshot_width": "ancho de las capturas", "min_free_gb": "espacio libre mínimo",
    "backup_keep": "copias que se conservan", "tracker_retries": "reintentos", "tracker_retry_delay": "espera entre reintentos",
    "max_uploads": "subidas a la vez",
    "qbit_import_category": "categoría de importación", "job_retention_days": "días de historial",
    "dupe_similarity": "similitud de duplicados", "size_tolerance": "tolerancia de tamaño", "limit": "límite", "offset": "desplazamiento",
}

STATUS_TEXT = {
    400: "Petición incorrecta", 401: "No has iniciado sesión", 403: "No tienes permiso para hacer esto", 404: "No encontrado",
    405: "Método no permitido", 409: "Conflicto con el estado actual", 413: "El cuerpo es demasiado grande", 422: "Datos no válidos",
    429: "Demasiadas peticiones", 500: "Error interno del servidor", 502: "Respuesta incorrecta de un servicio externo",
}

# Starlette's own English phrases (what `detail` holds when nobody wrote one).
STOCK = {"Not Found": 404, "Method Not Allowed": 405, "Unauthorized": 401, "Forbidden": 403, "Bad Request": 400,
         "Internal Server Error": 500, "Request Entity Too Large": 413}

BOUNDS = {
    "greater_than_equal": ("ge", "como mínimo"), "less_than_equal": ("le", "como máximo"),
    "greater_than": ("gt", "mayor que"), "less_than": ("lt", "menor que"),
}

TYPES = {"string_type": "texto", "dict_type": "un objeto", "model_attributes_type": "un objeto", "model_type": "un objeto",
         "list_type": "una lista"}


def _field(loc: tuple | list) -> str:
    parts = [str(p) for p in loc if p not in ("body", "query", "path", "header")]
    if not parts:
        return "dato"
    last = next((p for p in reversed(parts) if not p.isdigit()), parts[-1])
    return FIELDS.get(last, ".".join(parts))


def describe(error: dict) -> str:
    """One validation error as a Spanish sentence."""
    f = f"«{_field(error.get('loc', ()))}»"
    kind = error.get("type", "")
    ctx = error.get("ctx") or {}
    msg = str(error.get("msg", ""))
    if kind == "missing":
        return f"{f}: es obligatorio"
    if kind == "string_too_short":
        return f"{f}: debe tener al menos {ctx.get('min_length')} caracteres"
    if kind == "string_too_long":
        return f"{f}: no puede tener más de {ctx.get('max_length')} caracteres"
    if kind == "too_short":
        return f"{f}: necesita al menos {ctx.get('min_length')} elemento(s)"
    if kind == "too_long":
        return f"{f}: admite como mucho {ctx.get('max_length')} elemento(s)"
    if kind in BOUNDS:
        key, text = BOUNDS[kind]
        return f"{f}: debe ser {text} {ctx.get(key)}"
    if kind == "string_pattern_mismatch":
        return f"{f}: no tiene un formato válido"
    if kind in {"literal_error", "enum"}:
        expected = ctx.get("expected")
        return f"{f}: valor no permitido" + (f" (admitidos: {expected})" if expected else "")
    if kind.startswith("int_"):
        return f"{f}: debe ser un número entero"
    if kind.startswith("float_"):
        return f"{f}: debe ser un número"
    if kind.startswith("bool_"):
        return f"{f}: debe ser verdadero o falso"
    if kind in TYPES:
        return f"{f}: debe ser {TYPES[kind]}"
    if kind == "json_invalid":
        return "El cuerpo no es un JSON válido"
    if kind == "extra_forbidden":
        return f"{f}: campo desconocido"
    if kind == "value_error":
        if "email address" in msg:
            return f"{f}: no es una dirección de correo válida"
        text = msg.removeprefix("Value error, ")            # written by this app, already in Spanish
        return text[:1].upper() + text[1:]
    return f"{f}: {msg}"


def validation_detail(errors: list[dict]) -> str:
    seen: list[str] = []
    for error in errors[:6]:                                   # a long list of the same mistake helps nobody
        text = describe(error)
        if text not in seen:
            seen.append(text)
    return ". ".join(seen)


def install(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse({"detail": validation_detail(list(exc.errors()))}, status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, str) and STOCK.get(detail) == exc.status_code:
            detail = STATUS_TEXT.get(exc.status_code, detail)
        return JSONResponse({"detail": detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))
