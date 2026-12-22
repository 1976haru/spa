"""US niche catalogue used to create many shop profiles at once.

Each niche holds five focused angles, and one angle becomes one shop.  Titles are
working names only: trademark and domain checks remain the operator's job.
"""
from __future__ import annotations

import json
import re

from .db import connect, init_db
from .design_presets import PRESETS, apply_preset

# key: (Korean label, English category, design preset, (min, max) source price, angles)
# angle: (working title, Korean label, search keywords)
NICHES = {
    "car": ("자동차 정리", "Car Interior Organization", "rugged_workshop", (25, 100), (
        ("Trunk Order", "트렁크 정리", "trunk organizer|cargo organizer|collapsible trunk storage|trunk cargo net|suv trunk organizer"),
        ("Backseat Ready", "뒷좌석 정리", "backseat organizer|car seat back organizer|kick mat organizer|headrest hook|car tray table"),
        ("Console Neat", "앞좌석 수납", "center console organizer|car seat gap filler|cup holder expander|sun visor organizer|glove box organizer"),
        ("Road Trip Kit", "장거리 여행", "car travel organizer|car trash can|car cooler bag|car travel pillow|car blanket"),
        ("Truck Bed Works", "트럭 적재함", "truck bed organizer|truck bed cargo bar|truck tool bag|truck seat organizer|ratchet strap organizer"))),
    "garage": ("차고 정리", "Garage Organization", "rugged_workshop", (30, 120), (
        ("Garage Wall Works", "벽 수납", "garage wall organizer|slatwall hooks|garage wall shelving|pegboard organizer|garage hooks heavy duty"),
        ("Tool Order", "공구 정리", "tool organizer|power tool organizer wall mount|wrench organizer|magnetic tool holder|socket organizer"),
        ("Overhead Space", "천장 수납", "overhead garage storage|ceiling storage rack|garage ceiling hoist|bike ceiling mount|ladder storage hooks"),
        ("Bike and Ball Rack", "운동용품 거치", "bike rack garage|sports equipment organizer|ball storage rack|helmet rack|ski rack garage"),
        ("Small Parts Bench", "작은 부품", "small parts organizer|screw organizer|hardware storage cabinet|workbench organizer|stackable storage bins"))),
    "bathroom": ("욕실 정리", "Bathroom Organization", "spa_minimal", (25, 90), (
        ("Shower Shelf Co", "샤워 선반", "shower caddy|corner shower shelf|shower organizer|adhesive shower shelves|tension pole shower caddy"),
        ("Under Sink Order", "세면대 아래", "under sink organizer|pull out cabinet organizer|bathroom cabinet organizer|sliding under sink shelf|two tier under sink"),
        ("Counter Calm", "세면대 위", "bathroom counter organizer|makeup organizer|skincare organizer|vanity tray|toothbrush holder"),
        ("Towel Place", "수건 걸이", "towel rack|towel ladder|wall mounted towel rack|over door towel rack|towel storage shelf"),
        ("Over Toilet Space", "변기 위 공간", "over the toilet storage|bathroom shelf|narrow bathroom cabinet|toilet paper stand|bathroom floor cabinet"))),
    "kitchen": ("주방 정리", "Kitchen Organization", "warm_home", (25, 90), (
        ("Pantry Lines", "팬트리", "pantry organizer|can rack organizer|pantry storage containers|lazy susan organizer|pantry door organizer"),
        ("Drawer Divide", "서랍", "kitchen drawer organizer|utensil organizer|bamboo drawer dividers|knife drawer organizer|spice drawer organizer"),
        ("Pot and Lid Rack", "냄비와 뚜껑", "pot rack organizer|pan organizer rack|pot lid organizer|expandable pan rack|hanging pot rack"),
        ("Dry by the Sink", "싱크대 주변", "dish drying rack|over the sink dish rack|sink caddy|roll up drying rack|kitchen sink organizer"),
        ("Spice Shelf", "양념 정리", "spice rack|spice organizer|wall mount spice rack|magnetic spice rack|revolving spice rack"))),
    "coffee": ("커피 코너", "Coffee Bar", "warm_home", (25, 100), (
        ("Pour Over Corner", "핸드드립", "pour over coffee maker|coffee dripper set|gooseneck kettle stovetop|coffee filter holder|coffee server"),
        ("Mug Wall", "머그 거치", "mug rack|mug tree|wall mounted mug rack|coffee mug holder|mug organizer"),
        ("Bean Keeper", "원두 보관", "coffee canister|airtight coffee container|coffee bean storage|manual coffee grinder|coffee scoop"),
        ("Coffee Station", "커피 선반", "coffee bar organizer|coffee station organizer|coffee pod holder|coffee syrup rack|coffee bar shelf"),
        ("Espresso Bench", "에스프레소 도구", "espresso knock box|espresso tamper station|portafilter holder|milk frothing pitcher|espresso tool organizer"))),
    "laundry": ("세탁실", "Laundry Room", "spa_minimal", (25, 100), (
        ("Laundry Sort", "빨래 분류", "laundry sorter|laundry hamper with lid|rolling laundry cart|3 section laundry basket|collapsible laundry basket"),
        ("Drying Day", "건조대", "clothes drying rack|wall mounted drying rack|retractable clothesline|foldable drying rack|sweater drying rack"),
        ("Iron and Hang", "다림질", "ironing board|wall mounted ironing board|ironing board cover|garment rack|tabletop ironing board"),
        ("Between Machines", "세탁기 틈새", "laundry room organizer|slim rolling cart|over washer shelf|laundry room shelf|laundry detergent organizer"),
        ("Closet Care", "옷 관리", "garment bag|cedar blocks closet|hanging closet organizer|vacuum storage bags|shoe bag organizer"))),
    "closet": ("옷장 정리", "Closet Organization", "clean_modern", (25, 100), (
        ("Shoe Shelf", "신발", "shoe rack|shoe organizer|over door shoe organizer|stackable shoe boxes|entryway shoe rack"),
        ("Hang More", "옷걸이", "velvet hangers|space saving hangers|pants hangers|closet hanging organizer|tie rack"),
        ("Handbag Shelf", "가방", "purse organizer closet|handbag organizer|bag hanger closet|purse storage|clear purse organizer"),
        ("Under Bed Space", "침대 밑", "under bed storage|under bed shoe organizer|under bed storage with wheels|under bed drawer|blanket storage bag"),
        ("Jewelry Drawer", "액세서리", "jewelry organizer|jewelry box|earring organizer|necklace holder|jewelry drawer organizer"))),
    "desk": ("책상 정리", "Desk Organization", "focus_office", (25, 110), (
        ("Monitor Height", "모니터 받침", "monitor stand riser|dual monitor stand|monitor arm|laptop stand|desk shelf"),
        ("Cable Quiet", "케이블", "cable management box|cable management tray under desk|cable organizer box|cord organizer|desk cable clips"),
        ("Paper Order", "서류", "desk file organizer|paper tray organizer|file holder|mail organizer|wall file organizer"),
        ("Desk Surface", "책상 위", "desk organizer|desk drawer organizer|pen holder|leather desk mat|desk pad"),
        ("Foot and Back", "자세 보조", "under desk footrest|office chair seat cushion|lumbar support pillow|wrist rest|ergonomic footrest"))),
    "dog": ("강아지", "Dog Supplies", "playful_pet", (25, 100), (
        ("Dog Feeding Spot", "밥그릇", "elevated dog bowls|slow feeder dog bowl|dog food storage container|dog bowl stand|dog food mat"),
        ("Dog Walk Kit", "산책", "dog harness|hands free dog leash|dog walking bag|dog leash holder|reflective dog leash"),
        ("Dog Rest", "침대", "dog bed|orthopedic dog bed|dog blanket|waterproof dog bed cover|elevated dog bed"),
        ("Dog on the Road", "차량 이동", "dog car seat cover|dog hammock for car|dog travel bag|dog car barrier|dog ramp for car"),
        ("Dog Play Yard", "놀이", "dog agility set|dog toy box|dog snuffle mat|dog playpen|dog puzzle toy"))),
    "cat": ("고양이", "Cat Supplies", "playful_pet", (25, 110), (
        ("Cat Wall", "벽 놀이대", "cat wall shelves|cat window perch|cat hammock wall|cat bridge|cat climbing shelf"),
        ("Scratch Post Co", "스크래처", "cat scratching post|cat scratcher|cat tree|cardboard cat scratcher|sisal scratching post"),
        ("Litter Corner", "화장실", "cat litter box enclosure|litter mat|litter box furniture|litter scoop holder|hidden litter box"),
        ("Cat Nap", "침대", "cat bed|cat cave bed|cat tunnel|cat window bed|cat blanket"),
        ("Cat Mealtime", "식기", "elevated cat bowls|cat food mat|cat slow feeder|ceramic cat bowl|cat food storage"))),
    "garden": ("정원", "Garden Tools and Storage", "fresh_outdoor", (25, 110), (
        ("Raised Bed Yard", "텃밭 상자", "raised garden bed|galvanized planter box|elevated planter|garden bed kit|planter box outdoor"),
        ("Garden Tool Caddy", "도구", "garden tool organizer|garden tool set|garden tool bag|garden kneeler|garden cart"),
        ("Hose Home", "호스", "garden hose holder|hose reel wall mount|hose storage pot|hose guide|garden hose stand"),
        ("Trellis Line", "지지대", "garden trellis|tomato cage|plant support stakes|arch trellis|pea trellis"),
        ("Seed Start", "모종", "seed starter tray|seedling tray|plant propagation station|plant labels|potting tray"))),
    "plants": ("실내 식물", "Indoor Plant Decor", "warm_home", (25, 100), (
        ("Plant Stand Studio", "화분 받침대", "indoor plant stand|tiered plant stand|mid century plant stand|corner plant stand|plant shelf"),
        ("Hanging Green", "걸이 화분", "hanging planter|macrame plant hanger|wall planter indoor|ceiling plant hook|window plant shelf"),
        ("Pot and Saucer", "화분", "ceramic planter|indoor plant pots|self watering planter|large planter indoor|plant saucer"),
        ("Water Well", "물주기", "indoor watering can|plant mister|plant watering globes|self watering spikes|long spout watering can"),
        ("Terrarium Table", "테라리움", "glass terrarium|propagation vase|terrarium kit|bud vase set|glass cloche"))),
    "camping": ("캠핑", "Camping Gear Organization", "fresh_outdoor", (25, 120), (
        ("Camp Kitchen", "캠핑 주방", "camping kitchen organizer|camping cookware set|camping utensil set|camp kitchen table|camping dish set"),
        ("Camp Chair Club", "의자와 테이블", "camping chair|folding camping table|camping side table|camping stool|chair organizer bag"),
        ("Tent Tidy", "텐트 정리", "tent organizer|camping gear bag|tent stakes|tent mat|camping hanging organizer"),
        ("Camp Rest", "잠자리", "camping sleeping pad|camping pillow|camping blanket|sleeping bag liner|camping hammock"),
        ("Dry Bag Days", "방수 가방", "dry bag|waterproof backpack|kayak storage bag|waterproof duffel bag|boat bag"))),
    "beach": ("해변과 수영장", "Beach and Pool", "fresh_outdoor", (25, 110), (
        ("Beach Cart Day", "카트와 가방", "beach bag|beach cart|mesh beach bag|beach tote waterproof|beach backpack cooler"),
        ("Sand Free Mat", "매트", "beach blanket|sandproof beach mat|picnic blanket waterproof|beach chair|beach towel clips"),
        ("Poolside Rack", "수영장 정리", "pool towel rack|pool float storage|pool storage bin|outdoor towel rack|pool toy storage"),
        ("Shade Spot", "그늘", "beach umbrella|beach canopy|umbrella sand anchor|umbrella table tray|beach shade tent"),
        ("Cooler Company", "쿨러 소품", "soft cooler|insulated tote bag|cooler backpack|cooler organizer|insulated picnic bag"))),
    "travel": ("여행 정리", "Travel Organization", "clean_modern", (25, 110), (
        ("Pack in Cubes", "짐 정리", "packing cubes|compression packing cubes|luggage organizer|travel shoe bag|garment folder"),
        ("Carry On Light", "기내 가방", "carry on backpack|underseat bag|travel duffel bag|weekender bag|personal item bag"),
        ("Toiletry Trip", "세면도구", "toiletry bag|hanging toiletry bag|travel bottles set|makeup travel bag|toiletry organizer"),
        ("Passport Pocket", "여권과 지갑", "passport holder|travel wallet|travel document organizer|neck wallet|family passport holder"),
        ("Long Flight Rest", "비행기 휴식", "travel pillow|airplane footrest|travel blanket|sleep eye mask|airplane seat organizer"))),
    "fitness": ("홈트레이닝", "Home Gym Storage", "rugged_workshop", (25, 120), (
        ("Rack the Weights", "덤벨 거치", "dumbbell rack|weight rack|kettlebell rack|weight plate storage|home gym storage"),
        ("Yoga Shelf", "요가", "yoga mat holder|yoga mat|yoga block set|yoga mat storage rack|yoga strap"),
        ("Band and Roller", "밴드와 롤러", "resistance bands set|foam roller|resistance band rack|stretching strap|exercise bands"),
        ("Gym Bag Order", "운동 가방", "gym bag|gym duffel bag|gym bag organizer|shoe compartment gym bag|gym tote"),
        ("Home Gym Floor", "바닥 매트", "exercise mat|gym flooring tiles|treadmill mat|puzzle exercise mat|deadlift mat"))),
    "craft": ("공예", "Craft Storage", "craft_studio", (25, 100), (
        ("Yarn Basket", "뜨개질", "yarn storage|knitting bag|yarn organizer|crochet hook case|yarn bowl"),
        ("Sewing Table", "바느질", "sewing organizer|sewing box|thread organizer|thread rack|sewing kit case"),
        ("Bead Box", "비즈", "bead organizer|bead storage containers|craft organizer box|jewelry making organizer|bead tray"),
        ("Paper Craft Shelf", "종이 공예", "scrapbook storage|craft paper organizer|vinyl roll holder|sticker storage|washi tape organizer"),
        ("Art Cart", "미술 도구", "art supply organizer|paint brush holder|art storage cart|marker organizer|paint storage rack"))),
    "party": ("파티 장식", "Party Supplies", "craft_studio", (25, 90), (
        ("Balloon Arch Day", "풍선", "balloon arch kit|balloon garland kit|balloon stand|balloon column stand|balloon weights"),
        ("Table Set Party", "식탁", "party tablecloth|cake stand|cupcake stand|dessert table stand|serving tray set"),
        ("Backdrop Wall", "배경", "backdrop stand|party backdrop|photo booth props|sequin backdrop|birthday banner"),
        ("Gift Wrap Station", "포장", "gift wrap organizer|gift bags bulk|gift boxes with lids|ribbon organizer|wrapping paper storage"),
        ("Drink Dispenser Bar", "음료 바", "drink dispenser|beverage tub|bar cart accessories|cocktail shaker set|drink bucket"))),
    "grill": ("바비큐", "Grill and BBQ", "rugged_workshop", (25, 110), (
        ("Grill Caddy", "도구 정리", "grill caddy|bbq caddy|grill tool set|grill utensil holder|griddle caddy"),
        ("Smoke Day", "훈제", "smoker box|bbq gloves|meat shredder claws|wood chips smoker box|butcher paper dispenser"),
        ("Griddle Station", "철판", "griddle accessories kit|griddle cover|griddle scraper|griddle tool set|griddle press"),
        ("Grill Side Table", "테이블", "grill table|outdoor prep table|grill cart|folding grill table|outdoor kitchen cart"),
        ("Grill Cover Shop", "커버와 매트", "grill cover|grill mat|under grill mat|grill brush|patio grill mat"))),
    "patio": ("테라스", "Patio Living", "fresh_outdoor", (30, 130), (
        ("Patio Cushion Box", "쿠션 보관", "deck box|outdoor cushion storage bag|patio storage|outdoor storage bench|cushion storage"),
        ("Patio Cover Co", "가구 커버", "patio furniture cover|outdoor table cover|outdoor chair covers|patio umbrella cover|sectional cover outdoor"),
        ("Porch Light Path", "분위기 조명", "outdoor string lights|outdoor lantern|solar pathway lights|candle lantern|shepherd hooks"),
        ("Bird Yard", "새 모이", "bird feeder|bird bath|bird feeder pole|hummingbird feeder|bird house"),
        ("Welcome Porch", "현관", "outdoor door mat|porch decor|front porch bench|outdoor bench|welcome sign porch"))),
    "entryway": ("현관 정리", "Entryway Organization", "warm_home", (25, 110), (
        ("Coat and Key", "코트와 열쇠", "wall mounted coat rack|key holder for wall|entryway organizer|freestanding coat rack|entryway shelf with hooks"),
        ("Boot Tray Hall", "신발", "boot tray|entryway shoe bench|shoe storage bench|boot rack|shoe cabinet entryway"),
        ("Umbrella Stand", "우산과 우편", "umbrella stand|mail holder wall|wall mail organizer|entryway table|umbrella holder"),
        ("Family Hooks", "가족 수납", "backpack hooks wall|wall hooks heavy duty|cubby storage|mudroom organizer|locker hooks"),
        ("Narrow Hall", "좁은 복도", "narrow console table|slim shoe cabinet|floating shelf|narrow entryway table|corner shelf"))),
    "bedroom": ("침실", "Bedroom Comfort", "warm_home", (25, 120), (
        ("Bedside Neat", "침대 옆", "bedside caddy|nightstand organizer|bedside table|bed shelf|floating nightstand"),
        ("Pillow Fit", "베개", "body pillow|wedge pillow|throw pillow covers|pillow protector|reading pillow"),
        ("Blanket Weather", "담요", "throw blanket|weighted blanket|blanket ladder|knit throw blanket|sherpa blanket"),
        ("Sheet Set House", "침구", "bed sheets set|duvet cover set|mattress topper|bed skirt|sheet straps"),
        ("Dark and Quiet", "수면 환경", "blackout curtains|sleep mask|door draft stopper|curtain rod|portable blackout curtain"))),
    "reading": ("독서", "Reading and Books", "warm_home", (25, 100), (
        ("Book Stand", "독서대", "book stand|cookbook stand|adjustable book holder|book holder for reading|lap desk"),
        ("Shelf End", "책꽂이", "bookends|floating bookshelf|small bookshelf|book cart|book display stand"),
        ("Reading Nook", "독서 공간", "reading pillow|floor cushion|reading chair cushion|book tote bag|book sleeve"),
        ("Vinyl Corner", "음반 보관", "vinyl record storage|record holder|record crate|now playing record stand|record cabinet"),
        ("Puzzle Table", "퍼즐", "puzzle board|puzzle sorting trays|puzzle mat|puzzle table with drawers|puzzle saver"))),
    "cleaning": ("청소 도구", "Cleaning Tools", "clean_modern", (25, 90), (
        ("Mop and Broom Wall", "빗자루 걸이", "broom holder wall mount|mop and broom organizer|utility closet organizer|broom and dustpan set|cleaning tool rack"),
        ("Cleaning Caddy", "도구함", "cleaning caddy|cleaning supplies organizer|cleaning cart|spray bottle organizer|bucket organizer"),
        ("Trash Tuck", "쓰레기통", "pull out trash can|kitchen trash can|recycling bin|trash bag dispenser|under sink trash can"),
        ("Dust Free", "먼지 제거", "microfiber duster|extendable duster|microfiber cleaning cloths|blind cleaner duster|lint remover"),
        ("Window Bright", "창문", "window squeegee|window cleaning kit|shower squeegee|scrub brush set|grout brush"))),
}
ANGLES_PER_NICHE = 5

