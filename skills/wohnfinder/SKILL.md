---
name: wohnfinder
description: Search willhaben.at (Austrian classifieds) for apartments and other real estate via the `wh` CLI or the `wohnfinder` MCP server, including detail lookups, pet-policy checks, and public-transit commute calculations. Triggers when the user wants to find apartments, flats, houses, or listings on willhaben, asks about rents/prices in Austria, mentions Wien apartment hunting, Mietwohnung, Kaufwohnung filters, or asks about commute/travel time from a willhaben listing.
---

# wohnfinder — willhaben apartment search

Agent guide for `whsearch.py` (this repository). Zero dependencies, Python 3.10+.

- **CLI**: `wh` (symlink to `whsearch.py` on PATH) — human/table output, `--json` for machine output.
- **MCP**: `python3 /path/to/whsearch.py mcp` (stdio). Tools: `wh_search`, `wh_listing`, `wh_route`, `wh_pets`.

## Key domain knowledge (Austria)

- **Rooms count the living room.** "3 Zimmer" = living room + 2 bedrooms. To search by BEDROOMS use `--bedrooms N` (searches N and N+1 room buckets, keeps N-room ads only if the description says "N Schlafzimmer").
- **No pets field exists.** Pet policy is only ever in description text. To honor a pets constraint, use `wh pets <adId>...` (scans ad text) or scan full descriptions (`wh_listing`) for German pet wording: "keine Haustiere", "Tierhaltung ... nicht gestattet", "keine Katzen/Hunde" = excluded. Silence is the common case — in Austria cats are allowed by default when the rental contract is silent (OGH: blanket pet bans are invalid, but specific "keine Katzen" clauses are valid). If the user has pets, always run the pet scan and present the verdict per listing.
- **Heating / "no gas".** There is no heating search filter; post-filter on the detail `heating` field. Values seen: `Zentralheizung`, `Etagenheizung`, `Fernwärme`, `Fußbodenheizung`, `Gasheizung`, `Hauszentralheizung`, `Luftwärmepumpe`, `Elektroheizung`, `Ölheizung`, `Deckenheizung`, `Sonstige`, or missing. Drop `Gasheizung` outright, and also scan title + description for gas wording (`Gastherme`, `Gasetagenheizung`, `Gas-Kombitherme`, `Gaszentralheizung`, `Gasherd`, `Erdgas`). In old Vienna buildings, `Etagenheizung`/`Zentralheizung` with no fuel stated is often gas: flag those as "fuel unclear, ask" instead of calling them gas-free.
- **"Total" rent.** The search `price` is normally the gross monthly total (incl. Betriebskosten + USt). Some ads list only net rent; when the detail has `price_detail`/`additional_cost`, check that net + costs ≤ the budget, and read the description for "zzgl." (plus) costs.
- **"Prefer X" ≠ filter.** For soft preferences (balcony/garden), don't pass `--free-area` (it drops every ad without the structured field). Search without it, then rank ads whose text mentions Balkon/Loggia/Terrasse/Garten first.
- Prices are monthly rent in EUR. Listings marked "(reserviert)" are effectively taken. Gemeindewohnung/Direktvergabe/Tausch/Weitergabe listings are council flats needing Wohnsitz-Wohnticket points, swaps, or referral — flag them as special cases.

## CLI usage

```bash
# 2-bedroom rental apartments in Vienna, ≥70 m², rent ≤ €1500, with outdoor space, by price
wh mietwohnung --area 900 --bedrooms 2 --area-from 70 --price-to 1500 \
  --free-area balkon --sort price_asc

# Machine-readable
wh mietwohnung --area 900 --rooms 2 --price-to 1500 --json

# Pet scan (❌ NO PETS / ✅ PETS OK / ⚪ silent)
wh pets 1197271082 961585757

# Commute: real public-transit route from a listing to an address
wh route <adId> --to 'Stephansplatz, 1010 Wien' --depart '2026-12-14T07:45:00Z'
```

### Shortcut destinations

Recurring destinations live in `~/.config/whsearch/destinations.json` (outside the repo — never commit personal addresses/coordinates):

```json
{
  "work": {"lat": 48.22, "lon": 16.37, "label": "My office"},
  "home": {"lat": 48.22, "lon": 16.34, "label": "Wherever"}
}
```

Then use `--to work` / `--to home` without geocoding. If the user mentions a recurring destination (workplace, hospital, university), suggest adding it to that config once instead of typing addresses repeatedly.

## Reference

### Property types (1st CLI arg / `property_type`)
`mietwohnung`(131) · `kaufwohnung`(101) · `miethaus`(132) · `kaufhaus`(102) · `alle`(90) · `grundstueck`(14) · `gewerbe-kauf`(15) · `gewerbe-miete`(16) · `ferien-kauf`(12) · `ferien-miete`(32) · `neubau`(42)

