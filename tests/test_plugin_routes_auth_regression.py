import pytest
from fastapi.testclient import TestClient
from fastapi import FastAPI
from src.core.plugin_routes import router as plugin_router
from src.core.model_routes import router as model_router
from src.core.auth import create_access_token

real_app = FastAPI()
real_app.include_router(plugin_router)
real_app.include_router(model_router)

real_client = TestClient(real_app, raise_server_exceptions=False)

def test_auth_runs_before_manager():
    # No credentials at all: get_current_active_user rejects the request before the
    # route body reaches the manager, and answers 401 with a Bearer challenge
    # (src/core/auth.py:217). 403 is the answer for a *valid* token that lacks the
    # role — test_routes_require_admin covers that half.
    r = real_client.get("/api/models/")
    assert r.status_code == 401, f"guard did not run first: {r.status_code}"
    assert r.headers.get("www-authenticate") == "Bearer"

def test_routes_require_auth():
    # No token should yield 401 (not 403) on ALL routes: RFC 7235 defines 401 as
    # "no/invalid credentials" and 403 as "authenticated but not permitted".
    for method, path in [
        ("GET", "/api/plugins/"),
        ("GET", "/api/models/"),
        ("POST", "/api/models/register"),
        ("DELETE", "/api/models/m1"),
    ]:
        response = real_client.request(method, path)
        assert response.status_code == 401, f"{method} {path}: {response.status_code}"

def test_routes_require_admin():
    # Guest token
    guest_token = create_access_token({"sub": "guest_user", "role": "guest"})
    headers = {"Authorization": f"Bearer {guest_token}"}

    # Reading should be 500 (because manager fails), NOT 403
    response = real_client.get("/api/models/", headers=headers)
    assert response.status_code != 403

    # Mutating should be 403
    response = real_client.post("/api/plugins/nonexistent/load", headers=headers)
    assert response.status_code == 403
    
    response = real_client.post("/api/models/register", json={"model_id": "m1", "model_type": "text", "name": "m1", "version": "1", "framework": "pt"}, headers=headers)
    assert response.status_code == 403
