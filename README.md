# Meal Multi-Agent

A Python meal planner for the multi-agent homework. The Main Agent calls
the Recipe Search Agent and the Price Agent over A2A. The Price Agent
gets grocery prices through Silpo MCP.

Demo scenario: `make borscht for 4`.

## Run the Recipe Search Agent

The agent uses a local SQLite FTS5 full-text index. On startup it indexes
two bundled recipes, borscht and potato soup, with English and Ukrainian
search terms.

With Python 3.11 or newer and SQLite with FTS5 support:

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

## Run the Price Agent

With the Python dependencies installed, use Node.js 18+ and `npx` to run the
Silpo MCP integration. The agent starts `silpo-mcp@2.0.0` when it looks up
prices. The first lookup may need to download the package. The default
location is central Kyiv. Use `--latitude` and `--longitude` to select another
location served by Silpo.

```sh
python price_agent.py
```

From another terminal, query the agent for a beet price:

```sh
curl -sS http://127.0.0.1:8002/ \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"message/send","params":{"message":{"role":"user","messageId":"demo-prices","parts":[{"kind":"data","data":{"ingredients":["буряк"]}}]}}}'
```

The `price-quotes` artifact contains the price in UAH and the price basis
reported by Silpo. A missing match returns a null price. A failed Silpo
connection returns a failed task. Offline tests run with the same unittest
command and use test responses for Silpo.
