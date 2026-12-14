"""Osprey Aether 70+ L (L/XL) + X-Bionic термобельё: Vinted.pl + OLX.pl + Kufar.by -> Telegram."""
import html
import http.cookiejar
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

# --- Настройки фильтров ---
OSPREY_QUERIES = ["osprey aether"]
OSPREY_MIN_LITERS = 70
OSPREY_MAX_PRICE_PLN = None       # например 600; None = без ограничения
OSPREY_ALLOW_UNKNOWN_SIZE = True  # слать объявления, где размер не указан (с пометкой)

XBIONIC_QUERIES = ["x-bionic", "x bionic"]
XBIONIC_MAX_PRICE_PLN = 400       # выгодные до 400 zł; None = без ограничения
XBIONIC_ALLOW_UNKNOWN_SIZE = True

SEEN_FILE = "seen.json"
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
DRY_RUN = os.environ.get("DRY_RUN", "").lower() in ("1", "true", "yes")
SEND_EXISTING = os.environ.get("SEND_EXISTING", "").lower() in ("1", "true", "yes")
ONLY_WATCHER = os.environ.get("ONLY_WATCHER", "").strip().lower()  # "", "osprey", "xbionic"
ONLY_SITE = os.environ.get("ONLY_SITE", "").strip().lower()        # "", "olx", "vinted", "kufar"
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
FIRECRAWL_KEY = os.environ.get("FIRECRAWL_API_KEY", "").strip()
FIRECRAWL_EVERY_MIN = 120         # Firecrawl не чаще раза в 2 часа
FC_STATE = "firecrawl_last.txt"
DEFAULT_PLN_TO_BYN = 0.73
_PLN_TO_BYN_CACHE = None


