# F0072. Local market prices are collected daily into one history for the instance

- Status: Accepted
- Date: 2027-01-01
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0002 (workspace boundary), ADR 0004 (optional capabilities), ADR 0007 (background work), ADR 0008 (money), ADR 0009 (today), ADR F0035 (the items of a purchase), ADR F0037 (tokens for AI apps outside Securo)
- Extends: ADR 0016 (outbound calls), with the supermarkets' own sites. Once the page is built, also ADR F0046 (prices compared from a photo), whose page will open without an AI connection or a SerpApi key

It is built in steps, listed under Order of work. The first one came with this record: the base, the daily collection of Cerrado and the MCP tools. What the other steps bring is agreed and not built.

## Context

People who share this instance buy at the same few supermarkets in Goiânia and want to know, standing in the shop, whether a price is good: against the other markets today, and against what it was before. F0046 left local supermarkets out, for a decision of their own. This is that decision.

What the study of 2027-01-01 found:

- **Cerrado** answers its public site's own API without a login: one call brings all 188 offers with price, normal price and validity, and another finds a product by its barcode. It refused requests after about 60 in a short time. Of the 188 offers, 43 had ended the day before and 13 said no end.
- **Costa Atacadão, Dia a Dia Atacadista and Tatico** publish offers as images. The first two keep old ones within reach; for Tatico none were found.
- **Pró Brazilian** refuses programs, so it stays out.
- **OCR reads prices well, with no AI.** On 16 flyers and 247 prices, RapidOCR read at two sizes agreed on 240, all right, and left 7 to check. The price rules were adjusted on those same flyers. On 7 older pages, the two readings agreed on 86 of 86 prices from Costa and 25 of 46 from Dia a Dia, where a "$" was often read as a 5. Reading validity dates worked on 7 of 8 old pages.
- **Similar words are not enough to tell products apart.** They pair two beers of the same size and different brands. Asking for the same size and the same words joined 4 of 31 products, all rightly, and left 14 in doubt, about half of them the same product.

## Decision

### One base for the instance

- Prices are public facts, like `fx_rates`, so their tables have no `workspace_id` and are listed with that reason in `tests/test_workspace_boundary_schema.py`. Four tables, in `app/models/supermarket_price.py`: the **product** (`supermarket_products`); the product as a supermarket **lists** it, by its own name and number (`supermarket_listings`); the **price**, with the normal price, validity, first and last day seen (`supermarket_prices`); and the **collection**, whether each supermarket was read that day (`supermarket_collections`). They say supermarket because market, in the code, is the stock market.
- A price gets a new row when it changes, or when it comes back after being gone. Otherwise its last day seen moves. A day the site could not be read does not split a price.
- An offer still listed after its end counts until its last day, and is not today's price. One that ended over a week before is not kept.
- Two supermarkets share a product by itself only through a barcode that means the same everywhere. The numbers a shop gives to what it weighs don't.
- What a person paid and their shopping list are not in these tables. They stay in the workspace, and the page puts them side by side.

### Collection

- **One switch for the instance, `SUPERMARKET_PRICES_ENABLED`, off by default.** Off, there are no calls, jobs, routes, menu or container.
- A daily job at 06:10 in Brasília (`app/tasks/supermarket_price_tasks.py`) reads each market, and two later tries that day ask only those not read yet. It makes few calls, spaced out, uses the addresses that bring many products at once, sends nothing about anyone, and stops at a refusal until the next attempt.
- Each market has its reader in code, under `app/providers/supermarkets/`. Turning one off becomes a setting with the admin page; until then the switch covers all.
- An answer that lost its shape is a failure, never a day without offers.
- **Flyers are read by OCR on the server, never by AI.** Each is read at two sizes. A price both readings agree on is saved; the others wait for an answer. The same image is never read twice.
- A market that could not be read is recorded as such. It never means that an offer ended.

### Who uses which AI

