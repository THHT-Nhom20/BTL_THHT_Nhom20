"""Typed HTTP integration clients for Academic (:8001) and LMS (:8002)."""

from __future__ import annotations

from typing import Any

import httpx


class IntegrationClientError(Exception):
    """Base exception raised for upstream/downstream HTTP integration errors."""

    def __init__(self, error_code: str, message: str, status_code: int = 503) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code


class SourceUnavailableError(IntegrationClientError):
    """Raised when Academic service is unreachable or returns 5xx."""

    def __init__(self, message: str = "Academic service is unavailable") -> None:
        super().__init__("SOURCE_UNAVAILABLE", message, status_code=503)


class SourceTimeoutError(IntegrationClientError):
    """Raised when Academic service exceeds configured HTTP timeout."""

    def __init__(self, message: str = "Academic service request timed out") -> None:
        super().__init__("SOURCE_TIMEOUT", message, status_code=503)


class SourceNotFoundError(IntegrationClientError):
    """Raised when a requested student does not exist in Academic."""

    def __init__(self, student_id: str, message: str | None = None) -> None:
        super().__init__(
            "SOURCE_NOT_FOUND",
            message or f"Student {student_id} not found in Academic database",
            status_code=404,
        )


class SourceRejectedError(IntegrationClientError):
    """Raised when Academic rejects a lookup/request with 400 / 422."""

    def __init__(self, error_code: str, message: str, status_code: int = 422) -> None:
        super().__init__(error_code, message, status_code=status_code)


class TargetUnavailableError(IntegrationClientError):
    """Raised when LMS service is unreachable or returns 5xx."""

    def __init__(self, message: str = "LMS service is unavailable") -> None:
        super().__init__("TARGET_UNAVAILABLE", message, status_code=503)


class TargetTimeoutError(IntegrationClientError):
    """Raised when LMS service exceeds configured HTTP timeout."""

    def __init__(self, message: str = "LMS service request timed out") -> None:
        super().__init__("TARGET_TIMEOUT", message, status_code=503)


class TargetRejectedError(IntegrationClientError):
    """Raised when LMS rejects a sync payload with 400 / 409 / 422."""

    def __init__(self, error_code: str, message: str, status_code: int) -> None:
        super().__init__(error_code, message, status_code=status_code)


def _safe_json(response: httpx.Response) -> dict[str, Any]:
    """Safely parse a JSON object response body, falling back to empty dict."""
    try:
        parsed = response.json()
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _extract_error_detail(body: dict[str, Any], fallback: str) -> tuple[str | None, str]:
    """Extract (error_code, message) from either contract error JSON or FastAPI 422."""
    error_code = body.get("error_code") if isinstance(body.get("error_code"), str) else None
    for key in ("message", "error_message"):
        val = body.get(key)
        if isinstance(val, str) and val.strip():
            return error_code, val.strip()

    detail = body.get("detail")
    if isinstance(detail, str) and detail.strip():
        return error_code, detail.strip()
    if isinstance(detail, list) and detail:
        parts: list[str] = []
        for entry in detail:
            if isinstance(entry, dict):
                loc = ".".join(str(x) for x in entry.get("loc", []) if x != "body")
                msg = str(entry.get("msg", "Invalid value"))
                parts.append(f"{loc}: {msg}" if loc else msg)
            else:
                parts.append(str(entry))
        if parts:
            return error_code, "; ".join(parts)
    return error_code, fallback


