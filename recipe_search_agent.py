import argparse
import json
import sqlite3
from contextlib import asynccontextmanager, closing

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


BORSCHT = {
    "name": "Borscht",
    "servings": 4,
    "ingredients": [
        {"name": "буряк", "quantity": 400, "unit": "g"},
        {"name": "картопля", "quantity": 300, "unit": "g"},
        {"name": "білокачанна капуста", "quantity": 250, "unit": "g"},
        {"name": "морква", "quantity": 100, "unit": "g"},
        {"name": "ріпчаста цибуля", "quantity": 100, "unit": "g"},
        {"name": "томатна паста", "quantity": 40, "unit": "g"},
        {"name": "соняшникова олія", "quantity": 30, "unit": "ml"},
    ],
    "steps": [
        "Sauté the chopped onion and carrot in oil.",
        "Add grated beets and tomato paste and cook briefly.",
        "Simmer diced potatoes and shredded cabbage in water until tender.",
        "Stir in the sautéed vegetables and simmer for 10 minutes.",
    ],
}


POTATO_SOUP = {
    "name": "Potato soup",
    "servings": 2,
    "ingredients": [
        {"name": "картопля", "quantity": 300, "unit": "g"},
        {"name": "морква", "quantity": 100, "unit": "g"},
        {"name": "вода", "quantity": 500, "unit": "ml"},
    ],
    "steps": ["Dice the potatoes and carrot and simmer in water until tender."],
}


def create_recipe_index() -> sqlite3.Connection:
    index = sqlite3.connect(":memory:")
    try:
        index.execute("CREATE VIRTUAL TABLE recipes USING fts5(name, aliases, recipe UNINDEXED)")
        index.executemany(
            "INSERT INTO recipes (name, aliases, recipe) VALUES (?, ?, ?)",
            [
                (BORSCHT["name"], "borsch, український борщ", json.dumps(BORSCHT)),
                (POTATO_SOUP["name"], "картопляний суп", json.dumps(POTATO_SOUP)),
            ],
        )
    except sqlite3.Error:
        index.close()
        raise
    return index


def search_recipe(index: sqlite3.Connection, query: str) -> dict | None:
    phrase = '"' + query.replace('"', '""') + '"'
    match = index.execute(
        "SELECT recipe FROM recipes WHERE recipes MATCH ? ORDER BY rank, rowid LIMIT 1",
        (phrase,),
    ).fetchone()
    return json.loads(match[0]) if match else None


class RecipeSearchExecutor(AgentExecutor):
    index: sqlite3.Connection

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        if context.message is None:
            raise ServerError(error=InvalidParamsError(message="A message is required."))

        query = context.get_user_input().strip()
        task = context.current_task
        if task is None:
            task = new_task(context.message)
            await event_queue.enqueue_event(task)

        updater = TaskUpdater(event_queue, task.id, task.context_id)
        if not query:
            error = DataPart(data={"error": "A dish name is required."})
            await updater.reject(message=updater.new_agent_message([Part(error)]))
            return

        await updater.start_work()
        recipe = search_recipe(self.index, query)
        result = DataPart(data={"recipe": recipe})
        await updater.add_artifact([Part(result)], name="recipe-search-result")
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        raise ServerError(error=UnsupportedOperationError())


def build_app(url: str):
    skill = AgentSkill(
        id="search-recipes",
        name="Search recipes",
        description="Find a recipe by its dish name.",
        tags=["recipe", "search"],
        examples=["borscht", "борщ"],
    )
    card = AgentCard(
        name="Recipe Search Agent",
        description="Looks up a recipe and returns its base servings and ingredients.",
        url=url,
        version="0.1.0",
        capabilities=AgentCapabilities(streaming=True),
        default_input_modes=["text/plain"],
        default_output_modes=["application/json"],
        skills=[skill],
    )
    executor = RecipeSearchExecutor()

    @asynccontextmanager
    async def lifespan(_app):
        with closing(create_recipe_index()) as index:
            executor.index = index
            yield

    handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=InMemoryTaskStore(),
    )
    return A2AStarletteApplication(agent_card=card, http_handler=handler).build(lifespan=lifespan)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the Recipe Search Agent.")
    parser.add_argument("--port", type=int, default=8001)
    args = parser.parse_args()
    host = "127.0.0.1"
    uvicorn.run(build_app(f"http://{host}:{args.port}/"), host=host, port=args.port)
