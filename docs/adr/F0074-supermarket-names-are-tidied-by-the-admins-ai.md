# F0074. Supermarkets' names are tidied by the admin's AI

- Status: Accepted
- Date: 2027-01-02
- Origin: this fork (on the fork's own line, like F0001)
- Changes: [F0072](F0072-local-market-prices-in-one-shared-history.md) (the names read from flyers now go to the admin's AI, an offer of "A ou B" is two products, and a search shows the last 30 days)

## Context

Flyers print names in capitals, OCR loses spaces ("CREMEDELEITEITALAC TP200G"), and one price may be of several products ("ARROZ CAMIL OU URBANO 5KG"). On 2027-01-02, 232 of the live instance's 3,254 listings had an "OU" and 168 had words stuck together. Such a name is like both brands it holds, so each honest "same" from the admin brought Camil and Urbano into one product.

Fixed rules cannot part words without a dictionary of brands. A model can, but it also invents: in a sample of 197 names it added a flavour nobody printed.

## Decision

- **The admin's AI rewrites each new name once**, after the flyers are read: spaces back, letters misread fixed, one product for each side of an "ou", and the brand, when the name says one. It is the connection already picked for suggestions. The answer is kept by printed name in `supermarket_names`, so a name that comes back next week costs nothing.
- **An answer is believed only when it says what was printed** (`believed`): the same numbers and sizes, no word that is not there, none left out, and no "sem", "zero", "light" or "diet" gained or lost. A refused one is asked about once more, and then the name stays as printed. So does every name when there is no AI or it fails.
- **Prices still come from the OCR alone.** The AI sees names, never a price, a date or an image.
- A choice of packaging or presentation ("peça ou pedaço") stays one product, and a list of brands left out ("exceto Italac") is never split.
- Each product of a split has the offer's whole price. One with a size is sold by the unit, even beside one sold by the kilo.
- **Two brands are never one product**, neither by a rule, nor by an answer, nor through a third name that says no brand. A name without a brand that could be of several is not asked about.
- A name that says "sabores", "tipos" or "fragrâncias" and one that says which are two products. Joined, they would bring every flavour together.
- **What was saved under a printed name moves to the products it sells** (`settle`), with its prices, the admin's answers and its place on shopping lists. An answer about a name that became two is dropped, as it says nothing of each. It asks nobody and can run again without changing anything.
- **Searches, similar products and a product's page show prices of the last 30 days.** The older ones are for the chart. A product with nothing newer still opens with what it has, a shopping list keeps its items, and the MCP tool has `include_older`.

## Consequences

- With an AI picked, its provider gets the names printed by the supermarkets, which are public, and nothing about a person.
- A run asks about 600 names at most, 40 at a time. A usual day has under 200 new ones.
- What the AI gets wrong within the printed words, like the order of them or a brand that is a kind, is not caught.

## Left out

- Letting the AI confirm that two names are one product. It still only suggests.
- Correcting a tidied name in the app.

Enforced by `backend/tests/test_supermarket_tidy.py`: what is believed and refused, a name asked about once, names kept as printed without an AI or when it fails, a split with its prices and lists, no two brands together, and the 30 days.
