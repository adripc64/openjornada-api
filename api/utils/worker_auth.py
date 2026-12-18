"""
Shared worker authentication helpers.

These functions are used by multiple routers (reports, change_requests, workers)
to authenticate a worker by email/password and verify company access.
"""

from fastapi import Request, status

from ..auth.worker_auth import resolve_worker
from .errors import raise_api_error


async def _authenticate_worker(
    email: str | None,
    password: str | None,
    request: Request | None = None,
    company_id: str | None = None,
) -> dict:
    """
    Authenticate a worker by email and hashed password.

    Args:
        email: Worker's registered email address.
        password: Plain-text password to verify against the stored hash.

    Returns:
        The raw MongoDB worker document.

    Raises:
        HTTPException 401 (worker.invalid_credentials): If the worker is not
            found or the password is wrong.
    """
    context = await resolve_worker(request, email, password, company_id)
    if context.company_id and context.kiosk_device:
        context.worker["_kiosk_company_id"] = context.company_id
    return context.worker


def _verify_worker_company_access(worker: dict, company_id: str) -> None:
    """
    Verify that *worker* belongs to *company_id*.

    Args:
        worker: Raw MongoDB worker document (must contain ``company_ids``).
        company_id: String company identifier to check access against.

    Raises:
        HTTPException 403 (worker.company_access_denied): If the worker does
            not belong to the company.
    """
    worker_company_ids = [str(cid) for cid in worker.get("company_ids", [])]
    if company_id not in worker_company_ids:
        raise_api_error(
            status_code=status.HTTP_403_FORBIDDEN,
            error_code="worker.company_access_denied",
            message="No tienes permisos para acceder a los datos de esta empresa",
        )
