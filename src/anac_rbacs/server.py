"""MCP server that lets agents search the ANAC RBAC regulations."""

from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import AbstractContextManager, asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import Annotated

import psycopg
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from anac_rbacs.comparison import Comparison, compare_amendments
from anac_rbacs.db import connect
from anac_rbacs.embeddings import Embedder, voyage_embedder
from anac_rbacs.reading import Excerpt, parse_citation, read_excerpt
from anac_rbacs.search import SearchHit, search
from anac_rbacs.settings import Settings

INSTRUCTIONS = """\
Searches the Brazilian civil aviation regulations (RBAC) published by ANAC.
Each result carries a citation such as "RBAC 121.135(a)(2)": quote it when you answer,
so the user can check the source.
"""


@dataclass(frozen=True)
class AppContext:
    """What every tool call needs, opened once when the server starts."""

    connection: psycopg.Connection
    embedder: Embedder


@contextmanager
def production_context() -> Iterator[AppContext]:
    settings = Settings()
    with connect(settings) as connection:
        # Each statement commits on its own: a long-lived server must not sit inside one
        # transaction, which would keep it from seeing a re-indexed corpus.
        connection.autocommit = True
        yield AppContext(connection, voyage_embedder(settings))


def create_server(
    open_context: Callable[[], AbstractContextManager[AppContext]] = production_context,
) -> MCPServer[AppContext]:
    @asynccontextmanager
    async def lifespan(_server: MCPServer[AppContext]) -> AsyncIterator[AppContext]:
        with open_context() as context:
            yield context

    server = MCPServer("anac-rbacs", instructions=INSTRUCTIONS, lifespan=lifespan)

    @server.tool()
    def buscar_norma(
        query: Annotated[str, Field(description="The question or topic, in Portuguese.")],
        ctx: Context[AppContext],
        rbac: Annotated[
            str | None, Field(description='Only this RBAC, e.g. "121". Omit to search all.')
        ] = None,
        amendment: Annotated[
            int | None,
            Field(description="A specific amendment (emenda). Omit for the one in force."),
        ] = None,
        limit: Annotated[int, Field(ge=1, le=20, description="How many provisions.")] = 5,
    ) -> list[SearchHit]:
        """Find the RBAC provisions that best answer a question, best first."""
        app = ctx.request_context.lifespan_context
        return search(
            app.connection, app.embedder, query, rbac=rbac, amendment=amendment, limit=limit
        )

    @server.tool()
    def explicar_requisito(
        citation: Annotated[
            str, Field(description='A citation such as "RBAC 121.135(a)" or "121.135(a)(2)".')
        ],
        ctx: Context[AppContext],
        amendment: Annotated[
            int | None,
            Field(description="A specific amendment (emenda). Omit for the one in force."),
        ] = None,
    ) -> Excerpt:
        """Read a provision in full: its parent paragraphs for context, then the provision
        and all of its sub-items in order. Use it after buscar_norma to read a whole list
        instead of guessing items the search did not return."""
        try:
            ref = parse_citation(citation)
        except ValueError as error:
            raise ToolError(str(error)) from error

        app = ctx.request_context.lifespan_context
        excerpt = read_excerpt(app.connection, ref, amendment)
        if excerpt is None:
            raise ToolError(
                f"no provision {citation!r} in that amendment; use buscar_norma to find one"
            )
        return excerpt

    @server.tool()
    def comparar_versoes(
        rbac: Annotated[str, Field(description='The RBAC number, e.g. "121".')],
        ctx: Context[AppContext],
        citation: Annotated[
            str | None,
            Field(description='Only changes within this citation, e.g. "RBAC 121.135".'),
        ] = None,
        from_amendment: Annotated[
            int | None,
            Field(description="The older amendment. Omit for the one before the latest."),
        ] = None,
        to_amendment: Annotated[
            int | None, Field(description="The newer amendment. Omit for the latest.")
        ] = None,
    ) -> Comparison:
        """List what changed in an RBAC between two amendments: provisions added, removed or
        reworded, with the old and the new text.

        `declared: true` means the newer amendment's own notes say its resolution changed that
        provision: report those as certain. Other changes come from comparing the two PDFs and
        may be layout differences (a title wrapped onto the text, table columns in another
        order): report them separately, as differences to check, not as confirmed changes.
        """
        ref = None
        if citation is not None:
            try:
                ref = parse_citation(citation)
            except ValueError as error:
                raise ToolError(str(error)) from error
            if ref.rbac != rbac:
                raise ToolError(f"citation {citation!r} is not in RBAC {rbac}")

        app = ctx.request_context.lifespan_context
        try:
            return compare_amendments(app.connection, rbac, from_amendment, to_amendment, ref)
        except ValueError as error:
            raise ToolError(str(error)) from error

    return server


def main() -> None:
    create_server().run()  # stdio: the client starts this process and talks over stdin/stdout


if __name__ == "__main__":
    main()
