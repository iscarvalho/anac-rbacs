from contextlib import nullcontext

import psycopg
import pytest
from mcp import Client

from anac_rbacs.embeddings import HashingEmbedder
from anac_rbacs.indexing import load_document
from anac_rbacs.server import AppContext, create_server
from tests.test_indexing import PROVISIONS, make_document


def make_client(connection: psycopg.Connection) -> Client:
    context = AppContext(connection, HashingEmbedder())
    return Client(create_server(lambda: nullcontext(context)))


@pytest.mark.anyio
async def test_buscar_norma_returns_citations(connection: psycopg.Connection) -> None:
    load_document(connection, make_document(), PROVISIONS)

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
