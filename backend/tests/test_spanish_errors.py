import re

import pytest

from app.api import auth as auth_api
from app.errors import describe, validation_detail

# A cheap "is this English?" check: common English function words that a Spanish sentence never contains.
ENGLISH = re.compile(r"\b(the|is|are|must|cannot|not found|no such|please|invalid|required|failed|already|unknown|field|value)\b", re.I)


@pytest.fixture(autouse=True)
def fresh_limiter():
    auth_api.limiter._failures.clear()
    yield
    auth_api.limiter._failures.clear()         # the lockout test below must not lock everybody else out


def _detail(response) -> str:
    detail = response.json()["detail"]
    assert isinstance(detail, str), detail
    return detail


# ---- validation errors -----------------------------------------------------------------------------------------

def test_a_missing_field_says_which(client, admin_headers):
    out = client.post("/api/jobs", headers=admin_headers, json={"trackers": ["T"]})
    assert out.status_code == 422 and _detail(out) == "«origen»: es obligatorio"


def test_several_problems_are_listed_once_each(client, admin_headers):
    out = client.post("/api/users", headers=admin_headers, json={})
    assert _detail(out).count("es obligatorio") == 2 and "«correo»" in _detail(out)


def test_too_short_and_too_long(client, admin_headers):
    short = client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "short"})
    assert _detail(short) == "«contraseña»: debe tener al menos 10 caracteres"
    long = client.post("/api/tokens", headers=admin_headers, json={"name": "x" * 61})
    assert _detail(long) == "«nombre»: no puede tener más de 60 caracteres"


def test_numbers_out_of_range_and_of_the_wrong_kind(client, admin_headers):
    assert _detail(client.put("/api/settings/general", headers=admin_headers, json={"screenshots": 99})) == "«capturas»: debe ser como máximo 12"
    assert _detail(client.put("/api/settings/general", headers=admin_headers, json={"min_free_gb": "lots"})) == "«espacio libre mínimo»: debe ser un número"
    assert _detail(client.put("/api/settings/general", headers=admin_headers, json={"max_uploads": 1.5})) == "«subidas a la vez»: debe ser un número entero"


def test_a_value_that_is_not_allowed_lists_what_is(client, admin_headers):
    out = client.put("/api/jobs/1/priority", headers=admin_headers, json={"priority": 5})
    assert out.status_code == 422 and _detail(out) == "«prioridad»: valor no permitido (admitidos: -1, 0 or 1)"


def test_a_bad_email(client, admin_headers):
    out = client.post("/api/users", headers=admin_headers, json={"email": "not-an-email", "password": "a-long-password-1"})
    assert _detail(out) == "«correo»: no es una dirección de correo válida"


def test_a_body_that_is_not_json(client, admin_headers):
    out = client.post("/api/jobs", headers={**admin_headers, "Content-Type": "application/json"}, content=b"{not json")
    assert out.status_code == 422 and _detail(out) == "El cuerpo no es un JSON válido"


def test_messages_written_by_the_app_inside_validators_come_through_in_spanish(client, admin_headers):
    body = {"telegram": {"enabled": False, "bot_token": "nope", "chat_id": "", "notify_review": True, "notify_done": True,
                         "notify_failed": True, "link_base_url": ""}}
    out = client.put("/api/settings/general", headers=admin_headers, json=body)
    assert out.status_code == 422
    assert _detail(out) == "Telegram: eso no parece un token de bot de Telegram (123456:ABC…)"


# ---- the framework's stock answers -----------------------------------------------------------------------------

def test_unknown_routes_and_wrong_methods(client, admin_headers):
    assert _detail(client.get("/api/nothing-here", headers=admin_headers)) == "No encontrado"
    assert _detail(client.delete("/api/queue", headers=admin_headers)) == "Método no permitido"


def test_login_problems_are_in_spanish_and_keep_their_headers(client):
    wrong = {"email": "admin@example.com", "password": "wrong-password-123"}
    out = client.post("/api/auth/login", json=wrong)
    assert out.status_code == 401 and _detail(out) == "Correo o contraseña incorrectos"
    for _ in range(4):
        client.post("/api/auth/login", json=wrong)
    locked = client.post("/api/auth/login", json=wrong)
    assert locked.status_code == 429 and _detail(locked).startswith("Demasiados intentos") and int(locked.headers["Retry-After"]) > 0


def test_access_errors(client, admin_headers):
    assert _detail(client.get("/api/jobs")) == "No has iniciado sesión"
    client.post("/api/users", headers=admin_headers, json={"email": "u@example.com", "password": "a-long-password-1"})
    token = client.post("/api/auth/login", json={"email": "u@example.com", "password": "a-long-password-1"}).json()["token"]
    assert _detail(client.get("/api/users", headers={"Authorization": f"Bearer {token}"})) == "Solo para administradores"


# ---- every message the API can produce for a person ------------------------------------------------------------