RISK_RULES = (
    {"code": "battery", "status": "REVIEW", "terms": ["lithium", "rechargeable battery", "battery pack"]},
    {"code": "chemical_liquid", "status": "REVIEW", "terms": ["aerosol", "cleaner spray", "pesticide", "insecticide"]},
    {"code": "health_claim", "status": "RESTRICTED", "terms": ["dietary supplement", "medical device", "fda approved", "cbd oil"]},
    {"code": "child_safety", "status": "RESTRICTED", "terms": ["infant car seat", "child car seat", "crib mattress", "baby sleeper"]},
    {"code": "weapon", "status": "RESTRICTED", "terms": ["pepper spray", "tactical knife", "ammunition", "firearm"]},
    {"code": "licensed_brand", "status": "RESTRICTED",
     "terms": ["disney", "pokemon", "nintendo", "star wars", "harry potter", "hello kitty", "marvel comics"]},
)
# Too general to decide relevance on their own.
_NOISE = {"organizer", "storage", "holder", "rack", "set", "bag", "stand", "kit", "mat", "for", "with", "and",
          "the", "of", "in", "on", "to"}


def angle_keys() -> list[tuple[str, int]]:
    """Round-robin order, so the first N shops cover N different niches."""
    return [(key, index) for index in range(ANGLES_PER_NICHE) for key in NICHES]


