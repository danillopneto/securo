# F0072. Local market prices are collected daily into one history for the instance

- Status: Accepted
- Date: 2027-01-01
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0002 (workspace boundary), ADR 0004 (optional capabilities), ADR 0007 (background work), ADR 0008 (money), ADR 0009 (today), ADR F0035 (the items of a purchase), ADR F0037 (tokens for AI apps outside Securo)
- Extends: ADR 0016 (outbound calls), with the supermarkets' own sites; and ADR F0046 (prices compared from a photo), whose page now opens without an AI connection or a SerpApi key

It was built in steps, listed under Order of work. All five are built.

## Context

People who share this instance buy at the same few supermarkets in Goiânia and want to know, standing in the shop, whether a price is good: against the other markets today, and against what it was before. F0046 left local supermarkets out, for a decision of their own. This is that decision.

What the study of 2027-01-01 found:

- **Cerrado** answers its public site's own API without a login: one call brings all 188 offers with price, normal price and validity, and another finds a product by its barcode. It refused requests after about 60 in a short time. Of the 188 offers, 43 had ended the day before and 13 said no end.
- **Costa Atacadão, Dia a Dia Atacadista and Tatico** publish offers as images. The first two keep old ones within reach; for Tatico none were found.
- **Pró Brazilian** refuses programs, so it stays out.
- **OCR reads prices well, with no AI.** On 16 flyers and 247 prices, RapidOCR read at two sizes agreed on 240, all right, and left 7 to check. The price rules were adjusted on those same flyers. On 7 older pages, the two readings agreed on 86 of 86 prices from Costa and 25 of 46 from Dia a Dia, where a "$" was often read as a 5. Reading validity dates worked on 7 of 8 old pages.
- **Similar words are not enough to tell products apart.** They pair two beers of the same size and different brands. Asking for the same size and the same words joined 4 of 31 products, all rightly, and left 14 in doubt, about half of them the same product.

Measured for step 2, on the server (two Arm cores) and on the 96 flyers listed on 2027-01-01:

- Both readings of a flyer take 16 to 36 seconds, about 25 on average, with a peak of 717 MB of memory. So the first day takes about 40 minutes.
- The readings agreed on 1,113 offers and left 26 in doubt. On the 16 flyers whose prices were written down by a person, 240 of 247 were agreed on, all right.
- A mistake both readings make alike is not noticed. None was found in the pages checked.

Measured for step 3, on the 1,074 products of the first full day: the rules joined 48 pairs, all right when their names were read one by one, and left 33 questions, such as whether a beer that says "lager" is the one that does not. 33 offers waited for an answer because the two readings of a flyer differed.

## Decision

### One base for the instance

- Prices are public facts, like `fx_rates`, so their tables have no `workspace_id` and are listed with that reason in `tests/test_workspace_boundary_schema.py`. Seven tables, in `app/models/supermarket_price.py`: the **product** (`supermarket_products`); the product as a supermarket **lists** it, by its own name and number (`supermarket_listings`); the **price**, with the normal price, validity, first and last day seen (`supermarket_prices`); the **collection**, whether each supermarket was read that day (`supermarket_collections`); the **flyer**, with what it says (`supermarket_flyers`, `supermarket_flyer_items`); and the **pairs** of products compared, with their answers (`supermarket_product_pairs`). They say supermarket because market, in the code, is the stock market.
- A price gets a new row when it changes, or when it comes back after being gone. Otherwise its last day seen moves. A day the site could not be read does not split a price.
- An offer still listed after its end counts until its last day, and is not today's price. One that ended over a week before is not kept.
- Two supermarkets share a product by itself only through a barcode that means the same everywhere. The numbers a shop gives to what it weighs don't.
- What a person paid and their shopping list are not in these tables. They stay in the workspace (`purchase_items`, `shopping_list_items`), and the page puts them side by side.

### Collection

