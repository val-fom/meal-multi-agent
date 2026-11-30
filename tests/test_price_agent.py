import json
import unittest
from unittest.mock import AsyncMock

from mcp.types import CallToolResult, TextContent
from starlette.testclient import TestClient

from price_agent import build_app, quote_ingredient


class SilpoQuoteTests(unittest.IsolatedAsyncioTestCase):
    async def test_quote_keeps_price_basis(self):
        session = AsyncMock()
        session.call_tool.side_effect = [
            CallToolResult(content=[TextContent(type="text", text="• Буряк — 24.90₴ / 1 кг\n  slug: beet")]),
            CallToolResult(content=[TextContent(type="text", text=json.dumps({
                "title": "Буряк", "price": "24,90", "displayRatio": "1 кг",
                "addToBasketStep": 0.1, "stock": 5,
            }))]),
        ]
        quote = await quote_ingredient(session, "буряк")
        self.assertEqual(quote["price_uah"], 24.90)
        self.assertEqual(quote["price_basis"], "1 кг")
        session.call_tool.assert_awaited_with("get_product", {"slug": "beet"})

    async def test_no_match_has_no_price(self):
        session = AsyncMock()
        session.call_tool.return_value = CallToolResult(
            content=[TextContent(type="text", text="Нічого не знайдено.")]
        )
        self.assertEqual(await quote_ingredient(session, "буряк"), {
            "ingredient": "буряк", "price_uah": None,
        })


class PriceAgentTests(unittest.TestCase):
    def setUp(self):
        self.lookup = AsyncMock(return_value=[{"ingredient": "буряк", "price_uah": 24.90}])
        self.client = self.enterContext(TestClient(build_app("http://testserver/", self.lookup)))

    def _request(self, ingredients, method="message/send"):
        return self.client.post("/", json={
            "jsonrpc": "2.0",
            "id": "price-test",
            "method": method,
            "params": {"message": {
                "role": "user",
                "messageId": "price-query",
                "parts": [{"kind": "data", "data": {"ingredients": ingredients}}],
            }},
        })

    def test_agent_card_and_quotes(self):
        card = self.client.get("/.well-known/agent-card.json").json()
        self.assertEqual(card["name"], "Price Agent")
        task = self._request([" буряк "]).json()["result"]
        self.assertEqual(task["status"]["state"], "completed")
        self.assertEqual(task["artifacts"][0]["parts"][0]["data"]["quotes"][0]["price_uah"], 24.90)
        self.lookup.assert_awaited_once_with(["буряк"])

    def test_invalid_ingredients_are_rejected(self):
        task = self._request([]).json()["result"]
        self.assertEqual(task["status"]["state"], "rejected")
        self.lookup.assert_not_called()

    def test_tool_failure_is_a_failed_task(self):
        self.lookup.side_effect = RuntimeError("fetch failed")
        with self.assertLogs(level="ERROR"):
            task = self._request(["буряк"]).json()["result"]
        self.assertEqual(task["status"]["state"], "failed")

    def test_stream_includes_final_status(self):
        response = self._request(["буряк"], "message/stream")
        self.assertIn("text/event-stream", response.headers["content-type"])
        events = [json.loads(line[6:])["result"] for line in response.text.splitlines() if line.startswith("data: ")]
        self.assertEqual(events[-1]["status"]["state"], "completed")
        self.assertTrue(events[-1]["final"])
