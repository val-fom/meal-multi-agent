import json
import unittest

from starlette.testclient import TestClient

from recipe_search_agent import build_app, search_recipe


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
    def test_lookup_normalizes_query(self):
        recipe = search_recipe("  УКРАЇНСЬКИЙ   БОРЩ ")
        self.assertEqual(recipe["servings"], 4)
        self.assertIn("буряк", [ingredient["name"] for ingredient in recipe["ingredients"]])
        self.assertIsNone(search_recipe("ramen"))

    def setUp(self):
        self.client = self.enterContext(TestClient(build_app("http://testserver/")))

    def test_agent_card(self):
        response = self.client.get("/.well-known/agent-card.json")
        self.assertEqual(response.status_code, 200)
        card = response.json()
        self.assertEqual(card["name"], "Recipe Search Agent")
        self.assertTrue(card["capabilities"]["streaming"])
        self.assertEqual(card["skills"][0]["id"], "search-recipes")

    def test_send_returns_completed_task_with_recipe(self):
        response = self.client.post("/", json=request("message/send", "borscht"))
        self.assertEqual(response.status_code, 200)
        task = response.json()["result"]
        self.assertEqual(task["status"]["state"], "completed")
        self.assertEqual(task["artifacts"][0]["parts"][0]["data"]["recipe"]["name"], "Borscht")

    def test_unknown_dish_returns_empty_result(self):
        response = self.client.post("/", json=request("message/send", "ramen"))
        task = response.json()["result"]
        self.assertEqual(task["status"]["state"], "completed")
        self.assertIsNone(task["artifacts"][0]["parts"][0]["data"]["recipe"])

    def test_blank_query_is_rejected(self):
        response = self.client.post("/", json=request("message/send", "  "))
        task = response.json()["result"]
        self.assertEqual(task["status"]["state"], "rejected")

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