def build_profile(niche_key: str, angle: int, store_id: str, *, preset: str | None = None) -> dict:
    label, category, default_preset, (low, high), angles = NICHES[niche_key]
    title, angle_label, words = angles[angle]
    keywords = words.split("|")
    # The search phrase, or two of its distinctive neighbouring words, decides relevance.
    include = list(keywords)
    for keyword in keywords:
        parts = keyword.split()
        for left, right in zip(parts, parts[1:]):
            pair = f"{left} {right}"
            if left not in _NOISE and pair not in include:
                include.append(pair)
    profile = {
        "store_id": store_id, "store_name": title, "category": category,
        "concept": f"{title}: {category} for US homes", "niche_key": niche_key, "niche_angle": angle,
        "niche_label_ko": f"{label} · {angle_label}", "target_country": "United States",
        "target_customer": "United States online shoppers", "minimum_fit_score": 30,
        "working_name_clearance": "UNVERIFIED",
        "price_bands": [
            {"name": "below", "min": 0, "max": low, "status": "RESERVE_B"},
            {"name": "primary", "min": low, "max": high, "status": "PRIMARY"},
            {"name": "above", "min": high, "max": None, "status": "RESERVE_A"}],
        "include_keywords": include, "exclude_keywords": ["refurbished", "replacement part"],
        "risk_rules": [dict(rule) for rule in RISK_RULES],
        "sourcing_categories": [{"name": title, "weight": 1}],
        "sourcing": {"provider": "browser", "marketplace": "US", "target_candidates": 30,
                     "price_min": low, "price_max": high, "min_rating": 4.0, "min_reviews": 30, "min_images": 2,
                     "recipes": [{"keyword": keyword} for keyword in keywords]},
    }
    return apply_preset(profile, preset or default_preset)