class _BaseHttpClient:
    """Shared httpx client lifecycle, timeout configuration, and health check."""

    service_label: str = "service"
    unavailable_error_cls: type[IntegrationClientError] = IntegrationClientError
    timeout_error_cls: type[IntegrationClientError] = IntegrationClientError

    def __init__(
        self,
        base_url: str,
        *,
        connect_timeout: float = 2.0,
        read_timeout: float = 4.0,
        health_timeout: float = 1.5,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = httpx.Timeout(
            timeout=read_timeout,
            connect=connect_timeout,
            read=read_timeout,
            write=read_timeout,
            pool=connect_timeout,
        )
        self.health_timeout = health_timeout
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=self.timeout,
            transport=transport,
        )

    def close(self) -> None:
        """Close underlying HTTP connection pool."""
        self._client.close()

    def __enter__(self) -> _BaseHttpClient:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
    ) -> httpx.Response:
        try:
            return self._client.request(method, path, json=json)
        except httpx.TimeoutException as exc:
            raise self.timeout_error_cls(
                f"{self.service_label} service timed out calling {method} {path}: {exc}"
            ) from exc
        except httpx.RequestError as exc:
            raise self.unavailable_error_cls(
                f"Cannot reach {self.service_label} service at {self.base_url}: {exc}"
            ) from exc

    def list_students(self) -> list[dict[str, Any]]:
        """Fetch all student records from GET /api/v1/students."""
        response = self._request("GET", "/api/v1/students")
        if response.status_code >= 500:
            raise self.unavailable_error_cls(
                f"{self.service_label} service returned HTTP {response.status_code} on GET /api/v1/students"
            )
        if response.status_code != 200:
            _, msg = _extract_error_detail(
                _safe_json(response),
                f"Unexpected {self.service_label} response HTTP {response.status_code}",
            )
            raise self.unavailable_error_cls(msg)

        body = _safe_json(response)
        items = body.get("items")
        if not isinstance(items, list):
            raise self.unavailable_error_cls(
                f"{self.service_label} service returned invalid student list payload"
            )
        return [item for item in items if isinstance(item, dict)]

    def check_health(self) -> bool:
        """Return True if the remote service responds 200 UP within health_timeout."""
        try:
            response = self._client.get("/health", timeout=self.health_timeout)
        except httpx.HTTPError:
            return False
        if response.status_code != 200:
            return False
        body = _safe_json(response)
        status_val = body.get("status")
        return status_val in (None, "UP")


class AcademicClient(_BaseHttpClient):
    """HTTP client communicating with Academic Service (:8001)."""

    service_label = "Academic"
    unavailable_error_cls = SourceUnavailableError
    timeout_error_cls = SourceTimeoutError

    def get_student(self, student_id: str) -> dict[str, Any]:
        """Fetch a single student from Academic or raise typed lookup/rejection errors."""
        response = self._request("GET", f"/api/v1/students/{student_id}")
        body = _safe_json(response)

        if response.status_code == 404:
            _, msg = _extract_error_detail(
                body,
                f"Student {student_id} not found in Academic database",
            )
            raise SourceNotFoundError(student_id, msg)
        if response.status_code in (400, 422):
            code, msg = _extract_error_detail(
                body,
                f"Invalid student lookup request for '{student_id}'",
            )
            raise SourceRejectedError(code or "INVALID_DATA", msg, status_code=response.status_code)
        if response.status_code >= 500:
            raise SourceUnavailableError(
                f"Academic service returned HTTP {response.status_code} for {student_id}"
            )
        if response.status_code != 200:
            _, msg = _extract_error_detail(
                body,
                f"Unexpected Academic response HTTP {response.status_code}",
            )
            raise SourceUnavailableError(msg)

        if not body:
            raise SourceUnavailableError("Academic service returned empty student detail payload")
        return body


class LmsClient(_BaseHttpClient):
    """HTTP client communicating with LMS Service (:8002)."""

    service_label = "LMS"
    unavailable_error_cls = TargetUnavailableError
    timeout_error_cls = TargetTimeoutError

    def upsert_student(self, student_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Push an idempotent upsert payload to LMS PUT /api/v1/sync/students/{id}."""
        response = self._request("PUT", f"/api/v1/sync/students/{student_id}", json=payload)
        body = _safe_json(response)

        if response.status_code in (200, 201):
            return body
        if response.status_code == 400:
            code, msg = _extract_error_detail(body, f"Bad sync request for {student_id}")
            raise TargetRejectedError(code or "STUDENT_ID_MISMATCH", msg, status_code=400)
        if response.status_code == 409:
            code, msg = _extract_error_detail(body, f"Email conflict in LMS for {student_id}")
            raise TargetRejectedError(code or "EMAIL_CONFLICT", msg, status_code=409)
        if response.status_code == 422:
            code, msg = _extract_error_detail(body, f"Invalid payload rejected by LMS for {student_id}")
            raise TargetRejectedError(code or "INVALID_DATA", msg, status_code=422)
        if response.status_code >= 500:
            raise TargetUnavailableError(
                f"LMS service returned HTTP {response.status_code} during upsert for {student_id}"
            )

        _, msg = _extract_error_detail(
            body,
            f"Unexpected LMS response HTTP {response.status_code} during upsert",
        )
        raise TargetUnavailableError(msg)
