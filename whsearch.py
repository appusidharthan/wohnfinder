#!/usr/bin/env python3
"""Willhaben apartment/property search — zero-dependency CLI + MCP server.

Uses willhaben's internal app API (no auth required):
  Search : https://ad-search.willhaben.at/restapi/v2/search/atz/2/{propertyTypeId}?...
  Detail : https://www.willhaben.at/iad/object?adId=<id>  (__NEXT_DATA__ JSON)

Reference doc: https://github.com/Samxel/willhaben-mcp/blob/main/search_api.md
Property type ids: 131=Mietwohnung 101=Kaufwohnung 132=Miet-Haus 102=Kauf-Haus
                   90=Alle Immobilien 14=Grundstücke 42=Neubauprojekte
"""

import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import uuid

VERSION = "1.0.0"

SEARCH_HOST = "https://ad-search.willhaben.at/restapi/v2/search/atz/2/{ptype}"
DETAIL_URL = "https://www.willhaben.at/iad/object?adId={adid}"
HEADERS = {
    "Accept": "application/json",
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36",
    "x-wh-client": "api@tailored-apps.com;willhabenapp;android;8.57.0;responsive_app",
    "x-wh-visitor-id": str(uuid.uuid4()),  # rotate per process; SFID rotates per search
    "x-wh-date": "2026-01-01T00:00:00.000Z",
    "x-wh-security-version": "20130527022532",
}
SFID = None  # rotates per search — see search()

PROPERTY_TYPES = {
    "alle": 90, "mietwohnung": 131, "kaufwohnung": 101,
    "miethaus": 132, "kaufhaus": 102, "grundstueck": 14,
    "gewerbe-kauf": 15, "gewerbe-miete": 16,
    "ferien-kauf": 12, "ferien-miete": 32, "neubau": 42,
}
ROOM_BUCKETS = ["1X1", "2X2", "3X3", "4X4", "5X5", "6X9", "10X"]
# areaId 900=Wien, 1=Burgenland, 2=Kärnten, 3=NÖ, 4=OÖ, 5=Salzburg,
# 6=Steiermark, 7=Tirol, 8=Vorarlberg, 22000=Anderes
SORTS = {"actuality": 1, "nearest": 2, "price_asc": 3, "price_desc": 4, "relevance": 5}


