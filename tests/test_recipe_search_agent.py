import json
import unittest
from contextlib import closing

from starlette.testclient import TestClient

from recipe_search_agent import BORSCHT, POTATO_SOUP, build_app, create_recipe_index, search_recipe


def request(method, query):
    return {
        "jsonrpc": "2.0",
        "id": "recipe-test",
        "method": method,
        "params": {
            "message": {
                "role": "user",
                "messageId": "recipe-query",
                "parts": [{"kind": "text", "text": query}],
            }
        },
    }


class RecipeSearchTests(unittest.TestCase):
    def setUp(self):
        self.client = self.enterContext(TestClient(build_app("http://testserver/")))

    def _send(self, query):
        response = self.client.post("/", json=request("message/send", query))
        self.assertEqual(response.status_code, 200)
        return response.json()["result"]

    def test_lookup_matches_unicode_aliases_and_whitespace(self):
        with closing(create_recipe_index()) as index:
            recipe = search_recipe(index, "  УКРАЇНСЬКИЙ   БОРЩ ")
        self.assertEqual(recipe, BORSCHT)

    def test_agent_card(self):
        response = self.client.get("/.well-known/agent-card.json")
        self.assertEqual(response.status_code, 200)
        card = response.json()
        self.assertEqual(card["name"], "Recipe Search Agent")
        self.assertTrue(card["capabilities"]["streaming"])
        self.assertEqual(card["skills"][0]["id"], "search-recipes")

    def test_send_returns_a_recipe_or_no_match(self):
        cases = [
            ("borscht", BORSCHT),
            ("картопляний суп", POTATO_SOUP),
            ("ramen", None),
            ('borscht" OR "soup', None),
        ]
        for query, expected_recipe in cases:
            with self.subTest(query=query):
                task = self._send(query)
                self.assertEqual(task["status"]["state"], "completed")
                result = task["artifacts"][0]["parts"][0]["data"]
                self.assertEqual(result, {"recipe": expected_recipe})

    def test_blank_query_is_rejected(self):
        self.assertEqual(self._send("  ")["status"]["state"], "rejected")

    def test_stream_emits_progress_recipe_and_completion(self):
        with self.client.stream("POST", "/", json=request("message/stream", "борщ")) as response:
            self.assertEqual(response.status_code, 200)
            self.assertIn("text/event-stream", response.headers["content-type"])
            events = [
                json.loads(line.removeprefix("data: "))["result"]
                for line in response.iter_lines()
                if line.startswith("data: ")
            ]

        states = [event["status"]["state"] for event in events if "status" in event]
        self.assertIn("working", states)
        self.assertEqual(states[-1], "completed")
        self.assertTrue(events[-1]["final"])
        artifacts = [event["artifact"] for event in events if event["kind"] == "artifact-update"]
        self.assertEqual(artifacts[0]["parts"][0]["data"]["recipe"]["name"], "Borscht")
