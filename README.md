# Meal Multi-Agent

A Python meal planner for the multi-agent homework. The Main Agent calls
the Recipe Search Agent and the Price Agent over A2A. The Price Agent
gets grocery prices through Silpo MCP.

Demo scenario: `make borscht for 4`.

## Run the Recipe Search Agent

This first version uses an in-memory borscht recipe. It demonstrates the
A2A contract before the local search engine is connected.

With Python 3.11 or newer:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python recipe_search_agent.py
```

Fetch the Agent Card:

```sh
curl -fsS http://127.0.0.1:8001/.well-known/agent-card.json
```

Send a streaming lookup with the dish name as the message text:

```sh
curl -sN http://127.0.0.1:8001/ \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"message/stream","params":{"message":{"role":"user","messageId":"demo-borscht","parts":[{"kind":"text","text":"borscht"}]}}}'
```

Use `message/send` in the same request to receive the completed task as
JSON. Both methods return the recipe in an artifact's data part. A lookup
with no match returns `{"recipe": null}`.

Run the offline tests:

```sh
python -m unittest discover -s tests -v
```