def get_pln_to_byn_rate():
    """Fetch official NBRB PLN->BYN exchange rate once per run (with fallback)."""
    global _PLN_TO_BYN_CACHE
    if _PLN_TO_BYN_CACHE is not None:
        return _PLN_TO_BYN_CACHE
    try:
        req = urllib.request.Request(
            "https://api.nbrb.by/exrates/rates/PLN?parammode=2",
            headers={"User-Agent": UA, "Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=12) as r:
            data = json.load(r)
        rate = float(data["Cur_OfficialRate"]) / float(data["Cur_Scale"])
        if 0.2 <= rate <= 3.0:
            _PLN_TO_BYN_CACHE = rate
            return rate
    except Exception as e:
        print(f"NBRB rate fallback ({e})", file=sys.stderr)
    _PLN_TO_BYN_CACHE = DEFAULT_PLN_TO_BYN
    return _PLN_TO_BYN_CACHE


def _price_in_pln(price, currency="PLN"):
    if price is None:
        return None
    if (currency or "PLN").upper() == "BYN":
        return price / get_pln_to_byn_rate()
    return price

KNOWN_VOLUMES = {45, 55, 60, 65, 70, 75, 85, 100}

SIZE_LABEL = r"(?:rozmiar|rozm\.?|size|velkost|veľkosť|velikost|gr\.?|größe|размер|р-р|størrelse|méret)"
SIZE_LXL = re.compile(
    rf"\bl\s*[/\-\\]\s*xl\b|\bl\s+xl\b|\blxl\b|"
    rf"\b{SIZE_LABEL}\s*[:\-]?\s*(?:l(?:\s*[/\-]\s*xl)?|xl)\b|"
    rf"\bxl\b",
    re.I,
)
SIZE_OTHER = re.compile(
    rf"\bs\s*[/\-\\]\s*m\b|\bxs\s*[/\-\\]\s*s\b|\bwxs\b|\bwm\b|"
    rf"\b{SIZE_LABEL}\s*[:\-]?\s*(?:xs|s|m|s\s*[/\-]\s*m|xs\s*[/\-]\s*s)\b",
    re.I,
)
NON_LITER_UNIT = r"(?:\s*(?:cm|mm|kg|g\b|gr\b|zł|zl|pln|eur|usd|%|h\b|dni|lat|rok|r\.|x\d))"
EXPLICIT_LITERS_RE = re.compile(r"(?<!\d)(\d{2,3})\s*(?:l|л|litr\w*)\b", re.I)
AETHER_VOL_RE = re.compile(
    r"\baether(?:\s+(?:ag|plus|pro|hd))?\s+(\d{2,3})(?!\d)(?!" + NON_LITER_UNIT + r")",
    re.I,
)
BARE_NUM_RE = re.compile(r"(?<!\d)(\d{2,3})(?!\d)(?!" + NON_LITER_UNIT + r")", re.I)

# --- X-Bionic regexes ---
XBIONIC_BRAND_RE = re.compile(r"\bx\s*[\-\s]?\s*bionic\b", re.I)
XBIONIC_EXCLUDE_WOMEN_KIDS_RE = re.compile(
    r"\b(?:damsk\w*|kobiet\w*|woman|women'?s?|lady|ladies|female|"
    r"dámsk\w*|žensk\w*|damen|femme|donne|donna|mujer|vrouw\w*|kvind\w*|női|moter\w*|"
    r"женск\w*|девоч\w*|детск\w*|реб[её]нк\w*|мальчик\w*|подрост\w*|"
    r"dziewcz\w*|chłopięc\w*|dzieci\w*|dzieck\w*|kids?|junior|youth|boy'?s?|girl'?s?|kinder|børn|vaik\w*|dívč\w*|chlapeck\w*)\b|"
    r"\b(?:6/7|8/9|10/11|12/13|14/15)\b|"
    r"\b\d{1,2}(?:\s*[/\-]\s*\d{1,2})?\s*(?:lat|let|лет|yrs?|years?)\b|"
    r"\b(?:104|110|116|122|128|134|140|146|152|158|164)(?:\s*[/\-]\s*(?:110|116|122|128|134|140|146|152|158|164|170))?\s*(?:cm|см)?\b",
    re.I,
)
XBIONIC_EXCLUDE_NON_THERMAL_RE = re.compile(
    r"\b(?:x[\s\-]?socks?|skarpet\w*|socks?|ponožk\w*|strømp\w*|socken|chaussett\w*|zokni\w*|носк\w*|гольф\w*|"
    r"czapk\w*|čiapk\w*|čepic\w*|beanie|opask\w*|headband|kominiark\w*|balaclav\w*|komin\b|neck\s*warmer|mütze|hue\b|"
    r"шапк\w*|повязк\w*|балаклав\w*|бафф\w*|перчатк\w*|варежк\w*|"
    r"rękawic\w*|gloves?|handschuh\w*|rukavic\w*|návlek\w*|nogawk\w*|rękawk\w*|"
    r"pás\s+na\s+běh\w*|pas\s+bieg\w*|running\s+belt|"
    r"kolarsk\w*|rowerow\w*|cycling|bib\s*shorts?|bibs?\b|spodenki\s+(?:rower\w*|do\s+biegania)|running\s+shorts|bike\b|mtb\b|cyklist\w*|вело\w*|шорты\s+для\s+бега|"
    r"kurtk\w*|jacket|bunda|bundy|kamizelk\w*|vesta?\b|vesty\b|bezrękawnik|płaszcz|buty\b|shoes?|sandal\w*|sneaker\w*|"
    r"куртк\w*|жилет\w*|кроссовк\w*|ботинк\w*|обув\w*|"
    r"biustonosz|stanik|bra\b|swim\w*|kąpiel\w*|strój\s+kąpiel\w*|трусы|бюстгальтер\w*|купальник\w*|плавк\w*)\b",
    re.I,
)
# Sizes for X-Bionic: reject S / XS / XXS / S-M / XS-S; allow M, M/L, L, L/XL, XL, XXL, 2XL, 3XL
XBIONIC_SIZE_REJECT_RE = re.compile(
    rf"\b(?:xxs|xs)\b|\b(?:xs\s*[/\-]\s*s|s\s*[/\-]\s*m)\b|"
    rf"\b{SIZE_LABEL}\s*[:\-]?\s*(?:xxs|xs|s|s\s*[/\-]\s*m|xs\s*[/\-]\s*s)\b|"
    rf"(?:^|[\s,(/|\-])s(?:$|[\s,)/|\-])",
    re.I,
)
XBIONIC_SIZE_ALLOW_RE = re.compile(
    rf"\b(?:(3xl|xxxl|2xl|xxl|l\s*[/\-]\s*xl|m\s*[/\-]\s*l|xl)|"
    rf"{SIZE_LABEL}\s*[:\-]?\s*(3xl|xxxl|2xl|xxl|l\s*[/\-]\s*xl|m\s*[/\-]\s*l|xl|l|m))\b",
    re.I,
)
XBIONIC_STANDALONE_ML_RE = re.compile(r"(?:^|[\s,(/|])(m|l)(?:$|[\s,)/|])", re.I)


def liters(text, allow_bare=True):
    if not text:
        return None
    explicit = [int(n) for n in EXPLICIT_LITERS_RE.findall(text) if 40 <= int(n) <= 120]
    if explicit:
        return max(explicit)
    near = [int(n) for n in AETHER_VOL_RE.findall(text) if 40 <= int(n) <= 120]
    if near:
        return max(near)
    if not allow_bare:
        return None
    bare = [int(n) for n in BARE_NUM_RE.findall(text) if 40 <= int(n) <= 120]
    if not bare:
        return None
    known = [n for n in bare if n in KNOWN_VOLUMES]
    return max(known) if known else max(bare)


def size_of_osprey(text):
    if not text:
        return None
    if SIZE_LXL.search(text):
        return "L/XL"
    if SIZE_OTHER.search(text):
        return "other"
    return None


def matches_osprey(title, desc, price, currency="PLN"):
    text = f"{title} {desc}"
    low = text.lower()
    if "aether" not in low or re.search(r"\bariel\b", low):
        return None
    vol = liters(title, allow_bare=True) or liters(desc, allow_bare=False)
    if vol is None or vol < OSPREY_MIN_LITERS:
        return None
    sz = size_of_osprey(text)
    if sz == "other" or (sz is None and not OSPREY_ALLOW_UNKNOWN_SIZE):
        return None
    price_pln = _price_in_pln(price, currency)
    if OSPREY_MAX_PRICE_PLN and price_pln and price_pln > OSPREY_MAX_PRICE_PLN:
        return None
    return {
        "icon": "🎒",
        "tag": "Osprey",
        "meta": f"{vol} л · размер {sz or 'не указан'}",
        "liters": vol,
        "size": sz or "не указан",
    }


def _xbionic_size(title, desc, size_raw=""):
    """Return ('allow', label) | ('reject', reason) | ('unknown', 'не указан')."""
    text = f"{title} {desc}"
    # Always reject S/M, M/S, XS/S even if dropdown says "M"
    if re.search(r"s\s*[/\-]\s*m\b|\bm\s*[/\-]\s*s\b|xs\s*[/\-]\s*s\b", title, re.I):
        return ("reject", "S/M")

    sraw = (size_raw or "").strip()
    if sraw:
        # Kufar sizes can be comma-separated like "50 (L), 52 (XL), 52-54 (XXL)" or "46 (S), 48 (M)"
        if "(" in sraw:
            letters = [x.upper() for x in re.findall(r"\((3XL|XXXL|2XL|XXL|XL|L|M|S|XS|XXS)\)", sraw, re.I)]
            if letters:
                has_small = any(x in ("XXS", "XS", "S") for x in letters)
                has_big = any(x in ("L", "XL", "XXL", "2XL", "3XL", "XXXL") for x in letters)
                if has_small and not has_big:
                    return ("reject", "/".join(letters))
                allowed = [x for x in letters if x not in ("XXS", "XS", "S")]
                if allowed:
                    return ("allow", "/".join(dict.fromkeys(allowed)))
        # Vinted women's sizes look like "XS / 34", "S / 36", "M / 38", "L / 40", "XL / 42", "XXL / 44"
        if re.search(r"/\s*(?:32|34|36|38|40|42|44)\b", sraw):
            return ("reject", f"women {sraw}")
        if re.fullmatch(r"(?:xxs|xs|s|xs\s*[/\-]\s*s|s\s*[/\-]\s*m|m\s*[/\-]\s*s)(?:\s*/\s*\d+)?", sraw, re.I):
            return ("reject", sraw.upper())
        m_std = re.match(r"^(3xl|xxxl|2xl|xxl|l\s*[/\-]\s*xl|m\s*[/\-]\s*l|xl|l|m)(?:\s*/\s*\d+)?$", sraw, re.I)
        if m_std:
            return ("allow", re.sub(r"\s+", "", m_std.group(1).upper()))
        m_eu = re.fullmatch(r"(\d{2})", sraw)
        if m_eu:
            num = int(m_eu.group(1))
            if 34 <= num <= 46:
                return ("reject", sraw)
            if 48 <= num <= 62:
                return ("allow", f"EU {num}")

    # Check attached or standalone S/M, M/S, XS/S first (e.g. "AccumulatorS/M", "size m/s", "XS")
    if re.search(
        rf"s\s*[/\-]\s*m\b|\bm\s*[/\-]\s*s\b|xs\s*[/\-]\s*s\b|\b(?:xxs|xs)\b|"
        rf"\b{SIZE_LABEL}\s*[:\-]?\s*(?:xxs|xs|s)(?!\s*[/\-]\s*(?:l|xl))\b",
        text,
        re.I,
    ):
        return ("reject", "S/XS")
    m_allow = XBIONIC_SIZE_ALLOW_RE.search(text)
    if m_allow:
        lbl = (m_allow.group(1) or m_allow.group(2) or "").upper()
        return ("allow", re.sub(r"\s+", "", lbl))
    # Standalone single-letter S in title (e.g. "X-Bionic Energy Accumulator S")
    if re.search(r"(?:^|[\s,(/|\-])s(?:$|[\s,)/|\-])", title, re.I):
        return ("reject", "S")
    m_ml = XBIONIC_STANDALONE_ML_RE.search(title)
    if m_ml:
        return ("allow", m_ml.group(1).upper())
    return ("unknown", "не указан")


def matches_xbionic(title, desc, price, size_raw="", currency="PLN"):
    if not XBIONIC_BRAND_RE.search(title):
        return None
    text = f"{title} {desc}"
    if XBIONIC_EXCLUDE_WOMEN_KIDS_RE.search(text):
        return None
    if XBIONIC_EXCLUDE_NON_THERMAL_RE.search(text):
        return None
    price_pln = _price_in_pln(price, currency)
    if XBIONIC_MAX_PRICE_PLN is not None and price_pln is not None and price_pln > XBIONIC_MAX_PRICE_PLN:
        return None
    kind, sz_label = _xbionic_size(title, desc, size_raw)
    if kind == "reject":
        return None
    if kind == "unknown" and not XBIONIC_ALLOW_UNKNOWN_SIZE:
        return None
    return {
        "icon": "👕",
        "tag": "X-Bionic",
        "meta": f"размер {sz_label}",
        "size": sz_label,
    }


def matches(title, desc, price):
    """Backwards-compatible alias for Osprey matcher."""
    return matches_osprey(title, desc, price)


def _fetch_html(opener, url):
    headers = {
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.8",
    }
    with opener.open(urllib.request.Request(url, headers=headers), timeout=30) as r:
        return r.read().decode("utf-8", "replace")


def _extract_olx_state(page_html):
    m = re.search(r'window\.__PRERENDERED_STATE__\s*=\s*"((?:[^"\\]|\\.)*)"', page_html)
    if not m:
        raise RuntimeError("OLX __PRERENDERED_STATE__ not found in HTML")
    return json.loads(json.loads('"' + m.group(1) + '"'))


def _extract_olx_photo(o):
    for key in ("photos", "photosSet"):
        vals = o.get(key) or []
        if not isinstance(vals, list):
            continue
        for p in vals:
            u = p if isinstance(p, str) else (p.get("link") or p.get("url") if isinstance(p, dict) else "")
            if u and u.startswith("http"):
                return u.replace("{width}x{height}", "1000x700")
    return ""


def parse_olx_html(page_html):
    state = _extract_olx_state(page_html)
    listing = state.get("listing") or {}
    ads = (listing.get("listing") or {}).get("ads") or listing.get("ads") or []
    out, ids = [], set()
    for o in ads:
        oid = o.get("id")
        if not oid or oid in ids:
            continue
        ids.add(oid)
        price = None
        pr = o.get("price") or {}
        reg = pr.get("regularPrice") or {}
        if reg.get("value") is not None:
            try:
                price = float(reg["value"])
            except (TypeError, ValueError):
                price = None
        param_bits = []
        size_raw = ""
        for p in o.get("params") or []:
            val = p.get("normalizedValue") or p.get("value")
            if isinstance(val, str) and val:
                pname = p.get("name", "")
                param_bits.append(f"{pname}: {val}".strip(": "))
                if (p.get("key") or "").lower() == "size" or "rozmiar" in pname.lower():
                    size_raw = val
        raw_desc = o.get("description") or ""
        desc = html.unescape(re.sub(r"<[^>]+>", " ", raw_desc))
        if param_bits:
            desc = f"{' | '.join(param_bits)} {desc}".strip()
        loc = o.get("location") or {}
        city = loc.get("cityName") or (loc.get("city") or {}).get("name") or ""
        url = o.get("url") or ""
        if url.startswith("/"):
            url = "https://www.olx.pl" + url
        out.append({
            "id": f"olx:{oid}",
            "site": "OLX",
            "title": html.unescape(o.get("title") or ""),
            "desc": desc,
            "size_raw": size_raw,
            "price": price,
            "currency": "PLN",
            "url": url,
            "where": city,
            "photo": _extract_olx_photo(o),
        })
    return out


def olx(queries):
    op = urllib.request.build_opener()
    out, seen_ids, seen_slugs = [], set(), set()
    for q in queries:
        slug = re.sub(r"\s+", "-", q.strip().lower())
        if slug in seen_slugs:
            continue
        seen_slugs.add(slug)
        url = f"https://www.olx.pl/oferty/q-{urllib.parse.quote(slug)}/?search%5Border%5D=created_at:desc"
        for it in parse_olx_html(_fetch_html(op, url)):
            if it["id"] not in seen_ids:
                seen_ids.add(it["id"])
                out.append(it)
    return out


def _normalize_vinted_size(size_title):
    s = (size_title or "").strip()
    if re.fullmatch(
        r"(?:xxs|xs|s|m|l|xl|xxl|2xl|3xl|xxxl|xs\s*[/\-]\s*s|s\s*[/\-]\s*m|m\s*[/\-]\s*l|l\s*[/\-]\s*xl)",
        s,
        re.I,
    ):
        return f"size: {s}"
    return s


def parse_vinted_html(page_html):
    """Extract productItem JSON objects from Vinted Next.js RSC stream."""
    chunks = []
    for m in re.finditer(r'self\.__next_f\.push\(\[\s*\d+\s*,\s*("(?:[^"\\]|\\.)*")\s*\]\)', page_html):
        try:
            chunks.append(json.loads(m.group(1)))
        except json.JSONDecodeError:
            continue
    rsc = "".join(chunks)
    dec = json.JSONDecoder()
    out, ids = [], set()
    for m in re.finditer(r'"productItem"\s*:\s*\{', rsc):
        obj_start = m.end() - 1
        try:
            item, _ = dec.raw_decode(rsc, obj_start)
        except json.JSONDecodeError:
            continue
        iid = item.get("id")
        if not iid or iid in ids:
            continue
        ids.add(iid)
        pr = item.get("price") or item.get("totalItemPrice")
        price = None
        try:
            if isinstance(pr, dict) and pr.get("amount") is not None:
                price = float(pr["amount"])
            elif pr is not None:
                price = float(pr)
        except (TypeError, ValueError):
            price = None
        item_url = item.get("url") or f"/items/{iid}"
        if item_url.startswith("/"):
            item_url = "https://www.vinted.pl" + item_url
        box = item.get("itemBox") if isinstance(item.get("itemBox"), dict) else {}
        box_first = str(box.get("firstLine") or "").strip()
        box_second = str(box.get("secondLine") or "").strip()
        box_label = str(box.get("accessibilityLabel") or "").strip()

        size_raw = (
            item.get("sizeTitle")
            or item.get("size_title")
            or item.get("size")
            or ""
        )
        if isinstance(size_raw, dict):
            size_raw = size_raw.get("title") or size_raw.get("name") or ""
        size_raw = str(size_raw).strip()
        if not size_raw and box_second:
            # Vinted itemBox.secondLine is typically "<size> · <condition>" (e.g. "L · Bardzo dobry", "S / 36 · Nowy")
            first_part = re.split(r"\s*[·•|]\s*", box_second, maxsplit=1)[0].strip()
            if first_part and len(first_part) <= 24:
                size_raw = first_part
        if not size_raw and box_label:
            sm = re.search(r"rozmiar\s*:\s*([^,]+)", box_label, re.I)
            if sm:
                size_raw = sm.group(1).strip()

        size_str = _normalize_vinted_size(size_raw)
        desc_parts = [
            size_str,
            box_first,
            box_second,
            box_label,
            str(item.get("brandTitle") or ""),
            str(item.get("status") or ""),
            str(item.get("description") or ""),
        ]
        photo = item.get("thumbnailUrl") or ""
        if not photo and isinstance(item.get("thumbnailUrls"), list) and item["thumbnailUrls"]:
            photo = str(item["thumbnailUrls"][0] or "")
        if not photo and isinstance(item.get("photo"), dict):
            photo = str(item["photo"].get("full_size_url") or item["photo"].get("url") or "")
        out.append({
            "id": f"vinted:{iid}",
            "site": "Vinted",
            "title": str(item.get("title") or ""),
            "desc": " ".join(p for p in desc_parts if p).strip(),
            "size_raw": size_raw,
            "price": price,
            "currency": "PLN",
            "url": item_url,
            "where": "",
            "photo": photo,
        })
    if not out:
        raise RuntimeError("Vinted SSR HTML parsed 0 productItem objects")
    return out


def vinted(queries):
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    out, seen_ids = [], set()
    for q in queries:
        url = "https://www.vinted.pl/catalog?" + urllib.parse.urlencode(
            {"search_text": q, "order": "newest_first"}
        )
        for it in parse_vinted_html(_fetch_html(op, url)):
            if it["id"] not in seen_ids:
                seen_ids.add(it["id"])
                out.append(it)
    return out


def vinted_firecrawl(queries):
    """Запасной путь: Vinted заблокировал GitHub, читаем страницу поиска через Firecrawl."""
    if not DRY_RUN and os.path.exists(FC_STATE):
        with open(FC_STATE) as f:
            last = float(f.read().strip() or 0)
        if time.time() - last < FIRECRAWL_EVERY_MIN * 60:
            print("Firecrawl: рано, пропускаю")
            return []
    out, seen_ids = [], set()
    for q in queries:
        page = "https://www.vinted.pl/catalog?" + urllib.parse.urlencode(
            {"search_text": q, "order": "newest_first"}
        )
        req = urllib.request.Request(
            "https://api.firecrawl.dev/v1/scrape",
            data=json.dumps({"url": page, "formats": ["markdown"], "onlyMainContent": True}).encode(),
            headers={"Authorization": f"Bearer {FIRECRAWL_KEY}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                md = (json.load(r).get("data") or {}).get("markdown", "")
        except urllib.error.HTTPError as e:
            body = e.read(300).decode("utf-8", "replace")
            raise RuntimeError(f"Firecrawl HTTP {e.code}: {body}") from e
        for it in parse_vinted_markdown(md):
            if it["id"] not in seen_ids:
                seen_ids.add(it["id"])
                out.append(it)
    if not DRY_RUN:
        with open(FC_STATE, "w") as f:
            f.write(str(time.time()))
    return out


def parse_vinted_markdown(md):
    matches_list = list(
        re.finditer(r"(?:https://www\.vinted\.pl)?/items/(\d+)(?:-([a-zA-Z0-9\-]+))?", md)
    )
    out, ids = [], set()
    for idx, m in enumerate(matches_list):
        iid, slug = m.group(1), m.group(2) or ""
        if iid in ids:
            continue
        ids.add(iid)
        prev_end = matches_list[idx - 1].end() if idx > 0 else 0
        next_start = matches_list[idx + 1].start() if idx + 1 < len(matches_list) else len(md)
        before = md[max(prev_end, m.start() - 250):m.start()]
        after = md[m.end():min(next_start, m.end() + 450)]
        around = f"{before} {after}"
        pm = re.search(
            r"(?<!\d)(\d{1,3}(?:[ \u00a0]\d{3})+(?:[,.]\d{1,2})?|\d+(?:[,.]\d{1,2})?)[ \u00a0]*zł",
            around,
        )
        price = (
            float(pm.group(1).replace(" ", "").replace("\u00a0", "").replace(",", "."))
            if pm else None
        )
        title = slug.replace("-", " ") if slug else f"Vinted #{iid}"
        full_url = f"https://www.vinted.pl/items/{iid}" + (f"-{slug}" if slug else "")
        img_m = re.search(r"https://images\d*\.vinted\.net/[^\s)\"']+", around)
        out.append({
            "id": f"vinted:{iid}",
            "site": "Vinted",
            "title": title,
            "desc": around[:350],
            "size_raw": "",
            "price": price,
            "currency": "PLN",
            "url": full_url,
            "where": "",
            "photo": img_m.group(0) if img_m else "",
        })
    return out


def vinted_any(queries):
    try:
        return vinted(queries)
    except Exception as e:
        if not FIRECRAWL_KEY:
            raise
        print(f"Vinted напрямую не отвечает ({e}), пробую Firecrawl", file=sys.stderr)
        return vinted_firecrawl(queries)


def parse_kufar_ads(ads):
    out, ids = [], set()
    for a in ads or []:
        aid = a.get("ad_id")
        if not aid or aid in ids:
            continue
        ids.add(aid)
        price = None
        raw_p = a.get("price_byn")
        if raw_p is not None:
            try:
                val = int(str(raw_p).strip())
                if val > 0:
                    price = val / 100.0
            except (TypeError, ValueError):
                price = None
        city = ""
        size_raw = ""
        param_bits = []
        for p in a.get("ad_parameters") or []:
            key = str(p.get("p") or "")
            label = str(p.get("pl") or "")
            vl = p.get("vl")
            if isinstance(vl, list):
                val_str = ", ".join(str(x) for x in vl if x)
            elif vl is not None:
                val_str = str(vl)
            else:
                val_str = ""
            if not val_str:
                continue
            if key == "region" and not city:
                city = val_str
            elif key in ("men_clothes_size", "women_clothes_size", "size", "clothes_size"):
                size_raw = val_str
            if key in ("category", "men_clothes_type", "women_clothes_type", "men_clothes_size", "women_clothes_size", "condition"):
                param_bits.append(f"{label}: {val_str}".strip(": "))
        desc_parts = [
            " | ".join(param_bits),
            str(a.get("body_short") or ""),
            str(a.get("body") or ""),
        ]
        photo = ""
        imgs = a.get("images") or []
        if imgs and isinstance(imgs[0], dict) and imgs[0].get("path"):
            photo = f"https://rms.kufar.by/v1/gallery/{imgs[0]['path']}"
        url = a.get("ad_link") or f"https://www.kufar.by/item/{aid}"
        out.append({
            "id": f"kufar:{aid}",
            "site": "Kufar",
            "title": str(a.get("subject") or ""),
            "desc": " ".join(x for x in desc_parts if x).strip(),
            "size_raw": size_raw,
            "price": price,
            "currency": "BYN",
            "url": url,
            "where": city,
            "photo": photo,
        })
    return out


def kufar(queries):
    out, seen_ids, seen_q = [], set(), set()
    for q in queries:
        qn = q.strip().lower()
        if qn in seen_q:
            continue
        seen_q.add(qn)
        url = "https://api.kufar.by/search-api/v2/search/rendered-paginated?" + urllib.parse.urlencode(
            {"query": q, "lang": "ru", "size": 50, "sort": "lst.d"}
        )
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=25) as r:
            data = json.load(r)
        for it in parse_kufar_ads(data.get("ads") or []):
            if it["id"] not in seen_ids:
                seen_ids.add(it["id"])
                out.append(it)
    return out


def _tg_post(method, data, content_type=None, retries=3):
    if not TOKEN or not CHAT_ID:
        raise RuntimeError("TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID must be set")
    headers = {"Content-Type": content_type} if content_type else {}
    last_err = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(
                f"https://api.telegram.org/bot{TOKEN}/{method}", data=data, headers=headers
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                resp = json.load(r)
                if not resp.get("ok"):
                    raise RuntimeError(f"Telegram API error: {resp}")
                return resp
        except urllib.error.HTTPError as e:
            body = e.read(500).decode("utf-8", "replace")
            if e.code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(2 * attempt)
                last_err = RuntimeError(f"Telegram HTTP {e.code}: {body}")
                continue
            raise RuntimeError(f"Telegram HTTP {e.code}: {body}") from e
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            last_err = e
            if attempt < retries:
                time.sleep(2 * attempt)
                continue
            raise
    if last_err:
        raise last_err


def send(text, retries=3):
    if DRY_RUN:
        print("[DRY_RUN] Telegram message:\n" + text + "\n---")
        return
    data = urllib.parse.urlencode(
        {"chat_id": CHAT_ID, "text": text, "disable_web_page_preview": "false"}
    ).encode()
    _tg_post("sendMessage", data, retries=retries)


def _download_jpeg(photo_url):
    req = urllib.request.Request(photo_url, headers={"User-Agent": UA, "Accept": "image/*,*/*;q=0.8"})
    with urllib.request.urlopen(req, timeout=25) as r:
        raw = r.read()
    try:
        from PIL import Image
        with Image.open(io.BytesIO(raw)) as im:
            if im.format != "JPEG":
                buf = io.BytesIO()
                im.convert("RGB").save(buf, format="JPEG", quality=88)
                return buf.getvalue(), "photo.jpg", "image/jpeg"
    except Exception:
        pass
    return raw, "photo.jpg", "image/jpeg"


def _build_multipart(fields, file_field, filename, file_bytes, mime):
    boundary = f"----dsh{uuid.uuid4().hex}"
    parts = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{k}"\r\n\r\n'
            f"{v}\r\n".encode("utf-8")
        )
    parts.append(
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"\r\n'
        f"Content-Type: {mime}\r\n\r\n".encode("utf-8")
        + file_bytes
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def send_photo(photo_url, caption, retries=3):
    if DRY_RUN:
        print(f"[DRY_RUN] Telegram photo ({photo_url}):\n{caption}\n---")
        return
    caption = caption[:1020]
    try:
        img_bytes, fname, mime = _download_jpeg(photo_url)
        body, ctype = _build_multipart(
            {"chat_id": CHAT_ID, "caption": caption}, "photo", fname, img_bytes, mime
        )
        _tg_post("sendPhoto", body, content_type=ctype, retries=retries)
    except Exception as e:
        print(f"sendPhoto failed ({e}), falling back to text", file=sys.stderr)
        send(caption, retries=retries)


def _format_price(it):
    price = it.get("price")
    if not price:
        return "цена не указана"
    cur = (it.get("currency") or "PLN").upper()
    if cur == "BYN":
        return f"{price:.0f} BYN"
    byn = round(price * get_pln_to_byn_rate())
    return f"{price:.0f} zł (~{byn} BYN)"


def _format_card(it, m):
    price = _format_price(it)
    return (
        f"{m['icon']} [{m['tag']}] {it['site']}: {it['title']}\n"
        f"{price} · {m['meta']}"
        f"{' · ' + it['where'] if it['where'] else ''}\n"
        f"{it['url']}"
    )


def send_item(it, m):
    caption = _format_card(it, m)
    photo = (it.get("photo") or "").strip()
    if photo:
        send_photo(photo, caption)
    else:
        send(caption)


WATCHERS = [
    {
        "name": "osprey",
        "title": "Osprey Aether 70+ л (L/XL)",
        "queries": OSPREY_QUERIES,
        "matcher": lambda it: matches_osprey(it["title"], it["desc"], it["price"], it.get("currency", "PLN")),
    },
    {
        "name": "xbionic",
        "title": "X-Bionic термобельё (не S, муж./унисекс, до 400 zł)",
        "queries": XBIONIC_QUERIES,
        "matcher": lambda it: matches_xbionic(
            it["title"], it["desc"], it["price"], it.get("size_raw", ""), it.get("currency", "PLN")
        ),
    },
]

SITES = (
    ("OLX", olx),
    ("Vinted", vinted_any),
    ("Kufar", kufar),
)


def main():
    if os.path.exists(SEEN_FILE):
        with open(SEEN_FILE) as f:
            seen = set(json.load(f))
    else:
        seen = set()
    if seen and "_init:osprey" not in seen and any(x.startswith(("olx:", "vinted:")) for x in seen):
        seen.add("_init:osprey")

    active_watchers = [w for w in WATCHERS if not ONLY_WATCHER or w["name"] == ONLY_WATCHER]
    active_sites = [(name, fn) for name, fn in SITES if not ONLY_SITE or name.lower() == ONLY_SITE]

    total_checked = 0
    total_sent = 0
    errors = []
    summary_parts = []
    all_matched = []
    newly_inited = []

    for w in active_watchers:
        init_key = f"_init:{w['name']}"
        w_first_run = init_key not in seen
        w_items = []
        per_site = {}
        for site_name, fn in active_sites:
            try:
                fetched = fn(w["queries"])
                per_site[site_name] = len(fetched)
                w_items += fetched
            except Exception as e:
                per_site[site_name] = 0
                errors.append(f"{w['name']}/{site_name}: {e}")
                print(f"{w['name']}/{site_name} failed: {e}", file=sys.stderr)

        total_checked += len(w_items)
        w_matched = []
        for it in w_items:
            is_new = it["id"] not in seen
            if not is_new and not SEND_EXISTING:
                continue
            m = w["matcher"](it)
            if m:
                w_matched.append((it, m))
                all_matched.append((w["name"], it, m))
            if m and not w_first_run and not SEND_EXISTING and not DRY_RUN:
                send_item(it, m)
                total_sent += 1
                time.sleep(1.2)
            seen.add(it["id"])

        if w_first_run and w_items:
            seen.add(init_key)
            newly_inited.append((w, per_site, len(w_matched)))
        summary_parts.append(f"{w['name']}:{per_site} match={len(w_matched)}")

    if DRY_RUN:
        print(f"[DRY_RUN] rate=1 PLN ~ {get_pln_to_byn_rate():.4f} BYN | {' | '.join(summary_parts)} | errors={errors}")
        for wname, it, m in all_matched:
            pr = _format_price(it)
            where = f" | {it['where']}" if it["where"] else ""
            ph = "photo=yes" if it.get("photo") else "photo=no"
            print(f"  MATCH [{wname}/{it['site']}] {it['title']} | {pr} | {m['meta']}{where} | {ph} | {it['url']}")
        if errors and total_checked == 0:
            sys.exit(1)
        return

    if SEND_EXISTING:
        if not all_matched:
            send("📋 Подходящих объявлений сейчас не найдено.")
        else:
            for _, it, m in all_matched:
                send_item(it, m)
                total_sent += 1
                time.sleep(1.2)
    elif newly_inited:
        lines = ["✅ Запущен мониторинг:"]
        for w, ps, mc in newly_inited:
            lines.append(
                f"• {w['title']} — OLX: {ps.get('OLX', 0)}, Vinted: {ps.get('Vinted', 0)}, Kufar: {ps.get('Kufar', 0)} (подходят: {mc})"
            )
        lines.append("Дальше буду присылать только новые объявления с фото.")
        if errors:
            lines.append(f"⚠️ Ошибки: {'; '.join(errors)}")
        send("\n".join(lines))

    with open(SEEN_FILE, "w") as f:
        json.dump(sorted(seen), f, indent=2)
    print(f"checked {total_checked} ({'; '.join(summary_parts)}), sent {total_sent}, errors {errors}")
    if errors and total_checked == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
