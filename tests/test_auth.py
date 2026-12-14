import httpx
import pytest
from pydantic import SecretStr
from starlette.types import Receive, Scope, Send

from anac_rbacs.auth import BearerTokenMiddleware, is_loopback, required_token
from anac_rbacs.settings import Settings


async def ok_app(scope: Scope, receive: Receive, send: Send) -> None:
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


def client() -> httpx.AsyncClient:
    app = BearerTokenMiddleware(ok_app, "s3cret")
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.anyio
@pytest.mark.parametrize("header", ["Bearer s3cret", "bearer s3cret", "Bearer  s3cret "])
async def test_the_right_token_reaches_the_app(header: str) -> None:
    async with client() as http:
        response = await http.post("/mcp", headers={"Authorization": header})

    assert (response.status_code, response.text) == (200, "ok")


@pytest.mark.anyio
@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "s3cret"}]
)
async def test_a_missing_or_wrong_token_is_rejected(headers: dict[str, str]) -> None:
    async with client() as http:
        response = await http.post("/mcp", headers=headers)

    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize(
    ("host", "expected"),
    [("127.0.0.1", True), ("localhost", True), ("::1", True), ("0.0.0.0", False)],
)
def test_is_loopback(host: str, expected: bool) -> None:
    assert is_loopback(host) is expected


def test_a_local_server_may_run_without_a_token() -> None:
    assert required_token(Settings(host="127.0.0.1", api_token=None)) is None


def test_a_reachable_server_refuses_to_start_without_a_token() -> None:
    with pytest.raises(SystemExit, match="ANAC_API_TOKEN"):
        required_token(Settings(host="0.0.0.0", api_token=None))


def test_the_token_comes_from_the_settings() -> None:
    settings = Settings(host="0.0.0.0", api_token=SecretStr("a-long-enough-s3cret"))

    assert required_token(settings) == "a-long-enough-s3cret"


@pytest.mark.parametrize("token", ["", "   "])
def test_an_empty_token_counts_as_unset(token: str) -> None:
    assert required_token(Settings(host="127.0.0.1", api_token=SecretStr(token))) is None
    with pytest.raises(SystemExit, match="must be set"):
        required_token(Settings(host="0.0.0.0", api_token=SecretStr(token)))


def test_a_short_token_is_refused() -> None:
    with pytest.raises(SystemExit, match="at least 16"):
        required_token(Settings(host="0.0.0.0", api_token=SecretStr("short")))