def _existing(db=None) -> tuple[set[str], set[tuple[str, int]]]:
    init_db(db)
    ids, used = set(), set()
    with connect(db) as con:
        for row in con.execute("SELECT store_id,profile_json FROM stores"):
            ids.add(row["store_id"])
            profile = json.loads(row["profile_json"])
            if profile.get("niche_key") in NICHES:
                used.add((profile["niche_key"], int(profile.get("niche_angle", 0))))
    return ids, used


def available_angles(niches: list[str] | None = None, db=None) -> list[tuple[str, int]]:
    _ids, used = _existing(db)
    wanted = set(niches or NICHES)
    return [item for item in angle_keys() if item not in used and item[0] in wanted]


def _last_number(ids: set[str]) -> int:
    from . import paths
    # Profile files may not be loaded into the database yet; their numbers are taken as well.
    ids = ids | {path.name.split("_")[0] for path in paths.STORE_DIR.glob("*.json")}
    return max([int(value) for value in ids if re.fullmatch(r"\d{1,6}", value)] or [0])


def create_shop(niche: str, angle: int, *, name: str = "", preset: str | None = None, db=None) -> dict:
    """One shop for exactly the field the operator picked."""
    from .ui.v2_service import create_store_profile
    ids, used = _existing(db)
    if (niche, angle) not in angle_keys():
        raise ValueError("분야를 골라 주세요.")
    if (niche, angle) in used:
        raise ValueError("이 분야의 샵은 이미 있습니다. 위의 샵 고르기에서 여세요.")
    profile = build_profile(niche, angle, f"{_last_number(ids) + 1:03d}", preset=preset)
    if name.strip():
        profile["store_name"] = " ".join(name.split())[:60]
    create_store_profile(profile, db)
    return profile


def create_shops(count: int, *, niches: list[str] | None = None, preset: str | None = None, db=None) -> list[dict]:
    """Create ``count`` distinct shop profiles; never repeats an angle already in use."""
    from .ui.v2_service import create_store_profile
    count = int(count)
    if count < 1:
        raise ValueError("만들 샵 수는 1개 이상이어야 합니다.")
    if preset is not None and preset not in PRESETS:
        raise ValueError(f"없는 디자인입니다: {preset}")
    free = available_angles(niches, db)
    if count > len(free):
        raise ValueError(f"고른 분야로 새로 만들 수 있는 샵은 {len(free)}개입니다. 분야를 더 고르거나 숫자를 줄이세요.")
    ids, _used = _existing(db)
    number = _last_number(ids)
    created = []
    for niche_key, angle in free[:count]:
        number += 1
        profile = build_profile(niche_key, angle, f"{number:03d}", preset=preset)
        create_store_profile(profile, db)
        created.append(profile)
    return created
