# wohnfinder

**Unofficial apartment finder for [willhaben.at](https://www.willhaben.at) — a zero-dependency Python CLI and MCP server built for AI agents.**

Search Austrian real estate with the same filters the website offers, check ads for pet-friendliness, pull full listing details, and calculate real public-transit commutes (Wiener Linien + ÖBB data) — all without an official API, login, or third-party dependencies.

> ⚠️ **Disclaimer:** This tool uses willhaben's internal, undocumented app endpoints. It is not affiliated with willhaben, may break without notice when they change something, and automated access may be restricted by willhaben's terms of use. Use it politely (the tool throttles detail requests) and at your own discretion.

## Why

Willhaben has no public API. This tool reverse-engineers the internal endpoints that work without authentication:

- **Search:** `https://ad-search.willhaben.at/restapi/v2/search/atz/2/{propertyTypeId}?...`
- **Detail:** the ad's web page `https://www.willhaben.at/iad/object?adId=<id>` (embeds `__NEXT_DATA__` JSON with the full, untruncated description)
- **Routing:** the public [MOTIS instance](https://api.transitous.org) (transitous) with Austrian GTFS feeds
- **Geocoding:** OpenStreetMap Nominatim

Best reverse-engineering reference: [Samxel/willhaben-mcp → search_api.md](https://github.com/Samxel/willhaben-mcp/blob/main/search_api.md)

## Install

Requires Python 3.10+. No packages needed.

```bash
git clone https://github.com/YOUR_USERNAME/wohnfinder.git
cd wohnfinder
chmod +x whsearch.py
ln -s "$(pwd)/whsearch.py" ~/.local/bin/wh   # optional: put it on PATH
```

## CLI usage

```bash
# 2-BEDROOM rental apartments in Vienna, ≥70 m², rent ≤ €1500, with outdoor space, by price
# (bedrooms ≠ rooms in Austria: the living room counts as a room — see below)
wh mietwohnung --area 900 --bedrooms 2 --area-from 70 --price-to 1500 \
  --free-area balkon --free-area loggia --sort price_asc

# Private sellers only, listings from the last 48h, JSON output
wh mietwohnung --area 900 --private --new --json

# Pet-friendliness scan (no structured pets field exists on willhaben)
wh pets 1197271082 961585757

# Commute check: real transit route from a listing to an address
wh route 1197271082 --to 'Stephansplatz, 1010 Wien' --depart '2026-12-14T07:45:00Z'

# Shortcut destinations you configured (see below)
wh route 1197271082 --to office --depart '2026-12-14T07:45:00Z'
```

### Rooms vs. bedrooms (`--bedrooms N`)

In Austria, listing room counts **include the living room**: "2 Zimmer" is usually living room + 1 bedroom. `--bedrooms 2` therefore searches the 2- and 3-room buckets, keeps 3-room ads (living room + 2 bedrooms), and keeps 2-room ads **only** if their description explicitly says "2 Schlafzimmer". Use plain `--rooms N` if you want raw room counts.

### Pet scan (`pets`)

Willhaben has no pets field — pet policy only ever appears in ad text. `wh pets <adId>...` scans each ad's full description and title for German pet wording and prints ❌ NO PETS / ✅ PETS OK / ⚪ silent. Silence is the common case; in Austria, cats are allowed by default when the rental contract is silent (a blanket "no pets" clause is legally invalid, but a specific "keine Katzen" clause is valid — always read the contract).

### Shortcut destinations

Put recurring destinations into `~/.config/whsearch/destinations.json`:

```json
{
  "work":   {"lat": 48.22, "lon": 16.37, "label": "My office"},
  "akh":    {"lat": 48.22, "lon": 16.34, "label": "AKH Wien"}
}
```

then use `--to work` / `--to akh` instead of a full address.

## MCP server (for AI agents)

Run as a stdio MCP server — register it in opencode, Claude Desktop, or any MCP client:

```json
{
  "mcpServers": {
    "wohnfinder": {
      "command": "python3",
      "args": ["/path/to/whsearch.py", "mcp"]
    }
  }
}
```

### Tools

| Tool | Description |
|---|---|
| `wh_search` | Search listings. Args: `property_type`, `area_ids`, `rooms`, `bedrooms`, `price_from/to`, `living_area_from/to`, `free_area` (balkon/terrasse/loggia/garten), `preferences` (Fahrstuhl 4, Keller 250, Einbauküche 27, Garage 23, Parkplatz 15, Abstellraum 24, Barrierefrei 25, Carport 26, möbliert 28), `keyword`, `is_private`, `last_48h`, `sort`, `rows`, `offset`. |
| `wh_listing` | Full details for one ad: untruncated description, running costs (Nebenkosten), deposit, available-from, heating, HWB energy value, construction year, seller, images. |
| `wh_route` | Public-transit route from a listing (or `lat,lon`) to an address. Returns minutes, transfers, walk time, lines. |
| `wh_pets` | Pet-friendliness verdict for one ad: `no` / `yes` / `silent`. |

Example agent query: *"Find me a 2-bedroom flat in Vienna under €1500 with a balcony, pets allowed, under 35 min from my office"* → the agent chains `wh_search` → `wh_pets` → `wh_route`.

## CLI reference

| Flag | Values |
|---|---|
| first arg | property type: `mietwohnung`(131) · `kaufwohnung`(101) · `miethaus`(132) · `kaufhaus`(102) · `alle`(90) · `grundstueck`(14) · `gewerbe-kauf`(15) · `gewerbe-miete`(16) · `ferien-kauf`(12) · `ferien-miete`(32) · `neubau`(42) |
| `--area` (repeat) | `900` Wien · `601` Graz · `701` Innsbruck · `602` Linz · `1`–`8` states · `22000` other |
| `--rooms` (repeat) | `1`–`6` · `4+` (= 4 or more) |
| `--bedrooms` | N = N+1 room buckets, see above |
| `--free-area` (repeat) | `balkon` · `terrasse` · `loggia` · `garten` |
| `--pref` (repeat) | `fahrstuhl` · `parkplatz` · `abstellraum` · `barrierefrei` · `carport` · `einbaukueche` · `garage` · `keller` · `moebliert` |
| `--price-from/--price-to` | EUR per month |
| `--area-from/--area-to` | living area m² |
| `--keyword` | matches whole ad text |
| `--private` / `--new` | private sellers only / last 48 h |
| `--sort` | `actuality` · `nearest` · `price_asc` · `price_desc` · `relevance` |
| `--rows` / `--offset` | pagination |
| `--json` | raw JSON output |

## How routing works

`wh route <adId> --to <address>` resolves the listing's location in this order: exact coordinates from the ad page → postcode → willhaben region ID → district number parsed from the location name → district centroid (flagged **approx**, ±10 min). The destination is geocoded via Nominatim (or looked up from your destinations config), then routed through the public MOTIS instance with real Austrian timetables. Departure time needs a `Z` suffix: `--depart '2026-12-14T07:45:00Z'`.

## Gotchas

- Filter numbers must be integers — the API returns **0 hits** for `"70.0"` (handled internally).
- `rowsFound` counts hits before the bedrooms post-filter; the returned list can be shorter.
- Ads titled "(reserviert)" are effectively taken; Gemeindewohnung/Direktvergabe/Tausch listings are council flats requiring Wohnsitz-Wohnticket points, swaps, or referrals.
- WG-Zimmer ads are single rooms, not whole apartments — filter them out by title.
- Detail requests are throttled (~0.4 s); the bedrooms filter caps detail fetches at 15.

## License

[MIT](LICENSE)
