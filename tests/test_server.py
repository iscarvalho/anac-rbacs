from contextlib import nullcontext

import psycopg
import pytest
from mcp import Client

from anac_rbacs.embeddings import HashingEmbedder
from anac_rbacs.indexing import load_document
from anac_rbacs.server import AppContext, create_server
from tests.test_comparison import load_two_versions
from tests.test_indexing import PROVISIONS, make_document
from tests.test_search import FailingEmbedder, embed_test_document


def make_client(connection: psycopg.Connection) -> Client:
    context = AppContext(lambda: nullcontext(connection), HashingEmbedder())
    return Client(create_server(lambda: nullcontext(context)))


@pytest.mark.anyio
async def test_buscar_norma_returns_citations(connection: psycopg.Connection) -> None:
    embed_test_document(connection)  # the default strategy is semantic: it needs vectors

    async with make_client(connection) as client:
        result = await client.call_tool(
            "buscar_norma", {"query": "composição que facilite revisões", "rbac": "121"}
        )

    assert not result.is_error
    assert result.structured_content is not None
    assert result.structured_content["result"][0]["citation"] == "RBAC 121.135(a)(2)"


@pytest.mark.anyio
async def test_limit_out_of_range_is_rejected(connection: psycopg.Connection) -> None:
    async with make_client(connection) as client:
        result = await client.call_tool("buscar_norma", {"query": "manuais", "limit": 99})

    assert result.is_error


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("buscar_norma", {"query": "manuais " * 100}),
        ("buscar_norma", {"query": ""}),
        ("explicar_requisito", {"citation": "RBAC 121.135" + "(a)" * 40}),
    ],
)
async def test_oversized_or_empty_text_is_rejected_before_any_work(
    connection: psycopg.Connection, tool: str, arguments: dict[str, str]
) -> None:
    # The embedder would raise if called: a rejected question must never reach the API.
    context = AppContext(lambda: nullcontext(connection), FailingEmbedder())
    async with Client(create_server(lambda: nullcontext(context))) as client:
        result = await client.call_tool(tool, arguments)

    assert result.is_error


@pytest.mark.anyio
async def test_explicar_requisito_returns_the_whole_list(connection: psycopg.Connection) -> None:
    load_document(connection, make_document(), PROVISIONS)

    async with make_client(connection) as client:
        result = await client.call_tool("explicar_requisito", {"citation": "121.135(a)"})

    assert not result.is_error
    assert result.structured_content is not None
    citations = [p["citation"] for p in result.structured_content["provisions"]]
    assert citations == ["RBAC 121.135(a)", "RBAC 121.135(a)(1)", "RBAC 121.135(a)(2)"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("citation", "message"),
    [("manuais", "RBAC 121.135(a)(2)"), ("RBAC 121.135(z)", "buscar_norma")],
)
async def test_explicar_requisito_errors_tell_the_agent_what_to_do(
    connection: psycopg.Connection, citation: str, message: str
) -> None:
    load_document(connection, make_document(), PROVISIONS)

    async with make_client(connection) as client:
        result = await client.call_tool("explicar_requisito", {"citation": citation})

    assert result.is_error
    assert message in str(result.content)


@pytest.mark.anyio
async def test_comparar_versoes_marks_declared_changes(connection: psycopg.Connection) -> None:
    load_two_versions(connection)

    async with make_client(connection) as client:
        result = await client.call_tool("comparar_versoes", {"rbac": "121"})

    assert not result.is_error
    assert result.structured_content is not None
    changes = result.structured_content["changes"]
    assert [(c["citation"], c["kind"], c["declared"]) for c in changes] == [
        ("RBAC 121.135(a)(1)", "changed", False),
        ("RBAC 121.135(a)(2)", "added", True),
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"rbac": "121", "citation": "RBAC 135.21"}, "is not in RBAC 121"),
        ({"rbac": "121", "from_amendment": 7}, "is not loaded"),
    ],
)
async def test_comparar_versoes_errors_tell_the_agent_what_to_do(
    connection: psycopg.Connection, arguments: dict[str, object], message: str
) -> None:
    load_two_versions(connection)

    async with make_client(connection) as client:
        result = await client.call_tool("comparar_versoes", arguments)

    assert result.is_error
    assert message in str(result.content)
