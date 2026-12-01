"""The app must honour the status code its application exceptions carry.

Routers raise these exceptions with a status computed from what actually happened:
``gmail_routes.py`` builds 401 / 403 / 429 / 502 from the Google API response. If
``create_app()`` registers no handler for the exception base class, Starlette's generic
``Exception`` handler turns every one of them into a 500 and the computed status and
detail are lost, so a client cannot tell "credentials rejected" from "server broke".

Two unrelated ``BaseAppException`` classes exist, in ``src/core/exceptions.py`` and
``src/backend/python_backend/exceptions.py``; routers reach them under different module
prefixes, so both are registered and both are covered here.
"""

import pytest

from src.backend.python_backend.exceptions import (
    BaseAppException as BackendBaseAppException,
    GmailServiceError,
)
from src.core.exceptions import BaseAppException as CoreBaseAppException, DatabaseError
from src.main import create_app


@pytest.fixture(scope="module")
def app():
    return create_app()


def test_both_app_exception_families_are_registered(app):
    assert BackendBaseAppException in app.exception_handlers
    assert CoreBaseAppException in app.exception_handlers


@pytest.mark.asyncio
async def test_backend_exception_preserves_status_and_detail(app):
    handler = app.exception_handlers[BackendBaseAppException]
    exc = GmailServiceError(
        detail="Gmail API authentication failed. Check credentials.", status_code=401
    )

    response = await handler(None, exc)

    assert response.status_code == 401
    assert b"Gmail API authentication failed" in response.body


@pytest.mark.asyncio
async def test_core_exception_preserves_status(app):
    handler = app.exception_handlers[CoreBaseAppException]

    response = await handler(None, DatabaseError("database is unavailable"))

    # DatabaseError declares 503; falling through to the generic handler would make this 500.
    assert response.status_code == 503
    assert b"database is unavailable" in response.body
