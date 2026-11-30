import unittest
from decimal import Decimal

import httpx

from main_agent import estimate_cost, parse_request, plan_meal
from price_agent import build_app as build_price_app
from recipe_search_agent import build_app as build_recipe_app


async def demo_prices(ingredients):
    prices = {"буряк": 30, "картопля": 25, "білокачанна капуста": 20, "морква": 25,
              "ріпчаста цибуля": 20, "томатна паста": 200, "соняшникова олія": 80}
    return [{
        "ingredient": name,
        "price_uah": prices[name],
        "price_basis": "1 л" if name == "соняшникова олія" else "1 кг",
    } for name in ingredients]


class MainAgentTests(unittest.IsolatedAsyncioTestCase):
    async def _plan(self, text, lookup):
        recipe_url = "http://recipe/"
        price_url = "http://prices/"
        recipes = build_recipe_app(recipe_url)
        prices = build_price_app(price_url, lookup)
        mounts = {url: httpx.ASGITransport(app) for url, app in (
            (recipe_url, recipes), (price_url, prices),
        )}
        async with recipes.router.lifespan_context(recipes):
            async with httpx.AsyncClient(mounts=mounts, trust_env=False) as client:
                request = await parse_request(text, use_openai=False)
                return await plan_meal(client, request, recipe_url, price_url)

    async def test_borscht_for_four_through_both_agents(self):
        plan = await self._plan("make borscht for 4", demo_prices)
        self.assertEqual(plan["dish"], "Borscht")
        self.assertEqual(plan["servings"], 4)
        self.assertEqual(len(plan["ingredients"]), 7)
        self.assertEqual(plan["estimated_total_uah"], "39.40")

    async def test_portions_scale(self):
        plan = await self._plan("make borscht for 8", demo_prices)
        self.assertEqual(plan["ingredients"][0]["quantity"], 800)
        self.assertEqual(plan["estimated_total_uah"], "78.80")

    async def test_missing_price_keeps_total_unknown(self):
        async def missing_beet(ingredients):
            return await demo_prices([name for name in ingredients if name != "буряк"])

        plan = await self._plan("make borscht for 4", missing_beet)
        self.assertIsNone(plan["estimated_total_uah"])
        self.assertEqual(plan["priced_items_subtotal_uah"], "27.40")

    async def test_failed_price_agent_still_returns_recipe(self):
        async def unavailable(_ingredients):
            raise RuntimeError("Silpo is unavailable")

        with self.assertLogs(level="ERROR"):
            plan = await self._plan("make borscht for 4", unavailable)
        self.assertEqual(plan["dish"], "Borscht")
        self.assertIsNone(plan["estimated_total_uah"])
        self.assertTrue(plan["price_error"])

    def test_cost_uses_matching_units_and_rounds_to_kopecks(self):
        quote = {"price_uah": 19.99, "price_basis": "за 100 г"}
        self.assertEqual(estimate_cost(Decimal("25"), "g", quote), Decimal("5.00"))
        self.assertIsNone(estimate_cost(Decimal("25"), "ml", quote))
