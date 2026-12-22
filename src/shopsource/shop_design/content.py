"""Words, categories and pages of a storefront, worked out from a shop profile.

Everything the visitor reads is English; the labels shown to the operator live in the UI.
Nothing here claims reviews, sales counts or discounts the shop does not have.
"""
from __future__ import annotations

import re
from html import escape

from ..design_presets import PRESETS

# preset: heading font, body font, corner radius, hero layout, product card style.  Shopify font handles.
LOOKS = {
    "clean_modern": ("instrument_sans_n6", "instrument_sans_n4", 10, "mosaic"),
    "warm_home": ("fraunces_n6", "nunito_sans_n4", 18, "editorial"),
    "rugged_workshop": ("barlow_condensed_n7", "barlow_n4", 2, "banner"),
    "fresh_outdoor": ("bitter_n7", "figtree_n4", 8, "editorial"),
    "playful_pet": ("quicksand_n7", "nunito_n4", 26, "mosaic"),
    "spa_minimal": ("cormorant_n6", "jost_n4", 0, "banner"),
    "focus_office": ("archivo_n7", "archivo_n4", 4, "mosaic"),
    "craft_studio": ("playfair_display_n7", "work_sans_n4", 14, "editorial"),
}
LAYOUTS = {"mosaic": "글 옆에 상품 칸 네 개", "editorial": "큰 그림 하나와 작은 칸 두 개", "banner": "화면을 꽉 채우는 큰 배너"}

# niche: hero headline, one line on why the shop exists
_NICHE = {
    "car": ("A cleaner ride, every day", "Loose bags, chargers and groceries roll around in most cars. We pick simple organizers that keep them in place."),
    "garage": ("Get your garage floor back", "A garage should fit more than boxes. We pick wall, ceiling and bench storage that earns its space."),
    "bathroom": ("A calmer bathroom starts here", "Small bathrooms fill up fast. We pick storage that clears the counter without a remodel."),
    "kitchen": ("A kitchen where everything has a place", "Cooking is easier when you can find the lid. We pick kitchen storage that makes everyday cooking simpler."),
    "coffee": ("Your favorite cafe is now at home", "Good mornings start with a tidy coffee corner. We pick brewing tools and storage that make it a pleasure."),
    "laundry": ("Laundry day, made lighter", "Nobody loves laundry, but a better setup helps. We pick sorters, racks and shelves that save steps."),
    "closet": ("Open your closet and breathe", "Most closets have more room than they show. We pick organizers that help you see and use all of it."),
    "desk": ("Clear desk, clear head", "Cables and papers get in the way of good work. We pick desk gear that keeps your space ready."),
    "dog": ("Good days for good dogs", "Dogs make life better and a little messier. We pick everyday gear that is easy to use and easy to clean."),
    "cat": ("Built for naps, climbs and scratches", "Cats know what they like. We pick places to climb, scratch and sleep that also look right in your home."),
    "garden": ("Grow more, carry less", "A good garden needs good helpers. We pick beds, tools and storage that make yard work easier."),
    "plants": ("Make room for more green", "Plants look best when they have a proper spot. We pick stands, pots and hangers for real homes."),
    "camping": ("Pack once, camp happy", "The best trips start with a kit you can find in the dark. We pick camp gear that packs small and works hard."),
    "beach": ("Less hauling, more beach", "Sand gets everywhere. We pick bags, mats and shade that make beach days simple."),
    "travel": ("Pack lighter, travel easier", "A tidy bag makes a better trip. We pick travel organizers that save space and time."),
    "fitness": ("A home gym that puts itself away", "Working out at home is easier when gear has a home too. We pick racks, mats and bags that keep it ready."),
    "craft": ("More making, less searching", "Creative time is short. We pick craft storage that keeps supplies in sight and within reach."),
    "party": ("Set the table, start the party", "Hosting should be fun. We pick party pieces that look great and go up quickly."),
    "grill": ("Everything ready before the fire is", "Great cookouts run on good prep. We pick grill gear that keeps tools close and cleanup short."),
    "patio": ("Make the outside your favorite room", "A patio is a living room with better light. We pick covers, storage and lighting that last through the season."),
    "entryway": ("Come home to calm", "Shoes, keys and mail pile up at the door. We pick entryway pieces that give each one a spot."),
    "bedroom": ("Rest comes easier here", "A good bedroom is simple and soft. We pick comfort pieces that make winding down easy."),
    "reading": ("A better place to read", "A good book deserves a good seat. We pick stands, shelves and nooks for people who love reading."),
    "cleaning": ("Clean up in half the steps", "The right tool in the right place makes chores shorter. We pick cleaning gear that stores neatly."),
}
_DEFAULT = ("Everyday {things}, made simpler", "We look for useful things for the home and describe them plainly.")

