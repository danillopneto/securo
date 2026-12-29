# F0046. Prices compared from a product's photo

- Status: Accepted
- Date: 2026-12-28
- Origin: this fork (on the fork's own line, like F0001)
- Relates to: ADR 0004 (optional capabilities), ADR 0037 (document reading), ADR F0003 (a person's own provider account), ADR F0035 (the items of a purchase), ADR F0039 (receipts wait for their transaction)
- Extends: ADR 0016 (outbound calls), with SerpApi

## Context

Someone in a shop, with a product in hand, wants to know whether to buy it there, online or not at all. Two things answer that: what the shops ask today, and what was paid before, which Securo already holds in the items of past purchases.

The shops don't open their prices to an app like this one. Mercado Livre's search answered 403 without a login, and Amazon's API needs an affiliate account with sales. Google Shopping lists them together, and SerpApi reads it with 250 free searches a month.

A test on 2026-12-28 with 18 products, one round, decided the rest:

- At least two of Shopee, Mercado Livre and Amazon came up for 15 of the 18.
- Matching titles by words put a wrong product first in at least 5: another brand's phone with the same model number, an instruction manual, another version of the same milk.
- A small model judging the same titles got 16 right. One miss was another line of the product, the other a request too vague to have one answer.
- An answer weighs about 450 KB, and judging needs about 3 KB of it.
- The search brings no shipping cost, and its links go to Google's page for the product. Shipping and the shop's own link would take a second search for each listing.

## Decision

- **A feature of its own, with its own page.** Agents don't get it as a tool, neither the app's own nor apps outside Securo: a search spends a person's quota, and the page is where the product is confirmed first.
- **Each person searches with their own SerpApi key**, set by them as they set their own Pluggy client (ADR F0003): encrypted in `user_provider_credentials`, checked with SerpApi's account call before it is saved, never answered back, and following them into every workspace. There is no instance or workspace key, and nobody's search falls back to someone else's.
- **Off until a person has a key.** Without one the page only offers to add it, and nothing is read or searched. The page itself exists where documents are read: with the agents module and a document reading connection, and never on a managed instance.
- **The person confirms what will be searched.** The workspace's document reading connection reads the photo into name, brand, line, size and, if printed, the price. A search starts only from the confirmed fields, because it spends the quota and a vague name gets a vague answer. The fields can also be typed, without a photo.
- **A small copy of the photo is kept with its check.** At first the photo was deleted once read; a check opened later then had nothing to know the product by. The photo sent is still deleted once read, or once the read has failed for good. In its place stays a JPEG with a shorter side of 800 px, about 160 KB (measured on 9 real photos), without what the phone writes beside the picture. It is stored under the workspace's prefix, shown to the workspace's members, in the list of recent checks as a thumbnail made when asked for, and deleted with the check. One read but never compared, which no list shows, loses its photo after a day. While the page is open it shows the browser's own copy. SerpApi gets the product's words and nothing else: no photo, person, workspace or past purchase.
- **Past purchases come first and cost no search.** Items of this workspace's purchases that share words with the product in the last two years are offered to the model, which says which are likely the same. Receipts abbreviate, so each is shown with its line as printed, the day, the shop and the unit price, and is called likely, never certain. A product never bought shows nothing about it.
- **The model judges, the code counts.** For each listing, known by its number, the model answers same, pack, variant, other or unsure, and how many units a pack holds. Prices, shops and links always come from the search's answer. A listing without a verdict is unsure. Titles are written by sellers: they are sent as data, and nothing in them is followed.
- **Only "same" can be the cheapest.** Packs are compared by unit price, in a list of their own. A product sold by its number of items (a kit of 50 hangers) is priced by the item, and a kit with another number is a pack of so many items. A bare "50" is a number of items only once two titles say so, because it may be a shoe's size. Used items and eBay are left out before the model sees them: those Google marks as used, those whose title says so, and everything from Enjoei, whose listings the search never marks (none of 8 in the test) though Google's page for them does. A new item sold on Enjoei is lost with them, and a used one that neither Google nor its title gives away can still appear. Variants and unsure ones are kept folded, each with a unit price by the size in its own title, and none when the title sells several or leaves the size in doubt.
- **Amazon, Mercado Livre and Shopee are listed first**, in every list, each group from the lowest price. The cheapest is still the lowest of any shop: it keeps its mark, and stays in sight when the list is folded. A doubtful price goes last, whoever's it is.
- **A price under half the median of at least four "same" listings is shown with a warning and never named the cheapest.** The test had both a likely error and a plausible offer there, so a person looks.
- **Brazil only for now.** The search is for shops in Brazil and prices in reais; a listing in another currency is left out. So is a shop that sells from abroad, before the model sees it: Google converts its price to reais and gives the original beside it, and that original is how it is known. In the test, 31 of 698 listings had one, all in a foreign currency. A shop abroad that charges in reais, such as AliExpress or Shein, stays.
- **One search per product.** Prices are the listings' own. Shipping is neither searched nor mentioned on the page. A listing opens Google's page for it, which leads to the shop.
- **Each online listing shows its thumbnail.** The search's answer brings its address, on Google's image servers. The browser loads it straight from there, without a referrer, and only from the hosts those images use (`encrypted-tbn0` to `encrypted-tbn3.gstatic.com`); any other address, or one that fails, shows an icon. Nothing is copied to the instance. Google then sees the person's network address and which thumbnails were opened.
- **The quota is protected.** The same product asked again within 24 hours in the workspace reuses the answer, with its time shown. "Search again" spends a new search, because a person pressed it. A search needs write access and is rate limited. The searches left are the person's own: they come from SerpApi's account call, which is free, and are shown on the page. With none left, past purchases still answer.
- **A recent check can be deleted** by who can write, after confirming. The product's other checks in the workspace go with it, since the list names each product once and an older one would take its place; one still being looked up stays. The 24-hour reuse goes with them, so asking again spends a search.
- **Checks are kept for 30 days** in a table with `workspace_id`, then deleted. Money is `Decimal` from the moment the answer is parsed.

## Left out

- Barcodes. They are neither read nor searched.
- Shops registered by hand, such as the local supermarket's site. It would need a decision of its own on reaching addresses a person types.
- Shipping costs and delivery times.
- A tool for the agents. The logic lives in a service (ADR 0011), so one could be added later.
- Price alerts.
- A second price source. The search sits behind one function, so another can take its place.

## Consequences

- 250 searches a month are up to 250 products for each person with a free account.
- A check made by one member is reused by the others in the workspace within the 24 hours, whoever's key it used.
- Shipping can make the cheapest listing the worse buy, and the page doesn't warn about it. The person sees it at the shop.
- A check typed by hand, or made before photos were kept, has no photo. Neither has one of a photo that could not be made small.
- Each check asks the model up to three times: the photo, the past purchases and the listings. It costs what the connection costs.
- The key travels in the address of SerpApi's calls. Those addresses are never logged or shown in an error.
- A shop Google doesn't list is missing, and a price may have changed since Google read it. The page says when the prices were read.
- The model can still be wrong. Every listing keeps its title and link so a person can tell.
- Someone who shops outside Brazil gets only their past purchases compared.
- A past price is the line's as printed, before a discount given on the whole receipt.
- What was bought before is only as complete as the receipts whose items were kept.

## Enforced by

`backend/tests/test_price_checks.py`, `frontend/src/pages/price-compare.test.tsx` and `frontend/src/lib/price-check.test.ts`.
