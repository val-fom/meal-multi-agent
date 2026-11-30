import argparse
import json
import logging
import math
import re
from collections.abc import Awaitable, Callable
from datetime import timedelta
from functools import partial
from pathlib import Path

import uvicorn
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.apps import A2AStarletteApplication
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import (
    AgentCapabilities,
    AgentCard,
    AgentSkill,
    DataPart,
    InvalidParamsError,
    Part,
    UnsupportedOperationError,
)
from a2a.utils import new_task
from a2a.utils.errors import ServerError
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import TextContent


async def call_silpo(session: ClientSession, tool: str, arguments: dict) -> str:
    result = await session.call_tool(tool, arguments)
    text = "\n".join(part.text for part in result.content if isinstance(part, TextContent))
    if result.isError or not text:
        raise RuntimeError(f"{tool}: {text or 'empty MCP result'}")
    return text


async def quote_ingredient(session: ClientSession, ingredient: str) -> dict:
    results = await call_silpo(session, "search_products", {"query": ingredient, "limit": 5})
    for slug in re.findall(r"^  slug: (\S+)\s*$", results, re.MULTILINE):
        product = json.loads(await call_silpo(session, "get_product", {"slug": slug}))
        try:
            price = float(str(product.get("price")).replace(",", "."))
        except ValueError:
            continue
        if math.isfinite(price) and price > 0 and product.get("stock") != 0:
            return {
                "ingredient": ingredient,
                "product": product["title"],
                "slug": slug,
                "price_uah": price,
                "price_basis": product.get("displayRatio") or product.get("ratio"),
                "basket_step": product.get("addToBasketStep"),
            }
    return {"ingredient": ingredient, "price_uah": None}


async def lookup_prices(ingredients: list[str], *, latitude: float, longitude: float) -> list[dict]:
    executable = Path(__file__).resolve().parent / "node_modules" / ".bin" / "silpo-mcp"
    server = StdioServerParameters(command=str(executable.resolve()))
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=20)) as session:
            await session.initialize()
            location = await call_silpo(
                session, "set_delivery_address", {"latitude": latitude, "longitude": longitude}
            )
            if not location.startswith("✅"):
                raise RuntimeError("Silpo could not select a store for the demo location.")
            return [await quote_ingredient(session, ingredient) for ingredient in ingredients]


class PriceExecutor(AgentExecutor):
    def __init__(self, lookup: Callable[[list[str]], Awaitable[list[dict]]]):
        self.lookup = lookup

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        if context.message is None:
            raise ServerError(error=InvalidParamsError(message="A message is required."))

        task = context.current_task
        if task is None:
            task = new_task(context.message)
            await event_queue.enqueue_event(task)
        updater = TaskUpdater(event_queue, task.id, task.context_id)

        ingredients = next(
            (
                part.root.data["ingredients"]
                for part in context.message.parts
                if isinstance(part.root, DataPart) and "ingredients" in part.root.data
            ),
            None,
        )
        if not isinstance(ingredients, list) or not ingredients or not all(
            isinstance(name, str) and name.strip() for name in ingredients
        ):
            await updater.reject(
                message=updater.new_agent_message(
                    [Part(DataPart(data={"error": "Send a non-empty list of ingredient names."}))]
                )
            )
            return

        await updater.start_work()
        try:
            quotes = await self.lookup([name.strip() for name in ingredients])
        except Exception:
            logging.exception("Silpo price lookup failed")
            await updater.failed(
                message=updater.new_agent_message(
                    [Part(DataPart(data={"error": "Silpo prices are unavailable."}))]
                )
            )
            return

        await updater.add_artifact([Part(DataPart(data={"quotes": quotes}))], name="price-quotes")
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise ServerError(error=UnsupportedOperationError())


def build_app(url: str, lookup: Callable[[list[str]], Awaitable[list[dict]]]):
    skill = AgentSkill(
        id="lookup-prices",
        name="Look up prices",
        description="Find Silpo products and prices for a list of ingredients.",
        tags=["prices", "groceries"],
    )
    card = AgentCard(
        name="Price Agent",
        description="Looks up grocery prices through Silpo MCP.",
        url=url,
        version="0.1.0",
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["application/json"],
        default_output_modes=["application/json"],
        skills=[skill],
    )
    handler = DefaultRequestHandler(agent_executor=PriceExecutor(lookup), task_store=InMemoryTaskStore())
    return A2AStarletteApplication(agent_card=card, http_handler=handler).build()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the Silpo Price Agent.")
    parser.add_argument("--port", type=int, default=8002)
    parser.add_argument("--latitude", type=float, default=50.4501)
    parser.add_argument("--longitude", type=float, default=30.5234)
    args = parser.parse_args()
    lookup = partial(lookup_prices, latitude=args.latitude, longitude=args.longitude)
    host = "127.0.0.1"
    uvicorn.run(build_app(f"http://{host}:{args.port}/", lookup), host=host, port=args.port)
