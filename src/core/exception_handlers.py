"""Error handlers that make application exceptions keep their status code.

Routers raise ``BaseAppException`` subclasses carrying the status the caller should see —
``gmail_routes`` builds 401 / 403 / 429 / 502 from the Google API response. FastAPI only
uses that status if a handler for the class is registered; otherwise the exception falls
through to the generic ``Exception`` handler and every one becomes a 500, so a client
cannot tell "credentials rejected" from "server broke".

This lives outside ``src/main.py`` so the test app can install the same handlers without
importing gradio.

Two unrelated ``BaseAppException`` classes exist, in ``src/core/exceptions.py`` and
``src/backend/python_backend/exceptions.py``; routers reach them under different module
prefixes, so both are handled.
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from fastapi.utils import is_body_allowed_for_status_code
from pydantic import ValidationError

from src.backend.python_backend.exceptions import BaseAppException as BackendBaseAppException
from src.core.exceptions import BaseAppException as CoreBaseAppException


def register_exception_handlers(app: FastAPI) -> None:
    """Install the error handlers every app instance must have."""

    @app.exception_handler(ValidationError)
    async def validation_exception_handler(request: Request, exc: ValidationError):
        return JSONResponse(
            status_code=422,
            content={"detail": "Validation error", "message": "Invalid input data"},
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(request: Request, exc: HTTPException):
        # Same shape as FastAPI's default, deliberately: AppException
        # (src/backend/python_backend/exceptions.py) is an HTTPException whose detail is a
        # structured APIError dict, and replacing it with a constant discarded message,
        # error_code and details for every route that raises one.
        #
        # Keep the rest of the default too. ``HTTPException`` carries response headers —
        # the auth guards answer 401 with ``WWW-Authenticate: Bearer`` — and some statuses
        # (204, 304) forbid a body. Dropping either makes the response differ from what a
        # bare FastAPI app sends for the same exception.
        headers = getattr(exc, "headers", None)
        if not is_body_allowed_for_status_code(exc.status_code):
            return Response(status_code=exc.status_code, headers=headers)
        return JSONResponse(
            status_code=exc.status_code, content={"detail": exc.detail}, headers=headers
        )

    @app.exception_handler(BackendBaseAppException)
    async def backend_app_exception_handler(request: Request, exc: BackendBaseAppException):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @app.exception_handler(CoreBaseAppException)
    async def core_app_exception_handler(request: Request, exc: CoreBaseAppException):
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    @app.exception_handler(Exception)
    async def general_exception_handler(request: Request, exc: Exception):
        # Imported here so this module has no logging configuration of its own.
        import logging

        logging.getLogger(__name__).error(f"Unhandled exception: {exc}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"detail": "Internal server error", "message": "An unexpected error occurred"},
        )