def _get(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def _num(v):
    """Format filter numbers the way the API expects (no trailing .0)."""
    f = float(v)
    return str(int(f)) if f.is_integer() else str(f)


BEDROOM_WORDS = {1: "ein", 2: "zwei", 3: "drei", 4: "vier"}


def _has_n_bedrooms(desc, n):
    """True if description explicitly says n Schlafzimmer (NOT just 'n Zimmer')."""
    t = (desc or "").lower()
    word = BEDROOM_WORDS.get(n, str(n))
    return bool(re.search(
        rf"\b{n}[\s.-]*schlafzimmern?\b"     # 2 Schlafzimmer(n) / 2-Schlafzimmer
        rf"|\b{word}n?\s+schlafzimmern?\b"   # zwei Schlafzimmer(n)
        rf"|\b{word}n?[\s-]+schlaf\s?zimmer\b", t))


def _filter_bedrooms(ads, bedrooms, max_detail_fetches=15):
    """Austrian rooms count the living room: n bedrooms = n+1 rooms typically.
    Keep rooms==bedrooms+1 always; rooms==bedrooms only if description says n Schlafzimmer."""
    out, fetches = [], 0
    for ad in ads:
        try:
            rooms = int(ad.get("rooms") or 0)
        except (ValueError, TypeError):
            rooms = 0
        if rooms == bedrooms + 1:
            out.append(ad)  # living room + n bedrooms
        elif rooms == bedrooms:
            desc = ad.get("description_preview") or ""
            if not _has_n_bedrooms(desc, bedrooms) and fetches < max_detail_fetches:
                try:
                    det = listing_detail(ad["adId"])
                    desc = _strip_html(det.get("description") or "")
                    fetches += 1
                except Exception:
                    pass
            if _has_n_bedrooms(desc, bedrooms):
                out.append(ad)
    return out


def search(property_type="mietwohnung", area_ids=None, rooms=None, price_from=None,
           price_to=None, area_from=None, area_to=None, keyword=None,
           isprivate=None, periode=False, sort="actuality", rows=20, offset=0,
           free_area=None, preferences=None, bedrooms=None):
    """Search willhaben real estate. rooms: list of room-count ints or '3'/'4+'.
    bedrooms: n bedrooms — searches rooms n and n+1, dropping n-room ads that
    don't explicitly say n Schlafzimmer (living room counts as a room in Austria).
    free_area: list of outdoor types (balcony=20, terrace=10, loggia=30, garden=60).
    preferences: list of ESTATE_PREFERENCE ids (Abstellraum 24, Barrierefrei 25,
        Carport 26, Einbauküche 27, Fahrstuhl 4, Garage 23, Keller 250,
        Parkplatz 15, möbliert 28)."""
    paths = [str(PROPERTY_TYPES.get(pt, pt))
             for pt in (property_type if isinstance(property_type, list) else [property_type])]
    q = {}
    q = {
        "rows": str(rows), "offset": str(offset), "sort": str(SORTS.get(sort, sort)),
        "sfId": str(uuid.uuid4()), "isLog": "true",
    }
    if area_ids:
        q["areaId"] = [str(a) for a in (area_ids if isinstance(area_ids, list) else [area_ids])]
    if rooms:
        buckets = []
        for r in (rooms if isinstance(rooms, list) else [rooms]):
            s = str(r)
            if s == "4+": buckets += ["4X4", "5X5", "6X9", "10X"]
            elif s in ROOM_BUCKETS: buckets.append(s)
            else: buckets.append(f"{s}X{s}")
        q["NO_OF_ROOMS_BUCKET"] = buckets
    if price_from is not None: q["PRICE_FROM"] = _num(price_from)
    if price_to is not None: q["PRICE_TO"] = _num(price_to)
    if area_from is not None: q["ESTATE_SIZE/LIVING_AREA_FROM"] = _num(area_from)
    if area_to is not None: q["ESTATE_SIZE/LIVING_AREA_TO"] = _num(area_to)
    if keyword: q["keyword"] = str(keyword)
    if free_area:
        q["FREE_AREA/FREE_AREA_TYPE"] = [str(f) for f in (free_area if isinstance(free_area, list) else [free_area])]
    if preferences:
        q["ESTATE_PREFERENCE"] = [str(p) for p in (preferences if isinstance(preferences, list) else [preferences])]
    if isprivate is not None: q["ISPRIVATE"] = "1" if isprivate else "0"
    if periode: q["periode"] = "2"

    out = []
    for pt in paths:
        url = SEARCH_HOST.format(ptype=pt) + "?" + urllib.parse.urlencode(q, doseq=True)
        data = _get(url)
        ads = data.get("advertSummaryList", {}).get("advertSummary") or []
        normalized = [normalize(a) for a in ads]
        if bedrooms:
            normalized = _filter_bedrooms(normalized, bedrooms)
        out.append({"propertyTypeId": pt, "rowsFound": data.get("rowsFound"),
                    "ads": normalized})
    return out[0] if len(out) == 1 else out


def normalize(ad):
    attrs = {a["name"]: a["values"] for a in ad.get("attributes", {}).get("attribute", []) if a.get("values")}
    def one(k): return attrs.get(k, [None])[0]
    price = one("PRICE") or one("RENT/PER_MONTH_LETTINGS") or one("PRICE/AMOUNT")
    seo = one("SEO_URL") or ""
    published = one("PUBLISHED")
    import datetime
    ts = datetime.datetime.fromtimestamp(int(published) / 1000).strftime("%Y-%m-%d %H:%M") if published else None
    images = (attrs.get("ALL_IMAGE_URLS", [""])[0] or "").split(";")
    img = "https://news.willhaben.at/images/" + images[0] if images and images[0] else None
    return {
        "adId": ad.get("id"),
        "title": ad.get("description"),
        "price": price,
        "rooms": one("NUMBER_OF_ROOMS"),
        "living_area_m2": one("ESTATE_SIZE/LIVING_AREA"),
        "price_per_m2": one("PRICE/SQUARE_METER"),
        "location": one("LOCATION"),
        "postcode": one("POSTCODE"),
        "state": one("STATE"),
        "floor": one("FLOOR"),
        "property_type": one("PROPERTY_TYPE"),
        "published": ts,
        "image": img,
        "url": "https://www.willhaben.at/iad/" + seo,
        "description_preview": one("BODY_DYN"),
        "isPrivate": one("ISPRIVATE") == "1",
    }


def _strip_html(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def listing_detail(ad_id):
    """Full listing incl. untruncated description via the ad's web page."""
    req = urllib.request.Request(DETAIL_URL.format(adid=ad_id), headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        html = r.read().decode("utf-8", "replace")
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise RuntimeError("could not parse ad page (blocked or removed)")
    page = json.loads(m.group(1))
    details = page.get("props", {}).get("pageProps", {}).get("advertDetails", {})
    attrs = {a["name"]: a["values"] for a in details.get("attributes", {}).get("attribute", []) if a.get("values")}
    def one(k): return attrs.get(k, [None])[0]
    addr = details.get("advertAddressDetails") or {}
    location = addr.get("postalName") or "".join(addr.get("addressLines", {}).get("value", []))
    or_none = lambda v: None if v in (None, "") else v
    price = one("RENTAL_PRICE/PER_MONTH_FOR_DISPLAY") or one("PRICE_FOR_DISPLAY") or one("PRICE")
    img_list = details.get("advertImageList", {})
    if isinstance(img_list, dict):
        img_list = img_list.get("advertImage", [])
    images = [i.get("mainImageUrl") for i in img_list if isinstance(i, dict)]
    return {
        "adId": details.get("id") or str(ad_id),
        "title": details.get("description"),
        "price": price,
        "price_detail": or_none(one("PRICE/AMOUNT") or one("RENTAL_PRICE/PER_MONTH_NET")),
        "additional_cost": or_none(one("RENTAL_PRICE/ADDITIONAL_COST_NET")),
        "deposit": or_none(one("ADDITIONAL_COST/DEPOSIT")),
        "rooms": one("NO_OF_ROOMS"),
        "living_area_m2": one("ESTATE_SIZE/LIVING_AREA"),
        "location": location or one("LOCATION/ADDRESS_2"),
        "postcode": or_none(addr.get("postCode")),
        "floor": one("FLOOR"),
        "available_from": or_none(one("AVAILABLE_DATE")),
        "heating": or_none(one("HEATING")),
        "energy_hwb": or_none(one("ENERGY_HWB")),
        "construction_year": or_none(one("CONSTRUCTION_YEAR")),
        "isPrivate": one("ISPRIVATE") == "1",
        "seller": or_none(details.get("sellerProfileUserData", {}).get("name"))
            or one("CONTACT/COMPANYNAME") or one("CONTACT/NAME"),
        "description": _strip_html(one("DESCRIPTION")),
        "images": [i for i in images if i][:10],
        "url": f"https://www.willhaben.at/iad/object?adId={ad_id}",
    }


# ------------------------------------------------------- pet scan -----
PET_NO = ["keine haustiere", "keine tierhaltung", "haustierhaltung nicht",
          "keine katzen", "keine hunde", "tierhaltung nicht", "haustiere nicht",
          "haustiere sind nicht", "nicht gestattet", "nicht erlaubt", "untersagt",
          "ohne haustiere", "tierhaltung ausgeschlossen", "haustiere verboten"]
PET_YES = ["haustiere erlaubt", "haustierhaltung erlaubt", "haustiere willkommen",
           "katzen erlaubt", "hunde erlaubt", "tierhaltung erlaubt", "haustiere geduldet",
           "haustiere gerne", "katzen willkommen", "pets welcome",
           "haustiere nach absprache", "haustieren nach absprache", "haustiere gegen",
           "haustiere sind erlaubt", "haustiere die"]


def pet_scan(ad_id):
    """'no' / 'yes' / 'silent' based on the ad's own text. Silent is the common case:
    in Austria cats are allowed by default when the rental contract is silent."""
    det = listing_detail(ad_id)
    txt = ((det.get("title") or "") + " " + (det.get("description") or "")).lower()
    if any(w in txt for w in PET_NO):
        return "no", det
    if any(w in txt for w in PET_YES):
        return "yes", det
    return "silent", det


def pets_cmd():
    import argparse
    p = argparse.ArgumentParser(description="Scan listing text for pet-friendliness (no structured pets field exists)")
    p.add_argument("adids", nargs="+", help="one or more adIds")
    a = p.parse_args()
    for i, ad in enumerate(a.adids):
        try:
            verdict, det = pet_scan(ad)
            mark = {"no": "❌ NO PETS", "yes": "✅ PETS OK", "silent": "⚪ silent"}[verdict]
            print(f"{mark} | [{ad}] {(det.get('title') or '')[:60]}")
            print(f"  {det.get('url')}")
        except Exception as e:
            print(f"ERR | [{ad}] {e}")
        if i < len(a.adids) - 1:
            time.sleep(0.4)


# ---------------------------------------------------------------- CLI -----
def _cli():
    import argparse
    p = argparse.ArgumentParser(description="Search willhaben.at real estate", allow_abbrev=False)
    p.add_argument("--version", action="version", version=f"whsearch {VERSION}")
    p.add_argument("type", nargs="?", default="mietwohnung", help=f"property type: {', '.join(PROPERTY_TYPES)}")
    p.add_argument("--area", action="append", help="areaId (900=Wien, 601=Graz...), repeatable")
    p.add_argument("--rooms", action="append", help="room filter, repeatable ('2', '4+')")
    p.add_argument("--price-from", type=float); p.add_argument("--price-to", type=float)
    p.add_argument("--area-from", type=float, help="living area m2 min")
    p.add_argument("--area-to", type=float, help="living area m2 max")
    p.add_argument("--bedrooms", type=int, help="number of BEDROOMS (rooms-count logic: searches n+1 rooms, keeps n-room ads only if they say n Schlafzimmer)")
    p.add_argument("--free-area", action="append", help="outdoor filter, repeatable: balkon/terrasse/loggia/garten or id")
    p.add_argument("--pref", action="append", help="estate preference, repeatable: balkon=fahrstuhl/einbaukueche/keller/garage/... or id")
    p.add_argument("--keyword", help="search term (matches whole ad text)")
    p.add_argument("--private", action="store_true", help="only private sellers")
    p.add_argument("--new", action="store_true", help="only last 48h")
    p.add_argument("--sort", default="actuality", choices=list(SORTS))
    p.add_argument("--rows", type=int, default=20); p.add_argument("--offset", type=int, default=0)
    p.add_argument("--json", action="store_true", help="output raw JSON")
    a = p.parse_args()
    prefmap = {"fahrstuhl": 4, "parkplatz": 15, "abstellraum": 24, "barrierefrei": 25,
               "carport": 26, "einbaukueche": 27, "garage": 23, "keller": 250, "moebliert": 28}
    famap = {"balkon": 20, "terrasse": 10, "loggia": 30, "garten": 60}
    res = search(property_type=a.type, area_ids=a.area, rooms=a.rooms,
                 price_from=a.price_from, price_to=a.price_to,
                 area_from=a.area_from, area_to=a.area_to, keyword=a.keyword,
                 isprivate=True if a.private else None, periode=a.new,
                 sort=a.sort, rows=a.rows, offset=a.offset,
                 free_area=[famap.get(f.lower(), f) for f in (a.free_area or [])],
                 preferences=[prefmap.get(p.lower(), p) for p in (a.pref or [])],
                 bedrooms=a.bedrooms)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1)); return
    print(f"found: {res['rowsFound']}")
    for ad in res["ads"]:
        dims = " · ".join(str(x) for x in [
            f"{ad['rooms']} Zi" if ad['rooms'] else None,
            f"{ad['living_area_m2']} m²" if ad['living_area_m2'] else None] if x)
        print(f"- [{ad['adId']}] {ad['title'][:70]}")
        print(f"  {ad['price']} € | {dims} | {ad['location']} | {ad['published']}")
        print(f"  {ad['url']}")


# --------------------------------------------------------- routing -----
DISTRICT_CENTROIDS = {  # coarse fallback when an ad hides its exact address
    "1010": (48.2080, 16.3700), "1020": (48.2200, 16.3760), "1030": (48.1980, 16.3900),
    "1040": (48.1900, 16.3720), "1050": (48.1870, 16.3620), "1060": (48.1950, 16.3520),
    "1070": (48.2000, 16.3430), "1080": (48.2100, 16.3440), "1090": (48.2190, 16.3520),
    "1100": (48.1700, 16.3800), "1110": (48.1740, 16.4040), "1120": (48.1620, 16.3560),
    "1130": (48.1560, 16.3120), "1140": (48.1990, 16.3070), "1150": (48.1920, 16.3370),
    "1160": (48.2150, 16.3250), "1170": (48.2330, 16.3240), "1180": (48.2350, 16.3130),
    "1190": (48.2500, 16.3300), "1200": (48.2300, 16.3650), "1210": (48.2560, 16.4200),
    "1220": (48.2400, 16.4300), "1230": (48.1560, 16.3900),
}
DISTRICT_BY_NR = {str(int(pc[1:3])): v for pc, v in DISTRICT_CENTROIDS.items()}  # "1190" -> "19"
# willhaben Vienna district region ids are 117222 + district number (117223 = 1., 117244 = 22.)
AREA_ID_TO_POSTCODE = {str(117222 + n): f"1{n:02d}0" for n in range(1, 24)}
TRANSITOUS = "https://api.transitous.org/api/v2/plan"
NOMINATIM = "https://nominatim.openstreetmap.org/search"

# Recurring destinations: put shortcuts into ~/.config/whsearch/destinations.json, e.g.
# {"work": {"lat": 48.22, "lon": 16.37, "label": "My office"},
#  "home": {"lat": 48.22, "lon": 16.34, "label": "AKH Wien"}}
# then pass --to work / --to home without geocoding.
DESTINATIONS_FILE = os.path.join(
    os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
    "whsearch", "destinations.json")


def _known_destinations():
    dests = {}
    try:
        with open(DESTINATIONS_FILE) as f:
            for k, v in json.load(f).items():
                dests[k.lower()] = (float(v["lat"]), float(v["lon"]), v.get("label", k))
    except (OSError, ValueError, KeyError):
        pass
    return dests


def _geocode(address):
    known = _known_destinations().get(address.strip().lower())
    if known:
        return known[0], known[1], known[2]
    url = NOMINATIM + "?" + urllib.parse.urlencode({"q": address, "format": "json", "limit": 1})
    req = urllib.request.Request(url, headers={"User-Agent": "whsearch-tool/1.0"})
    r = json.loads(urllib.request.urlopen(req, timeout=30).read())
    if not r:
        raise RuntimeError(f"could not geocode {address!r}")
    return float(r[0]["lat"]), float(r[0]["lon"]), r[0]["display_name"]


def listing_coords(ad_id):
    """(lat, lon, approx?) from an ad's detail page; falls back to district centroid."""
    req = urllib.request.Request(DETAIL_URL.format(adid=ad_id), headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        html = r.read().decode("utf-8", "replace")
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json"[^>]*>(.*?)</script>', html, re.S)
    det = json.loads(m.group(1))["props"]["pageProps"]["advertDetails"]
    attrs = {a["name"]: a["values"] for a in det["attributes"]["attribute"] if a.get("values")}
    coords = attrs.get("COORDINATES", [None])[0]
    where = attrs.get("LOCATION", [None])[0] or (det.get("advertAddressDetails") or {}).get("postalName") or "?"
    if coords:
        lat, lon = (float(x) for x in coords.split(","))
        return lat, lon, False, where
    for key in ("POSTCODE", "AREA_ID", "REGION_AREA_ID"):
        val = attrs.get(key, [None])[0]
        if key == "POSTCODE" and val in DISTRICT_CENTROIDS:
            return *DISTRICT_CENTROIDS[val], True, where
        if val in AREA_ID_TO_POSTCODE:
            return *DISTRICT_CENTROIDS[AREA_ID_TO_POSTCODE[val]], True, where
    m = re.search(r"(\d+)\. Bezirk", where)
    if m and m.group(1) in DISTRICT_BY_NR:
        return *DISTRICT_BY_NR[m.group(1)], True, where
    raise RuntimeError("no coordinates and no known district for this ad")


def transit_route(frm, to, depart=None, arrival=None):
    """Public-transit route via the public MOTIS instance (transitous, covers Austria)."""
    q = {"fromPlace": f"{frm[0]:.5f},{frm[1]:.5f}", "toPlace": f"{to[0]:.5f},{to[1]:.5f}",
         "by": "TRANSIT",
         # ~4x faster on the public instance, same best duration
         "detailedTransfers": "false", "searchWindow": "900", "numItineraries": "1"}
    if arrival:
        q["timeMode"] = "ARRIVE"
        q["time"] = arrival
    else:
        q["time"] = depart or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    req = urllib.request.Request(TRANSITOUS + "?" + urllib.parse.urlencode(q),
                                 headers={"accept": "application/json", "User-Agent": "whsearch-tool/1.0"})
    d = json.loads(urllib.request.urlopen(req, timeout=60).read())
    its = d.get("itineraries", [])
    if not its:
        raise RuntimeError("no itinerary found")
    best = min(its, key=lambda c: c.get("duration") or 9e9)
    legs = best.get("legs", [])
    transit = [l for l in legs if l.get("mode") not in ("WALK",)]
    walk = sum(l.get("duration") or 0 for l in legs if l.get("mode") == "WALK")
    return {
        "minutes": round(best["duration"] / 60),
        "transfers": max(0, len(transit) - 1),
        "walk_minutes": round(walk / 60),
        "lines": [l.get("routeShortName") or l.get("mode") for l in transit],
    }


def route_cmd():
    import argparse
    p = argparse.ArgumentParser(description="Public-transit route from a willhaben listing to an address", allow_abbrev=False)
    p.add_argument("--version", action="version", version=f"whsearch {VERSION}")
    p.add_argument("adid", help="adId, or 'lat,lon' directly")
    p.add_argument("--to", required=True, help="destination address")
    p.add_argument("--depart", help="ISO departure time, e.g. 2026-12-14T07:45")
    a = p.parse_args()
    dest = _geocode(a.to)
    if re.fullmatch(r"-?\d+\.-?\d+", a.adid.replace(" ", "")):
        lat, lon = map(float, a.adid.split(","))
        approx, where = False, a.adid
    else:
        lat, lon, approx, where = listing_coords(a.adid)
    r = transit_route((lat, lon), dest, depart=a.depart)
    r["adId"] = a.adid
    r["url"] = f"https://www.willhaben.at/iad/object?adId={a.adid}" if re.fullmatch(r"\d+", a.adid) else None
    tag = " (approx. district center — seller hid exact address)" if approx else ""
    print(f"{where}{tag}")
    print(f"ad: {r['url']}")
    print(f"to: {dest[2]}")
    print(f"-> {r['minutes']} min | {r['transfers']} transfer(s) | {r['walk_minutes']} min walk | lines: {' + '.join(r['lines'])}")


# -------------------------------------------------------------- MCP -------
def _mcp():
    """Zero-dependency MCP stdio server. Tools: wh_search, wh_listing."""
    import textwrap
    FREE_AREA_MAP = {"balkon": 20, "terrasse": 10, "loggia": 30, "garten": 60}
    PREF_MAP = {"fahrstuhl": 4, "parkplatz": 15, "abstellraum": 24, "barrierefrei": 25,
                "carport": 26, "einbaukueche": 27, "garage": 23, "keller": 250, "moebliert": 28}
    TOOLS = [{
        "name": "wh_search",
        "description": ("Search willhaben.at (Austrian classifieds) real estate listings. "
                        "Default: rental apartments. Use property_type to switch. "
                        "area_ids: 900=Wien, 601=Graz(Stadt), 701=Innsbruck, 602=Linz... "
                        "rooms: e.g. ['2','3'] or ['4+'] for 4 or more. "
                        "Returns ads with adId, title, price, rooms, m2, location, url."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "property_type": {"type": "string", "enum": list(PROPERTY_TYPES), "default": "mietwohnung"},
                "area_ids": {"type": "array", "items": {"type": "integer"}},
                "rooms": {"type": "array", "items": {"type": "string"}, "description": "room buckets, e.g. ['2','4+']"},
                "price_from": {"type": "number"}, "price_to": {"type": "number"},
                "living_area_from": {"type": "number", "description": "m2 min"},
                "living_area_to": {"type": "number", "description": "m2 max"},
                "bedrooms": {"type": "integer", "description": "number of bedrooms; searches rooms n+1 (living room counts as a room), keeps n-room ads only if they explicitly say n Schlafzimmer"},
                "free_area": {"type": "array", "items": {"type": "string"}, "enum": ["balkon", "terrasse", "loggia", "garten"], "description": "outdoor space filter"},
                "preferences": {"type": "array", "items": {"type": "integer"}, "description": "ESTATE_PREFERENCE ids: Fahrstuhl 4, Parkplatz 15, Abstellraum 24, Barrierefrei 25, Carport 26, Einbauk\u00fcche 27, Garage 23, Keller 250, m\u00f6bliert 28"},
                "keyword": {"type": "string"},
                "is_private": {"type": "boolean", "description": "only private sellers"},
                "last_48h": {"type": "boolean"},
                "sort": {"type": "string", "enum": list(SORTS), "default": "actuality"},
                "rows": {"type": "integer", "default": 20},
                "offset": {"type": "integer", "default": 0},
            },
        },
    }, {
        "name": "wh_listing",
        "description": "Get full details of one willhaben listing by adId, incl. untruncated description.",
        "inputSchema": {"type": "object", "properties": {"ad_id": {"type": "string"}}, "required": ["ad_id"]},
    }, {
        "name": "wh_route",
        "description": "Public-transit route from a willhaben listing (by adId) or 'lat,lon' to an address, using Austrian transit data (Wiener Linien etc.). Returns minutes, transfers, walk time, lines. If the seller hid the exact address, the district centroid is used (approx flag).",
        "inputSchema": {"type": "object",
            "properties": {"ad_id": {"type": "string"}, "to": {"type": "string", "description": "destination address"},
                           "depart": {"type": "string", "description": "ISO departure time"}},
            "required": ["to"]},
    }, {
        "name": "wh_pets",
        "description": "Scan one willhaben listing's own text for pet-friendliness. Returns 'no' (explicitly bans pets), 'yes' (explicitly allows), or 'silent' (nothing said — the common case; in Austria cats are allowed by default when the rental contract is silent).",
        "inputSchema": {"type": "object", "properties": {"ad_id": {"type": "string"}}, "required": ["ad_id"]},
    }]
    tools_json = json.dumps({"jsonrpc": "2.0", "id": 1}).encode()  # placeholder

    def reply(req_id, result):
        print(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": result}), flush=True)

    while True:
        line = sys.stdin.readline()
        if not line:
            return
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = msg.get("method", "")
        mid = msg.get("id")
        if method == "initialize":
            reply(mid, {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "willhaben", "version": "1.0.0"},
            })
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            reply(mid, {"tools": TOOLS})
        elif method == "tools/call":
            name = msg["params"]["name"]
            args = msg["params"].get("arguments", {})
            try:
                if name == "wh_search":
                    r = search(property_type=args.get("property_type", "mietwohnung"),
                               area_ids=args.get("area_ids"), rooms=args.get("rooms"),
                               price_from=args.get("price_from"), price_to=args.get("price_to"),
                               area_from=args.get("living_area_from"), area_to=args.get("living_area_to"),
                               free_area=[FREE_AREA_MAP.get(str(f).lower(), f) for f in (args.get("free_area") or [])],
                               bedrooms=args.get("bedrooms"),
                               preferences=[PREF_MAP.get(str(p).lower(), p) for p in (args.get("preferences") or [])],
                               keyword=args.get("keyword"), isprivate=args.get("is_private"),
                               periode=args.get("last_48h"), sort=args.get("sort", "actuality"),
                               rows=args.get("rows", 20), offset=args.get("offset", 0))
                    r = {**r, "ads": r["ads"][:args.get("rows", 20)]}
                    text = json.dumps(r, ensure_ascii=False)
                elif name == "wh_listing":
                    text = json.dumps(listing_detail(args["ad_id"]), ensure_ascii=False)
                elif name == "wh_route":
                    if re.fullmatch(r"-?\d+\.-?\d+", args.get("ad_id", "").replace(" ", "")):
                        lat, lon = map(float, args["ad_id"].split(","))
                        approx, where = False, args["ad_id"]
                    else:
                        lat, lon, approx, where = listing_coords(args["ad_id"])
                    dest = _geocode(args["to"])
                    r = transit_route((lat, lon), dest, depart=args.get("depart"))
                    r["from"] = where
                    r["approx_from"] = approx
                    r["to"] = dest[2]
                    if re.fullmatch(r"\d+", args.get("ad_id", "")):
                        r["adId"] = args["ad_id"]
                        r["url"] = f"https://www.willhaben.at/iad/object?adId={args['ad_id']}"
                    text = json.dumps(r, ensure_ascii=False)
                elif name == "wh_pets":
                    verdict, det = pet_scan(args["ad_id"])
                    det["pet_verdict"] = verdict
                    text = json.dumps(det, ensure_ascii=False)
                else:
                    raise ValueError(f"unknown tool {name}")
                reply(mid, {"content": [{"type": "text", "text": text}]})
            except Exception as e:
                reply(mid, {"content": [{"type": "text", "text": f"error: {e}"}], "isError": True})
        elif method == "ping":
            reply(mid, {})
        elif mid is not None:
            print(json.dumps({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601,
                  "message": "method not found"}}), flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "mcp":
        _mcp()
    elif len(sys.argv) > 1 and sys.argv[1] == "route":
        sys.argv = sys.argv[1:]
        route_cmd()
    elif len(sys.argv) > 1 and sys.argv[1] == "pets":
        sys.argv = sys.argv[1:]
        pets_cmd()
    else:
        _cli()