# First match wins, so specific words come first.
_ICONS = (
    (r"shower|toilet", "shower"), (r"towel|drying rack|clothesline|squeegee", "dry"), (r"sink|dish", "countertops"),
    (r"dog|cat|pet|litter|scratch", "pets"), (r"coffee|mug|espresso|kettle|pour over|portafilter|milk", "local_cafe"),
    (r"trunk|car |cargo|suv|truck|seat back|backseat|console|visor|glove box|headrest|treadmill", "directions_car"),
    (r"bike|helmet", "pedal_bike"), (r"ball|sports|ski", "sports_basketball"), (r"grill|bbq|griddle|smoker|butcher|shredder", "outdoor_grill"),
    (r"dumbbell|kettlebell|weight (plate|rack)|gym|exercise|resistance", "fitness_center"), (r"yoga|foam roller|stretch", "self_improvement"),
    (r"tent|camp|sleeping bag|hammock", "camping"), (r"beach|sand|pool|umbrella table", "beach_access"), (r"umbrella|canopy", "umbrella"),
    (r"luggage|packing|travel|carry on|underseat|passport|weekender|duffel", "luggage"), (r"backpack|bag|tote|purse|handbag", "backpack"),
    (r"hose|watering|mister|water", "water_drop"), (r"seed|propagation|terrarium|cloche", "psychiatry"),
    (r"plant(?!ation)|planter|pot\b|pots\b|saucer|trellis|tomato", "potted_plant"), (r"garden|bird|yard", "yard"),
    (r"knife|utensil|spice|pan\b|lid|cookware|bowl|food", "restaurant"), (r"pantry|kitchen|can rack|lazy susan", "kitchen"),
    (r"bed|pillow|blanket|sheet|duvet|mattress|cushion", "bed"), (r"curtain", "curtains"), (r"mask|sleep", "bedtime"),
    (r"hanger|closet|garment|coat|tie rack|hook", "checkroom"), (r"shoe|boot", "steps"), (r"key\b", "key"),
    (r"mat\b|rug|door", "door_front"), (r"laptop", "laptop_mac"), (r"printer", "print"), (r"arm\b|arms\b|riser|desk", "desk"), (r"monitor|laptop|desk", "desktop_windows"), (r"cable|cord", "cable"),
    (r"paper|file|mail|document|notebook", "description"), (r"book|reading", "menu_book"), (r"vinyl|record", "album"), (r"puzzle", "extension"),
    (r"yarn|knit|sewing|thread|crochet|scissor", "content_cut"), (r"jewelry|bead|necklace|earring", "diamond"), (r"art|paint|marker|craft|sticker", "palette"),
    (r"balloon|party|backdrop|banner|photo booth", "celebration"), (r"cake|dessert|cupcake", "cake"), (r"gift|ribbon|wrap", "redeem"),
    (r"cocktail|drink|beverage|bar\b|cooler", "local_bar"), (r"light|lantern|lamp", "lightbulb"), (r"trash|recycling", "delete"),
    (r"window|blind", "window"), (r"laundry|hamper|washer", "local_laundry_service"), (r"iron", "iron"),
    (r"mop|broom|clean|duster|lint|brush|dustpan", "cleaning_services"), (r"tool|wrench|socket|screw|pegboard|hardware|workbench", "handyman"),
    (r"chair|bench|stool", "chair"), (r"table", "table_restaurant"), (r"cart", "trolley"), (r"shelf|shelv|rack|bookends", "shelves"),
    (r"box|bin|storage|container|canister|basket|organizer|crate", "inventory_2"),
)
_TRAILING = ("heavy duty", "wall mounted", "wall mount", "outdoor", "indoor", "waterproof", "stovetop", "furniture", "closet", "garage",
             "entryway", "wall", "bulk", "under desk", "for car", "for wall", "for reading", "set of 2")
_SAME = {"storage", "shelving", "flooring", "decor", "clothesline", "company"}
SHIPPING = {"free_over": 50, "handling": "1-3", "delivery": "5-10", "returns": 30, "return_payer": "customer", "reply": "1 business day"}


def icon_for(words: str, used: set[str] = frozenset()) -> str:
    """The best picture for the words; another fitting one when ``used`` already holds it."""
    fitting = [icon for pattern, icon in _ICONS if re.search(r"\b(?:" + pattern + ")", words.lower() + " ")]
    return next((icon for icon in fitting if icon not in used), fitting[0] if fitting else "category")


