import argparse
import asyncio
import json
import re
from decimal import Decimal, ROUND_HALF_UP
from uuid import uuid4

import httpx
from openai import AsyncOpenAI, OpenAIError
from pydantic import BaseModel


class MealRequest(BaseModel):
    dish: str
    servings: int


async def parse_request(text: str, use_openai: bool) -> MealRequest:
    if use_openai:
        async with AsyncOpenAI(timeout=30) as client:
            response = await client.responses.parse(
                model="gpt-5-mini",
                instructions="Extract the dish name and number of servings. "
                "Use an empty dish or zero servings for missing values.",
                input=text,
                text_format=MealRequest,
                store=False,
            )
        request = response.output_parsed
    else:
        match = re.fullmatch(r"make\s+(.+?)\s+for\s+([0-9]+)", text.strip(), re.IGNORECASE)
        request = MealRequest(dish=match[1], servings=int(match[2])) if match else None

    if request is None or not request.dish.strip() or request.servings < 1:
        raise ValueError("Specify a dish and a positive serving count, e.g. make borscht for 4.")
    return request


async def agent_result(client: httpx.AsyncClient, url: str, part: dict, artifact_name: str) -> dict:
    card = await client.get(url.rstrip("/") + "/.well-known/agent-card.json")
    card.raise_for_status()
    reply = await client.post(card.json()["url"], json={
        "jsonrpc": "2.0",
        "id": str(uuid4()),
        "method": "message/send",
        "params": {"message": {
            "role": "user",
            "messageId": str(uuid4()),
            "parts": [part],
        }},
    })
    reply.raise_for_status()
    task = reply.json().get("result", {})
    if task.get("status", {}).get("state") != "completed":
        raise ValueError(f"{card.json()['name']} did not complete the request.")

    for artifact in task.get("artifacts", []):
        if artifact["name"] == artifact_name:
            return artifact["parts"][0]["data"]
    raise ValueError(f"Missing A2A artifact: {artifact_name}.")


# Convert catalogue units to the base units used by recipes.
UNITS = {
    "g": ("g", 1), "г": ("g", 1), "kg": ("g", 1000), "кг": ("g", 1000),
    "ml": ("ml", 1), "мл": ("ml", 1), "l": ("ml", 1000), "л": ("ml", 1000),
    "pc": ("pc", 1), "шт": ("pc", 1), "шт.": ("pc", 1),
}


def estimate_cost(quantity: Decimal, unit: str, quote: dict) -> Decimal | None:
    price = quote.get("price_uah")
    basis = quote.get("price_basis")
    if price is None or not isinstance(basis, str):
        return None
    match = re.fullmatch(r"\s*(?:за\s+|/\s*)?(?:(\d+(?:[.,]\d+)?)\s*)?([a-zа-я.]+)\s*", basis.casefold())
    if match is None or match[2] not in UNITS:
        return None
    price_unit, multiplier = UNITS[match[2]]
    priced_quantity = Decimal((match[1] or "1").replace(",", ".")) * multiplier
    if price_unit != unit or priced_quantity <= 0:
        return None
    return (Decimal(str(price)) * quantity / priced_quantity).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


async def plan_meal(client: httpx.AsyncClient, request: MealRequest, recipe_url: str, price_url: str) -> dict:
    result = await agent_result(
        client, recipe_url, {"kind": "text", "text": request.dish.strip()}, "recipe-search-result"
    )
    recipe = result["recipe"]
    if recipe is None:
        raise ValueError(f"No recipe found for {request.dish}.")

    ingredients = recipe["ingredients"]
    price_error = None
    try:
        result = await agent_result(client, price_url, {
            "kind": "data", "data": {"ingredients": [item["name"] for item in ingredients]},
        }, "price-quotes")
        quotes = {quote["ingredient"]: quote for quote in result["quotes"]}
    except (httpx.HTTPError, ValueError):
        price_error = "Price Agent could not return Silpo prices."
        quotes = {}

    scale = Decimal(request.servings) / recipe["servings"]
    items = []
    subtotal = Decimal("0.00")
    for item in ingredients:
        quantity = Decimal(str(item["quantity"])) * scale
        quote = quotes.get(item["name"], {})
        cost = estimate_cost(quantity, item["unit"], quote)
        if cost is not None:
            subtotal += cost
        items.append({
            "name": item["name"],
            "quantity": float(quantity),
            "unit": item["unit"],
            "product": quote.get("product"),
            "estimated_cost_uah": str(cost) if cost is not None else None,
        })

    all_priced = all(item["estimated_cost_uah"] is not None for item in items)
    return {
        "dish": recipe["name"],
        "servings": request.servings,
        "ingredients": items,
        "steps": recipe["steps"],
        "priced_items_subtotal_uah": str(subtotal),
        "estimated_total_uah": str(subtotal) if all_priced else None,
        "price_error": price_error,
    }


async def main() -> int:
    parser = argparse.ArgumentParser(description="Find and price a meal.")
    parser.add_argument("request", help='For example: "make borscht for 4"')
    parser.add_argument("--recipe-url", default="http://127.0.0.1:8001/")
    parser.add_argument("--price-url", default="http://127.0.0.1:8002/")
    parser.add_argument("--openai", action="store_true", help="Use GPT-5 mini to parse the request.")
    args = parser.parse_args()
    try:
        request = await parse_request(args.request, args.openai)
        async with httpx.AsyncClient(timeout=150, trust_env=False) as client:
            result = await plan_meal(client, request, args.recipe_url, args.price_url)
    except (httpx.HTTPError, ValueError, OpenAIError) as error:
        parser.exit(1, f"{error}\n")

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["estimated_total_uah"] is not None else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
