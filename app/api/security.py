"""An optional API key. With API_KEY unset the API is open, which suits a laptop.

When it is set, every endpoint except /health wants the same value in an `X-API-Key` header.
"""

import hmac
from typing import Annotated

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from app import config as C

# declaring the header this way also puts an "Authorize" button on the /docs page
_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def require_api_key(sent: Annotated[str | None, Security(_header)] = None) -> None:
    if not C.API_KEY:
        return
    # compare_digest takes the same time whether the first or the last character is wrong,
    # so the response time gives no hint about how close a guess was
    if sent is None or not hmac.compare_digest(sent.encode(), C.API_KEY.encode()):
        raise HTTPException(401, "Missing or wrong API key. Send it in the X-API-Key header.")
