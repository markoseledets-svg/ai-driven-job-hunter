class AppError(Exception):
    """Base domain exception mapped to a sanitized HTTP error response."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers


class BadRequestError(AppError):
    def __init__(self, message: str = "Bad request") -> None:
        super().__init__(status_code=400, code="bad_request", message=message)


class UnauthorizedError(AppError):
    def __init__(self, message: str = "Unauthorized") -> None:
        super().__init__(status_code=401, code="unauthorized", message=message)


class ServiceUnavailableError(AppError):
    def __init__(self, message: str = "Service temporarily unavailable") -> None:
        super().__init__(status_code=503, code="service_unavailable", message=message)


class NotFoundError(AppError):
    def __init__(self, message: str = "Resource not found") -> None:
        super().__init__(status_code=404, code="not_found", message=message)


class ConflictError(AppError):
    def __init__(self, message: str = "Resource conflict") -> None:
        super().__init__(status_code=409, code="conflict", message=message)


class PayloadTooLargeError(AppError):
    def __init__(self, message: str = "Request payload too large") -> None:
        super().__init__(status_code=413, code="payload_too_large", message=message)


class ValidationError(AppError):
    def __init__(self, message: str = "Unprocessable Entity") -> None:
        super().__init__(status_code=422, code="unprocessable_entity", message=message)


class TooManyRequestsError(AppError):
    def __init__(
        self,
        message: str = "Too many requests",
        *,
        retry_after: int = 1,
        headers: dict[str, str] | None = None,
    ) -> None:
        merged_headers = dict(headers) if headers else {}
        merged_headers["Retry-After"] = str(max(1, retry_after))
        super().__init__(
            status_code=429,
            code="rate_limit_exceeded",
            message=message,
            headers=merged_headers,
        )
