import logging

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

logger = logging.getLogger("trip_agent.http")


class ProviderError(RuntimeError):
    """Raised when an external provider cannot return usable data."""


@retry(
    retry=retry_if_exception_type(httpx.TransportError),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.5, max=4),
    reraise=True,
)
async def request_json(
    method: str,
    url: str,
    *,
    params: dict | None = None,
    headers: dict | None = None,
    json_body: dict | None = None,
    timeout: float = 30.0,
) -> dict:
    async with httpx.AsyncClient(timeout=timeout) as client:
        logger.debug("%s %s", method, url)
        response = await client.request(
            method,
            url,
            params=params,
            headers=headers,
            json=json_body,
        )
    if response.status_code >= 400:
        body = response.text[:300].replace("\n", " ")
        logger.warning("%s %s -> HTTP %d: %s", method, url, response.status_code, body)
        raise ProviderError(f"HTTP {response.status_code} from {url}: {body}")
    try:
        return response.json()
    except ValueError as exc:
        raise ProviderError(f"Non-JSON response from {url}") from exc