- **One switch for the instance, `SUPERMARKET_PRICES_ENABLED`, off by default.** Off, there are no calls, jobs, routes, menu or container.
- A daily job at 06:10 in Brasília (`app/tasks/supermarket_price_tasks.py`) reads each market, and two later tries that day ask only those not read yet. It makes few calls, spaced out, uses the addresses that bring many products at once, sends nothing about anyone, and stops at a refusal until the next attempt.
- Each market has its reader in code, under `app/providers/supermarkets/`. The admin turns one off, or the whole collection, on their page (kept in `app_settings`): its prices stay in the history and nothing is deleted.
- An answer that lost its shape is a failure, never a day without offers.
- **Flyers are read by OCR on the server, never by AI.** (Since [F0074](F0074-supermarket-names-are-tidied-by-the-admins-ai.md), the names it read, and nothing else, go to the admin's AI.) Each is read at two sizes. A price both readings agree on is saved; the others wait for an answer. The same image is never read twice.
- **The OCR runs in a container of its own** (`backend/flyer_ocr/`, the `flyers` Compose profile), because it opens images from other people's sites and because its libraries would weigh on everyone's backend image. It has no internet, database, secret or disk to write on, and comes last when the processor is busy. Without `SUPERMARKET_OCR_URL`, the supermarkets that publish flyers are not collected.
- Only images kept by the supermarket's own site are downloaded, and only those its page gives for Goiânia.
- **A price is paired with its name by where they are on the page**, with a layout for each supermarket: Tatico prints the name below the price, the other two above it, often with the photo between. Two products under one price, one by the kilo and one by the pack, wait for an answer.
- **A "$" read as a digit must not make a price.** When one reading has an extra 3, 5 or 8 in front and no "R$", and the other has the "R$", the price without the digit is the one. When neither saw the "R$" where it is printed big, it waits.
- A flyer counts for the days printed on it. Without them, it takes those of another page of its campaign, then the ones typed on the site, whose typing errors were seen; a date over 45 days ahead is not believed. With none, its offers are left out.
- A flyer gives a product no number, so its listing is known by the name, without accents, punctuation or spaces. A name printed differently another week becomes another product, until the grouping joins them or asks.
- A price only for the shop's loyalty club (Dia a Dia) is kept as such, beside the price for everyone, and the answers say so.
- A run reads flyers for 10 minutes and hands the rest to another run, so the worker's other jobs get their turn. What was already read answers meanwhile, and the answer says how many flyers are left. An image that fails three times is given up on.
- A market that could not be read is recorded as such. It never means that an offer ended.

### Who uses which AI

| What | AI | Whose connection | Without one |
|---|---|---|---|
| Reading the markets' flyers | none, OCR on the server | nobody's | always works |
| Grouping the products that are clearly equal | none, fixed rules | nobody's | always works |
| Tidying the names read, and parting "A ou B" (F0074) | yes, once per new name | the same one, picked by the instance admin | names stay as printed |
| Suggesting whether two doubtful names are one product | yes, once per new name | one connection, picked by the instance admin from their own | the admin answers with no suggestion |
| Reading a photo in "Comparar preços" | yes | the one picked for the person's workspace, as in F0046 | the product's name is typed |
| Judging the internet's listings | yes, plus the person's SerpApi key | the workspace's, as in F0046 | only the local markets answer |

- **The shared collection never spends a person's AI connection**, and nobody's falls back to someone else's. The admin's is used only after they pick it, for this purpose, and stops if they are no longer an admin.
- That AI gets product names, brands and sizes printed by the markets, and nothing about a person. The names are data: nothing in them is followed.
- **The AI suggests and the admin confirms.** An answer is kept, so a pair is asked about once, and it can be undone.
- Two names are joined without asking only when they have the same words and the same size, in any order, or the same barcode (`app/services/supermarket_names.py`). Accents, punctuation, a space lost by the OCR and words like "de", "com" and "a granel" do not count. In one supermarket's flyers, an offer of a unit with no size, equal in name and price to one by the kilo, is that one with its "kg" not read, and is left out. Another size, another number, or a "sem", "zero", "light" or "diet" that only one has makes another product, with no question.
- Two names are asked about when one says all the other does and more, or when a letter may have been misread.
- Joining moves no price: each product points at the one that stands for its group (`same_as_id`), so undoing an answer parts them as they were. Two that were told apart are never brought together through a third, and neither are two with different barcodes.

### What people see

- **"Comparar preços" has one search**, over the local markets, the internet or both. Anyone can type a name; the photo and the internet show only to who can use them. Searching the markets reads the base as the person types and calls nobody. The internet is searched only when asked, because it spends a search of the person's key.
- **With the switch on, a photo needs no SerpApi key**, only the workspace's AI connection. What it read is confirmed, with the price on the tag and the supermarket the person is in, and the answer says where it is cheaper and by how much. Only today's offers of that same product, in the same unit, count for that; similar ones are shown apart.
- **The history looks like the stock market page's charts**: periods, all markets or one. With no new offer the last price seen is kept, with the day it was seen. An offer that ended is shown as such and is never named today's cheapest. A fall is green and a rise red. Circles mark what the person paid, always on, except in privacy mode, where their place would tell the amount.
- What was paid comes from the items of the workspace's own receipts whose name matches the product's by the same rules that join supermarkets' names.
- Each supermarket keeps its colour, chosen to be told apart by people who are colour-blind in both themes (`MARKET_COLORS` in `frontend/src/lib/supermarket-prices.ts`).
- **The shopping list is the workspace's**, filled from a product's page or from a search on the list, which also suggests what the receipts say is usually bought. It splits the products by where each is cheapest today, or shows the whole list in each supermarket with what it lacks. It is left out of the backup, as it is made of this instance's products.
- **The admin gets a page of their own under Administration**: what waits to be confirmed, each market's state and switch, the daily collection and the AI connection. It opens from the admin settings.
- **An offer in doubt is answered there** with one of the prices read, a correction (name, price, by unit or kilo), or by leaving it out. The answer enters the history for the days the flyer counted, and can be undone. Only flyers still in their days are asked about.

### From an AI app, through MCP

- The MCP server gets two tools that read the whole base (`mcp_server/tools/supermarket_prices.py`): `search_supermarket_prices` finds a product in the markets with today's prices, each with its validity or the day it was last seen, and `get_supermarket_price_history` reads one product's history across them. The app's own agents get the same tools.
- They only read, so a read-only token (ADR F0037) is enough. They call no market and spend no AI connection or SerpApi search of Securo's.
- An answer says when a price was read and when an offer has ended, as the page does.
- The tools are not offered with the switch off. The internet comparison stays out of them, because it spends a person's quota (ADR F0046), and so do the admin's answers.

### The first six months

- Flyers from Costa (Goiás, and those for all its stores) and Dia a Dia (Goiânia) since July 2026 are loaded once, read outside the server. Cerrado and Tatico start on the first day collected.
- They are loaded by `backend/scripts/load_old_flyers.py`, which previews unless told to write and adds nothing when run again.
- An old price counts for the days printed on its flyer. An inner page without a legible date takes it from another page of its campaign, then from the days in its file's name; with none, it is left out and the script names it. A date far from the day the site got the image is not believed.
- An image under 1,200 pixels wide is doubled before it is read, in the daily collection too: on 9 old ones, the sure prices went from 38 to 101. Where a page's "R$" was read as a 3 on one price, no price of that page starting with 3 is sure.
- Each day keeps the lowest sure price of a name. Offers in doubt, and prices over twice or under half what the same name usually costs there, are kept with their flyer, make no price, and are not asked about on the admin page.
- Nothing collected changes: a product's old prices stop the day before its first collected one. The MCP answers say `prices_since` beside `collected_since`, and that old flyers don't hold every offer of their time.

## Order of work

One pull request each:

1. The base, the switch, the daily job and Cerrado.
2. The flyers by OCR, after measuring its speed and memory on the server. Done.
3. The admin page, grouping and suggestions. Done.
4. The first six months. Done.
5. The single search, the history and the shopping list. A price that came from a flyer has a link to it, the image on the supermarket's own site, found by supermarket, name, price and days. An old one may no longer open; Cerrado has none. The MCP answers carry it too. Done.

The MCP tools come with step 1, over Cerrado's prices, and answer for each market as it arrives.

## Still open

- Whether the AI is good at the doubtful pairs: it was not tested with a real model, and the page shows its suggestion beside the question, never in place of it.

## Left out

- Correcting a price both readings agreed on.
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

`backend/tests/test_supermarket_flyers.py`: one real page of each supermarket, prices in doubt never saved, no image read twice, no image asked of another site, and a failure that ends no offer. `backend/tests/test_supermarket_prices.py`: what Cerrado's reader keeps and refuses, a price row only on change, a failed collection ending no offer, products joined only by barcode, the MCP tools under a read-only token, and no job, tool or reader with the switch off. `backend/tests/test_supermarket_admin.py`: names of different sizes, brands or versions never joined, every answer undone, no AI call without the admin's choice or after they stop being one, a supermarket turned off not read, and only an administrator reaching the page's routes. `frontend/src/pages/admin/supermarket-prices.test.tsx`: what the page asks and sends. `backend/tests/test_supermarket_old_flyers.py`: the days an old flyer counts for, and nothing collected changed. `backend/tests/test_supermarket_compare.py`: what was paid and the list never leaving their workspace, and the flyer of each price. `frontend/src/lib/supermarket-prices.test.ts` and `frontend/src/pages/supermarket-compare.test.tsx`: an offer that ended never called the cheapest, and no internet search without being asked.
