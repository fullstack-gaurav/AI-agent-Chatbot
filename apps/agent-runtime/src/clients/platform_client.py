from __future__ import annotations
from typing import Any, Mapping
import httpx
from config.config import PLATFORM_API_KEY, PLATFORM_BASE_URL


class PlatformClientError(RuntimeError):
    """Base error raised by PlatformClient."""


class PlatformUnavailableError(PlatformClientError):
    """The platform service could not be reached."""


class PlatformResponseError(PlatformClientError):
    """The platform service returned an unsuccessful response."""

    def __init__(self, status_code: int, message: str):
        super().__init__(f"Platform request failed ({status_code}): {message}")
        self.status_code = status_code


class PlatformClient:
    """Synchronous HTTP client for the platform service.

    Domain-specific methods should be added only when the platform-service API
    contract exists. Until then, callers use get/post without depending on
    httpx response objects.
    """

    def __init__(
        self,
        base_url: str = PLATFORM_BASE_URL,
        api_key: str | None = PLATFORM_API_KEY,
        timeout: float = 10.0,
        client: httpx.Client | None = None,
    ):
        headers = {"Accept": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        self._owns_client = client is None
        self._client = client or httpx.Client(
            base_url=base_url.rstrip("/") + "/",
            headers=headers,
            timeout=httpx.Timeout(timeout),
        )

    def get(
        self,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        return self.request("GET", path, params=params)

    def post(
        self,
        path: str,
        *,
        json: Any = None,
    ) -> Any:
        return self.request("POST", path, json=json)

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json: Any = None,
    ) -> Any:
        try:
            response = self._client.request(
                method,
                path.lstrip("/"),
                params=params,
                json=json,
            )
        except httpx.HTTPError as exc:
            raise PlatformUnavailableError("Platform service is unavailable") from exc

        if response.is_error:
            # Keep enough detail for diagnosis without returning an unbounded body.
            message = response.text[:500] or response.reason_phrase
            raise PlatformResponseError(response.status_code, message)

        if response.status_code == 204 or not response.content:
            return None

        try:
            return response.json()
        except ValueError as exc:
            raise PlatformResponseError(
                response.status_code,
                "Expected a JSON response",
            ) from exc

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> "PlatformClient":
        return self

    def __exit__(self, *_) -> None:
        self.close()