### Area IDs (`--area`, repeatable)
`900` Wien · `601` Graz (Stadt) · `701` Innsbruck · `602` Linz · `1` Burgenland · `2` Kärnten · `3` Niederösterreich · `4` Oberösterreich · `5` Salzburg · `6` Steiermark · `7` Tirol · `8` Vorarlberg · `22000` other countries. District IDs also work (e.g. `117223` Wien 1., `117229` Wien 7.).

### Room buckets (`--rooms`, repeatable)
`1`…`6` → bucket `NXN`; `4+` → buckets 4X4 5X5 6X9 10X; `10` alone → 10+ rooms.

### Outdoor area (`--free-area`, repeatable)
`balkon`(20) · `terrasse`(10) · `loggia`(30) · `garten`(60). Multi-value = OR.

### Estate preferences (`--pref`, repeatable)
`fahrstuhl`(4) · `parkplatz`(15) · `abstellraum`(24) · `barrierefrei`(25) · `carport`(26) · `einbaukueche`(27) · `garage`(23) · `keller`(250) · `moebliert`(28). Multi-value = OR.

### Other flags
`--price-from/--price-to` (EUR/month) · `--area-from/--area-to` (living m²) · `--keyword` (matches whole ad text) · `--private` (private sellers only) · `--new` (last 48h) · `--sort` one of `actuality nearest price_asc price_desc relevance` · `--rows`/`--offset` pagination · `--json` raw JSON.

### Output fields (search)
`adId, title, price, rooms, living_area_m2, price_per_m2, location, postcode, state, floor, property_type, published, image, url, description_preview, isPrivate`.

### Detail lookup
MCP `wh_listing` with `{"ad_id": "..."}`. Returns untruncated description (HTML-stripped), price detail (net), additional costs (Nebenkosten), deposit, available-from, heating, HWB energy value, construction year, seller, images.

## Routing / commute check

MCP `wh_route` with `{"ad_id": "...", "to": "...", "depart": "ISO"}`. Returns `minutes`, `transfers`, `walk_minutes`, `lines`, `url`, `approx_from`.

- Coordinate resolution chain: exact `COORDINATES` from ad detail page → `POSTCODE` → willhaben region id (`AREA_ID`/`REGION_AREA_ID`, known: 117232=1100, 117243=1210, 117244=1220) → parse "N. Bezirk" from postalName → district centroid. If no exact coords, output says "approx. district center — seller hid exact address" and `approx_from: true` (±10 min uncertainty — ask the seller for the street before ranking).
- Routing backend: api.transitous.org/api/v2/plan (public MOTIS instance, Austrian GTFS incl. Wiener Linien). Geocoding via Nominatim. Both need a `User-Agent` header (set inside the tool). Departure time must carry a `Z` suffix: `'2026-12-14T07:45:00Z'`.
- Commute tables should combine **price + minutes** in one table — that is what users want to see.

## Quirks / gotchas

- Filter numbers must be integers ("70" not "70.0" — the API returns 0 hits for float-formatted values). The tool handles this via `_num()`.
- No auth needed; the API rejects requests without the `x-wh-client` app header (already set inside the tool).
- Be polite: when scanning many descriptions, the tool sleeps ~0.3–0.4 s between detail fetches. `_filter_bedrooms` caps detail fetches at 15.
- Search response `rowsFound` counts before keyword/bedroom post-filtering; the returned `ads` list may be shorter.
- The token-gated `publicapi.willhaben.at` detail endpoint is NOT needed — the ad's web page embeds `__NEXT_DATA__` JSON (what `wh_listing` uses).
- Full reverse-engineered API reference: https://github.com/Samxel/willhaben-mcp/blob/main/search_api.md

## Typical agent workflow

1. `wh` search with filters → shortlist of `adId`s.
2. Post-filter titles for non-apartments: Büro, Praxis, Praxisraum, Lager, Magazin, Geschäftsfläche, Notfallwohnung, Garage/Keller, WG-Zimmer / "Zimmer in Wohngemeinschaft" (single room, not a whole flat), and the special cases: reserviert, ANFRAGESTOP, Wiener Wohnen, Weitergabe, Tausch, Direktvergabe. `--area-from` matches whole-flat size, so WG rooms in big flats still appear.
3. For shortlisted ads run `wh pets` (or `wh_listing` + text scan) if the user has pets, and fetch details for anything ambiguous.
4. For each commute destination the user cares about, run `wh route <adId> --to <destination> --depart <ISO>` — one `--to` per invocation; run it once per destination. Monday 07:45 *Vienna time* is a representative commute departure: in winter that is `06:45:00Z`, in summer `05:45:00Z` (the `Z` time is UTC, not local). For many listings × destinations, import `whsearch` and call `listing_coords()` once per ad, then `transit_route()` per destination, which saves one detail fetch per destination.
5. Present a combined table: **price | Zi · m² | location | commute | link** (one commute column per destination), flag special cases (reserviert, Gemeindewohnung, Tausch, WG) and `approx`-coordinate listings.
