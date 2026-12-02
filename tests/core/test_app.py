import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def real_app_client():
    """The application this test is about.

    ``tests/conftest.py:107`` aliases ``create_app = create_test_app``, so the shared
    ``client`` fixture serves a synthetic app with the routers mounted. That is right for
    route tests, but it has no ``/`` and mounts no UI, so asserting the UI against it can
    only ever fail.
    """
    from src.main import create_app

    with TestClient(create_app()) as client:
        yield client


def test_app_startup(real_app_client: TestClient):
    """
    Tests that the main application starts up correctly and the Gradio UI is mounted.
    """
    response = real_app_client.get("/")
    assert response.status_code == 200
    assert "gradio" in response.text.lower()  # Gradio renders its UI at /ui


def test_api_docs_are_available(client: TestClient):
    """
    Tests that the auto-generated FastAPI documentation is available.
    This confirms that the FastAPI app is running correctly.
    """
    response = client.get("/docs")
    assert response.status_code == 200
    assert "Swagger UI" in response.text
