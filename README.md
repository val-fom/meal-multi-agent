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

With the Python dependencies installed, use Node.js 18+ and npm to install
Silpo MCP locally in this project. The default location is central Kyiv.
Use `--latitude` and `--longitude` to select another location served by Silpo.

```sh
npm install --no-save --package-lock=false silpo-mcp@2.0.0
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

## Run the complete meal planner

Install the updated Python dependencies with
`python -m pip install -r requirements.txt`, then start the Recipe Search
Agent and the Price Agent in two terminals using the commands above.
From a third terminal, run:

```sh
python main_agent.py "make borscht for 4"
```

The Main Agent discovers both Agent Cards and calls the two servers over A2A.
It scales ingredients to the requested servings and calculates the estimated
cost of the quantities used, based on the available price units. A subtotal
covers the priced ingredients. The full total is null if any price or unit is
missing. The CLI exits with code 1 if the full total is unavailable.

The default parser supports `make <dish> for <servings>`. To use GPT-5 mini
for a free-form request, set `OPENAI_API_KEY` in your environment and pass
`--openai`:

```sh
python main_agent.py --openai "Please find borscht for four people"
```

The offline tests include the complete borscht flow through both A2A
applications with fixed test prices:

```sh
python -m unittest tests.test_main_agent.MainAgentTests.test_borscht_for_four_through_both_agents -v
```
