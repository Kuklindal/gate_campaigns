import logging
import math
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import requests

log = logging.getLogger(__name__)
MAX_RETRY_WAIT = 60


class RemoteError(Exception):
    def __init__(self, message: str, *, status: int = -1, retry_after: int = 0):
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def retry_seconds(value: str | None) -> int:
    if not value:
        return 0
    try:
        return max(0, int(value))
    except ValueError:
        try:
            deadline = parsedate_to_datetime(value)
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=timezone.utc)
            return max(0, math.ceil((deadline - datetime.now(timezone.utc)).total_seconds()))
        except (ValueError, TypeError, OverflowError):
            return 0


def retry(max_retries, operation, *, transient_statuses):
    """Retry a callable that raises sanitized RemoteError instances."""
    for attempt in range(max_retries + 1):
        try:
            return operation()
        except RemoteError as error:
            wait = max(min(2 ** attempt, MAX_RETRY_WAIT), error.retry_after)
            if (
                error.status not in transient_statuses
                or attempt == max_retries
                or wait > MAX_RETRY_WAIT
            ):
                raise
            log.warning("%s. Повтор через %s с", error, wait)
            time.sleep(wait)


def gate_request(session, method, url, *, timeout, max_retries, **kwargs):
    def request():
        try:
            response = session.request(method, url, timeout=timeout, **kwargs)
        except (requests.Timeout, requests.ConnectionError):
            raise RemoteError("Gate: временная сетевая ошибка", status=0) from None
        except requests.RequestException:
            raise RemoteError("Gate: ошибка HTTP-запроса", status=-1) from None
        if response.status_code != 200:
            status = response.status_code
            raise RemoteError(
                f"Gate: HTTP {status}", status=status,
                retry_after=retry_seconds(response.headers.get("Retry-After")),
            )
        return response

    return retry(max_retries, request, transient_statuses={0, 429, *range(500, 600)})