def _plural(word: str) -> str:
    if word in _SAME or word.endswith("s") and not word.endswith("ss"):
        return word
    if word.endswith("shelf"):
        return word[:-1] + "ves"
    if re.search(r"(ss|x|ch|sh)$", word):
        return word + "es"
    if re.search(r"[^aeiou]y$", word):
        return word[:-1] + "ies"
    return word + "s"


def category_from(keyword: str) -> dict:
    """A menu category from a search phrase: "garage hooks heavy duty" becomes "Heavy Duty Garage Hooks"."""
    text = " ".join(str(keyword).lower().split())
    front = ""
    for tail in _TRAILING:
        if text.endswith(" " + tail) and len(text.split()) - len(tail.split()) >= 2:
            text = text[: -len(tail) - 1]
            front = "" if tail.startswith(("for ", "under ", "set ")) else tail + " "
            break
    head, joint, rest = re.match(r"(.+?)(\s(?:for|with|to|of)\s.*)?$", text).group(1), "", ""
    if len(head) < len(text):
        joint = text[len(head):]
    words = head.split()
    phrase = " ".join(words[-2:])
    words[-1] = _plural(words[-1])
    title = (front + " ".join(words) + joint).title().replace(" For ", " for ").replace(" With ", " with ").replace(" To ", " to ").replace(
        " And ", " and ").replace(" The ", " the ").replace("Suv", "SUV").replace("Bbq", "BBQ").replace(" Of ", " of ")
    return {"title": title[:1].upper() + title[1:], "handle": re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-"), "phrase": phrase, "icon": icon_for(text)}


def _keywords(profile: dict) -> list[str]:
    recipes = (profile.get("sourcing") or {}).get("recipes") or []
    found = [str(row.get("keyword") or "") for row in recipes if isinstance(row, dict)] or [str(word) for word in profile.get("include_keywords") or []]
    return [word for word in dict.fromkeys(item.strip() for item in found) if len(word.split()) >= 2] or [str(profile.get("category") or "home goods")]


def _joined(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def draft(profile: dict) -> dict:
    """A complete first design.  The operator changes what they like; nothing is left blank."""
    preset = profile.get("design_preset") if profile.get("design_preset") in PRESETS else "clean_modern"
    categories, seen = [], set()
    for word in _keywords(profile):
        row = category_from(word)
        if row["handle"] not in seen and len(categories) < 6:
            seen.add(row["handle"])
            row["icon"] = icon_for(word, {item["icon"] for item in categories})
            categories.append(row)
    name = str(profile.get("store_name") or "My Shop")
    things = re.sub(r"[^a-z ]", "", str(profile.get("category") or "goods").replace("_", " ").lower()).strip() or "goods"
    title, story = _NICHE.get(profile.get("niche_key"), _DEFAULT)
    lower = [row["title"].lower() for row in categories]
    return {
        "name": name, "preset": preset, "layout": LOOKS[preset][3], "colors": dict(PRESETS[preset]["colors"]),
        "hero_title": title.format(things=things), "hero_text": f"{_joined(lower[:3])}, picked for everyday use.".capitalize(),
        "hero_button": "Shop all", "story_title": f"Why {name}", "story": story, "categories": categories,
        "email": "", "business": "", "address": "", **SHIPPING,
    }


_LIMITS = {"name": 60, "hero_title": 80, "hero_text": 180, "hero_button": 24, "story_title": 60, "story": 500, "email": 120,
           "business": 80, "address": 200, "reply": 40}


def clean(design: dict, base: dict) -> dict:
    """Keep only known fields in a safe shape; anything missing comes from ``base``."""
    result = dict(base)
    for key, limit in _LIMITS.items():
        if key in design:
            value = re.sub(r"[<>{}]", "", " ".join(str(design[key] or "").split()))[:limit]
            result[key] = value or ("" if key in {"email", "business", "address"} else base[key])
    if result["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", result["email"]):
        raise ValueError("이메일 주소를 다시 확인해 주세요.")
    if design.get("preset") in PRESETS:
        result["preset"] = design["preset"]
    if design.get("layout") in LAYOUTS:
        result["layout"] = design["layout"]
    colors = design.get("colors") or {}
    result["colors"] = {key: str(colors.get(key) if re.fullmatch(r"#[0-9A-Fa-f]{6}", str(colors.get(key) or "")) else base["colors"][key]).upper()
                        for key in ("primary", "secondary", "accent")}
    for key in ("handling", "delivery"):
        if key in design:
            value = str(design[key] or "").replace(" ", "").replace("~", "-")
            if not re.fullmatch(r"\d{1,2}(-\d{1,2})?", value):
                raise ValueError("걸리는 날은 3 또는 1-3처럼 적어 주세요.")
            result[key] = value
    for key, low, high in (("free_over", 0, 10_000), ("returns", 0, 365)):
        if key in design:
            result[key] = max(low, min(high, int(float(design[key] or 0))))
    if design.get("return_payer") in {"customer", "shop"}:
        result["return_payer"] = design["return_payer"]
    if design.get("categories"):
        rows, handles = [], set()
        for row in design["categories"][:8]:
            title = re.sub(r"[<>{}]", "", " ".join(str(row.get("title") or "").split()))[:50]
            made = category_from(row.get("phrase") or title) if title else None
            handle = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
            if made and handle and handle not in handles:
                handles.add(handle)
                rows.append({**made, "icon": icon_for(title, {item["icon"] for item in rows}), "title": title, "handle": handle, "phrase": " ".join(str(row.get("phrase") or made["phrase"]).lower().split())[:50]})
        result["categories"] = rows or base["categories"]
    return result


# ---- promises, questions and pages ---------------------------------------------------------------------------

def promises(design: dict) -> list[dict]:
    rows = [{"icon": "local_shipping", "title": f"Free shipping over ${design['free_over']}" if design["free_over"] else "Free shipping",
             "text": f"Ships in {design['handling']} business days"}]
    if design["returns"]:
        rows.append({"icon": "assignment_return", "title": f"{design['returns']}-day returns", "text": "Simple steps, clear answers"})
    return [*rows, {"icon": "lock", "title": "Secure checkout", "text": "Payments handled by Shopify"},
            {"icon": "support_agent", "title": "Real help", "text": f"We reply within {design['reply']}"}]


def questions(design: dict) -> list[dict]:
    low = [int(value) for value in re.findall(r"\d+", design["handling"])]
    far = [int(value) for value in re.findall(r"\d+", design["delivery"])]
    total = f"{low[0] + far[0]} to {low[-1] + far[-1]}"
    free = f"Shipping is free on orders over ${design['free_over']}. For smaller orders, the cost is shown at checkout before you pay." if design["free_over"] else \
        "Shipping is free on every order within the United States."
    back = ("We cover return shipping." if design["return_payer"] == "shop" else
            "Return shipping is paid by the customer, unless the item arrived damaged or was not what you ordered.")
    returns = f"Yes. Contact us within {design['returns']} days of delivery. Items should be unused and in their original packaging. {back}" if design["returns"] else \
        "We accept returns only when an item arrives damaged or is not what you ordered."
    return [
        {"q": "How long does delivery take?", "a": f"We prepare orders in {design['handling']} business days and delivery takes {design['delivery']} business days after that, so most orders arrive in {total} business days."},
        {"q": "How much is shipping?", "a": free},
        {"q": "Can I return an item?", "a": returns},
        {"q": "What if my order arrives damaged?", "a": "Send us a photo within 7 days of delivery and we will send a replacement or a full refund."},
        {"q": "How do I contact you?", "a": f"Use our contact page{' or write to ' + design['email'] if design['email'] else ''}. We reply within {design['reply']}."},
    ]


def _paragraphs(*lines: str) -> str:
    return "".join(f"<p>{escape(line)}</p>" for line in lines if line)


def pages(design: dict) -> list[dict]:
    """Pages every shop needs; ``template`` picks the matching theme template."""
    asked, name = questions(design), design["name"]
    contact = f"Questions? Write to {design['email']}." if design["email"] else "Questions? Use our contact page."
    seller = ", ".join(part for part in (design["business"], design["address"]) if part)
    faq = "".join(f"<h2>{escape(row['q'])}</h2><p>{escape(row['a'])}</p>" for row in asked)
    return [
        {"handle": "about-us", "title": "About us", "template": "", "body": _paragraphs(
            design["story"], f"{name} is an online shop for people in the United States who want {_joined([row['title'].lower() for row in design['categories'][:3]])} that simply work.",
            "We compare many options, leave out the ones with unclear details, and describe the rest plainly.", contact)},
        {"handle": "contact", "title": "Contact us", "template": "contact", "body": _paragraphs(
            f"Send us a message and we will reply within {design['reply']}.", f"Operated by {seller}." if seller else "")},
        {"handle": "faq", "title": "FAQ", "template": "", "body": faq},
        {"handle": "shipping-info", "title": "Shipping info", "template": "", "body": _paragraphs(asked[0]["a"], asked[1]["a"], "We ship to addresses in the United States.",
            "You will get an email with a tracking link when your order ships. If we cannot ship in time, we will tell you and you can choose to wait or get a full refund.", contact)},
        {"handle": "returns", "title": "Returns and refunds", "template": "", "body": _paragraphs(asked[2]["a"], asked[3]["a"],
            "Once we receive and check the item, we refund your original payment method within 10 business days.", contact)},
    ]
