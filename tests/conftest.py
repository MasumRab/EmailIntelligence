import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

# Set up test environment immediately on import to handle early imports
def _setup_test_env_early():
    """Set up minimal environment for early imports."""
    import secrets
    if "SECRET_KEY" not in os.environ:
        os.environ["SECRET_KEY"] = secrets.token_urlsafe(32)
    os.environ.setdefault("DATA_DIR", "./test_data")

_setup_test_env_early()

import subprocess  # noqa: E402
from unittest.mock import AsyncMock  # noqa: E402

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


# Create a minimal test app without gradio dependencies
def create_test_app():
    """Create a FastAPI app for testing without gradio, with the routers under test mounted.

    The routers are mounted here rather than by importing ``src.main`` because that entry
    point pulls in gradio. Without them the only route on the app was ``/health``, so every
    test that calls a real endpoint asserted against a 404 and could never pass.
    """
    app = FastAPI(title="Test App", version="1.0.0")

    # Add basic CORS
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # The routers below declare ``Depends(get_current_active_user)``. Override it so the
    # route tests exercise their handlers; the auth wall has its own tests.
    from src.core.auth import get_current_active_user

    app.dependency_overrides[get_current_active_user] = lambda: "test-user"

    from src.backend.python_backend import (
        ai_routes,
        category_routes,
        dashboard_routes,
        filter_routes,
        gmail_routes,
    )
    from src.core import plugin_routes

    for module in (
        ai_routes,
        category_routes,
        dashboard_routes,
        filter_routes,
        gmail_routes,
        plugin_routes,
    ):
        app.include_router(module.router)

    # Add a simple health endpoint
    @app.get("/health")
    async def health():
        return {"status": "healthy"}

    # Same error handlers the real app installs. Without them an application exception
    # raised by a route is a bare 500 and the status code the route computed is lost.
    from src.core.exception_handlers import register_exception_handlers

    register_exception_handlers(app)

    return app


def setup_test_environment():
    """Set up environment variables required for testing."""
    import secrets

    # Generate a random secret key for testing
    if "SECRET_KEY" not in os.environ:
        test_secret_key = secrets.token_urlsafe(32)
        os.environ["SECRET_KEY"] = test_secret_key

    # Set other required environment variables for testing
    os.environ.setdefault("DATA_DIR", "./test_data")
    os.environ.setdefault("DEBUG", "true")

    # Create test data directory if it doesn't exist
    test_data_dir = os.path.join(os.path.dirname(__file__), "..", "test_data")
    os.makedirs(test_data_dir, exist_ok=True)

    # smart_filters.py resolves its SQLite file against ``<repo>/src/data`` at import time
    # (filter_routes instantiates SmartFilterManager on import). Create the directory or the
    # import fails with "unable to open database file" on a fresh checkout.
    src_data_dir = os.path.join(os.path.dirname(__file__), "..", "src", "data")
    os.makedirs(src_data_dir, exist_ok=True)


# from src.core.database import get_db  # FIXME: get_db function doesn't exist
from src.core.factory import get_data_source  # noqa: E402

# Use the test app instead of the main app
# Use the create_test_app function defined above
create_app = create_test_app


@pytest.fixture(scope="session", autouse=True)
def setup_test_session():
    """Set up the test environment before any tests run."""
    setup_test_environment()


@pytest.fixture(scope="session", autouse=True)
def download_nltk_data():
    """Download NLTK data before running tests."""
    try:
        import nltk

        # Use NLTK's programmatic download for better reliability
        packages = ["punkt", "punkt_tab", "stopwords", "wordnet", "averaged_perceptron_tagger"]
        for package in packages:
            try:
                nltk.download(package, quiet=True)
            except Exception as e:  # noqa: F841
                # Some packages might fail, continue with others
                pass
    except ImportError:
        # NLTK not available, skip
        pass

    # Download TextBlob corpora if textblob is available
    try:
        import textblob  # noqa: F401

        try:
            # Use textblob's programmatic download
            from textblob import download_corpora

            download_corpora()
        except Exception as e:  # noqa: F841
            # Try command line approach as fallback
            try:
                subprocess.run(
                    [
                        sys.executable,
                        "-c",
                        "from textblob import download_corpora; download_corpora()",
                    ],
                    check=True,
                    timeout=60,
                )
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
                # TextBlob corpora download failed - skip silently
                pass
    except ImportError:
        # TextBlob not available, skip
        pass


@pytest.fixture
def mock_db_manager():
    """
    Provides a mock DatabaseManager instance.
    This mock is reset for each test function, ensuring test isolation.
    """
    mock = AsyncMock()
    # Pre-configure all database methods as AsyncMocks
    mock.get_all_categories = AsyncMock()
    mock.create_category = AsyncMock()
    mock.get_email_by_id = AsyncMock()
    mock.get_all_emails = AsyncMock()
    mock.search_emails = AsyncMock()
    mock.get_emails_by_category = AsyncMock()
    mock.create_email = AsyncMock()
    mock.update_email = AsyncMock()
    mock.get_dashboard_stats = AsyncMock()
    mock.get_recent_emails = AsyncMock()
    return mock


@pytest.fixture
def client(mock_db_manager: AsyncMock):
    """
    Provides a TestClient with the database dependency overridden.
    This fixture ensures that API endpoints use the mock_db_manager instead of a real database.
    """
    # ``get_db`` does exist; the old FIXME looked for it in ``src.core.database``, but the
    # routers import it from ``backend.python_backend.database``. Both are overridden here
    # because the route modules use one provider or the other depending on age.
    from src.backend.python_backend.database import get_db

    app = create_app()
    app.dependency_overrides[get_db] = lambda: mock_db_manager
    app.dependency_overrides[get_data_source] = lambda: mock_db_manager

    with TestClient(app) as test_client:
        yield test_client

    del app.dependency_overrides[get_db]
    del app.dependency_overrides[get_data_source]