| What | AI | Whose connection | Without one |
|---|---|---|---|
| Reading the markets' flyers | none, OCR on the server | nobody's | always works |
| Grouping the products that are clearly equal | none, fixed rules | nobody's | always works |
| Suggesting whether two doubtful names are one product | yes, once per new name | one connection, picked by the instance admin from their own | the admin answers with no suggestion |
| Reading a photo in "Comparar preços" | yes | the one picked for the person's workspace, as in F0046 | the product's name is typed |
| Judging the internet's listings | yes, plus the person's SerpApi key | the workspace's, as in F0046 | only the local markets answer |

- **The shared collection never spends a person's AI connection**, and nobody's falls back to someone else's. The admin's is used only after they pick it, for this purpose, and stops if they are no longer an admin.
- That AI gets product names, brands and sizes printed by the markets, and nothing about a person. The names are data: nothing in them is followed.
- **The AI suggests and the admin confirms.** An answer is kept, so a pair is asked about once, and it can be undone.
- Two names are joined without asking only when type, brand and size are the same, or the barcode is.

### What people see

- **"Comparar preços" has one search**, over the local markets, the internet or both. Anyone can type a name; the photo and the internet show only to who can use them. Searching the markets reads the base and calls nobody.
- **The history looks like the stock market page's charts**: periods, all markets or one. With no new offer the last price seen is kept, with the day it was seen. An offer that ended is shown as such and is never named today's cheapest. A fall is green and a rise red. Circles mark what the person paid, always on.
- **The admin gets a page of their own under Administration**: what waits to be confirmed, each market's state and switch, the daily collection and the AI connection.

### From an AI app, through MCP

- The MCP server gets two tools that read the whole base (`mcp_server/tools/supermarket_prices.py`): `search_supermarket_prices` finds a product in the markets with today's prices, each with its validity or the day it was last seen, and `get_supermarket_price_history` reads one product's history across them. The app's own agents get the same tools.
- They only read, so a read-only token (ADR F0037) is enough. They call no market and spend no AI connection or SerpApi search of Securo's.
- An answer says when a price was read and when an offer has ended, as the page does.
- The tools are not offered with the switch off. The internet comparison stays out of them, because it spends a person's quota (ADR F0046), and so do the admin's answers.

### The first six months

- Flyers from Costa (Goiás, and those for all its stores) and Dia a Dia (Goiânia) since July 2026 are loaded once, read outside the server. Cerrado and Tatico start on the first day collected.
- An old price counts for the days printed on its flyer. An inner page without a legible date takes it from its campaign's cover; with neither, it waits for an answer.

## Order of work

One pull request each:

1. The base, the switch, the daily job and Cerrado.
2. The flyers by OCR, after measuring its speed and memory on the server.
3. The admin page, grouping and suggestions.
4. The first six months.
5. The single search, the history and the shopping list.

The MCP tools come with step 1, over Cerrado's prices, and answer for each market as it arrives.

## Still open

- How fast the OCR is on the server, a small Arm machine, and whether it runs in a container of its own so the other images don't grow.
- Pairing each price with its product's name, which needs a layout for each market.
- Whether the AI is good at the doubtful pairs: it was not tested.

## Left out

- Reading a person's photo by OCR. It was tested on flyers only, and a photo taken in a shop is another problem.
- Markets that refuse programs, and markets registered by typing an address.
- Price alerts.

## Consequences

- A market with a new kind of site needs a new version. A site that changes stops its reader until it is fixed, and the admin page says so.
- Flyers hold offers, not the whole shelf, so a missing product says nothing about its price there.
- The base is only for the region collected. Someone in another city sees prices that don't serve them.
- The admin has answers to give, most of them when the first six months arrive.
- A wrongly confirmed pair mixes two products for everyone until it is undone.

## Enforced by

`backend/tests/test_supermarket_prices.py`: what Cerrado's reader keeps and refuses, a price row only on change, a failed collection ending no offer, products joined only by barcode, the MCP tools under a read-only token, and no job, tool or reader with the switch off. The later steps bring theirs: grouping never joining different brands or sizes, and no AI call without the admin's choice.