REFUSALS = [
    ("get", "/api/jobs/999"), ("post", "/api/jobs/999/cancel"), ("post", "/api/jobs/999/retry"), ("delete", "/api/jobs/999"),
    ("put", "/api/jobs/999/priority"), ("get", "/api/settings/trackers/NOPE"), ("delete", "/api/tokens/999"),
    ("get", "/api/settings/backups/nope.db"), ("delete", "/api/users/999"), ("delete", "/api/users/999/2fa"),
    ("post", "/api/settings/cleanup"), ("post", "/api/auth/2fa/enable"), ("post", "/api/auth/2fa/disable"),
]


@pytest.mark.parametrize("method, path", REFUSALS)
def test_refusals_carry_no_english(client, admin_headers, method, path):
    body = {"priority": 1} if path.endswith("priority") else {"code": "123456", "password": "x"} if "2fa" in path else {}
    out = getattr(client, method)(path, headers=admin_headers, **({"json": body} if method in {"post", "put"} else {}))
    assert out.status_code >= 400
    text = out.json()["detail"]
    assert isinstance(text, str) and not ENGLISH.search(text), text


def test_the_path_guards_speak_spanish(client, admin_headers):
    client.post("/api/settings/import", headers=admin_headers, json={"content": "config = {'TRACKERS': {'T': {'announce_url': 'https://t.example/a/pk', 'api_key': 'k'}}}"})
    expected = {
        "/nope/missing.mkv": "La ruta no existe",
    }
    for source, message in expected.items():
        out = client.post("/api/jobs", headers=admin_headers, json={"source": source, "trackers": ["T"]})
        assert out.status_code == 422 and _detail(out) == message, (source, _detail(out))
    outside = client.post("/api/jobs", headers=admin_headers, json={"source": "/", "trackers": ["T"]})
    assert _detail(outside) == "La ruta está fuera de las carpetas de medios permitidas"


# ---- the describer on its own -----------------------------------------------------------------------------------

@pytest.mark.parametrize("error, expected", [
    ({"loc": ("body", "email"), "type": "missing", "msg": "Field required"}, "«correo»: es obligatorio"),
    ({"loc": ("body", "trackers", 0), "type": "string_type", "msg": "x"}, "«trackers»: debe ser texto"),
    ({"loc": ("query", "limit"), "type": "greater_than_equal", "msg": "x", "ctx": {"ge": 1}}, "«límite»: debe ser como mínimo 1"),
    ({"loc": ("query", "limit"), "type": "less_than_equal", "msg": "x", "ctx": {"le": 200}}, "«límite»: debe ser como máximo 200"),
    ({"loc": ("query", "limit"), "type": "greater_than", "msg": "x", "ctx": {"gt": 0}}, "«límite»: debe ser mayor que 0"),
    ({"loc": ("body", "items"), "type": "too_short", "msg": "x", "ctx": {"min_length": 1}}, "«lista»: necesita al menos 1 elemento(s)"),
    ({"loc": ("body", "items"), "type": "too_long", "msg": "x", "ctx": {"max_length": 500}}, "«lista»: admite como mucho 500 elemento(s)"),
    ({"loc": ("body", "items"), "type": "list_type", "msg": "x"}, "«lista»: debe ser una lista"),
    ({"loc": ("body", "anon"), "type": "bool_parsing", "msg": "x"}, "«anon»: debe ser verdadero o falso"),
    ({"loc": ("body",), "type": "json_invalid", "msg": "x"}, "El cuerpo no es un JSON válido"),
    ({"loc": ("body", "whatever"), "type": "something_new", "msg": "odd"}, "«whatever»: odd"),
    ({"loc": ("body", "a", "b", 3), "type": "missing", "msg": "x"}, "«a.b.3»: es obligatorio"),   # unknown fields show their whole path
    ({"loc": (), "type": "missing", "msg": "x"}, "«dato»: es obligatorio"),
    ({"loc": ("body", "x"), "type": "extra_forbidden", "msg": "x"}, "«x»: campo desconocido"),
])
def test_describe(error, expected):
    assert describe(error) == expected


def test_long_lists_of_mistakes_are_cut_short_and_repeats_are_dropped():
    errors = [{"loc": ("body", "x", i), "type": "missing", "msg": "m"} for i in range(40)]
    assert validation_detail(errors).count("es obligatorio") == 6
    same = [{"loc": ("body", "x"), "type": "missing", "msg": "m"}] * 5
    assert validation_detail(same) == "«x»: es obligatorio"


def test_every_field_name_has_an_english_name_in_the_panel():
    """The panel translates validation sentences (frontend/src/locales/validation.ts); a field named here must be named there too."""
    from pathlib import Path

    from app.errors import FIELDS

    source = (Path(__file__).resolve().parents[2] / "frontend" / "src" / "locales" / "validation.ts").read_text(encoding="utf-8")
    missing = [spanish for spanish in set(FIELDS.values()) if f'"{spanish}"' not in source and f"{spanish}:" not in source]
    assert missing == []
