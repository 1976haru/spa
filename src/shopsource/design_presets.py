"""Storefront looks for US shoppers.  Values feed the existing brand profile keys."""
from __future__ import annotations

PRESETS = {
    "clean_modern": {
        "label": "깔끔한 모던", "note": "어떤 상품에도 무난한 흰 바탕 디자인",
        "colors": {"primary": "#1F2937", "secondary": "#FFFFFF", "accent": "#2563EB"},
        "typography": "clean geometric sans serif", "personality": ["clean", "simple", "trustworthy"],
        "logo": "simple wordmark with one small geometric mark", "background": "white"},
    "warm_home": {
        "label": "따뜻한 집", "note": "주방, 거실, 침실 상품에 어울리는 베이지 톤",
        "colors": {"primary": "#5B4636", "secondary": "#FBF7F0", "accent": "#B45309"},
        "typography": "soft serif headings with sans serif body", "personality": ["warm", "calm", "welcoming"],
        "logo": "soft serif wordmark", "background": "warm off-white"},
    "rugged_workshop": {
        "label": "튼튼한 작업실", "note": "차고, 공구, 자동차 상품에 어울리는 진한 색",
        "colors": {"primary": "#1C1917", "secondary": "#F5F5F4", "accent": "#C2410C"},
        "typography": "bold condensed sans serif headings", "personality": ["practical", "durable", "direct"],
        "logo": "bold block wordmark", "background": "light grey"},
    "fresh_outdoor": {
        "label": "상쾌한 야외", "note": "정원, 캠핑, 산책 상품에 어울리는 초록",
        "colors": {"primary": "#14532D", "secondary": "#F7FBF5", "accent": "#A16207"},
        "typography": "friendly sans serif", "personality": ["fresh", "active", "honest"],
        "logo": "leaf or horizon line mark with wordmark", "background": "white or very light green"},
    "playful_pet": {
        "label": "즐거운 반려동물", "note": "강아지, 고양이 상품에 어울리는 밝은 느낌",
        "colors": {"primary": "#134E4A", "secondary": "#FFFBEB", "accent": "#C2410C"},
        "typography": "rounded sans serif", "personality": ["friendly", "cheerful", "caring"],
        "logo": "rounded wordmark with a simple animal silhouette", "background": "cream"},
    "spa_minimal": {
        "label": "조용한 스파", "note": "욕실, 수납, 휴식 상품에 어울리는 차분한 색",
        "colors": {"primary": "#334155", "secondary": "#F8FAFC", "accent": "#0F766E"},
        "typography": "light sans serif with generous spacing", "personality": ["calm", "tidy", "considered"],
        "logo": "thin line mark with wordmark", "background": "white"},
    "focus_office": {
        "label": "집중하는 사무실", "note": "책상, 재택근무 상품에 어울리는 남색",
        "colors": {"primary": "#1E3A5F", "secondary": "#FFFFFF", "accent": "#0369A1"},
        "typography": "neutral sans serif", "personality": ["focused", "efficient", "reliable"],
        "logo": "square mark with wordmark", "background": "white"},
    "craft_studio": {
        "label": "취미 공방", "note": "공예, 파티, 취미 상품에 어울리는 포인트 색",
        "colors": {"primary": "#4C1D4B", "secondary": "#FFF9FB", "accent": "#BE185D"},
        "typography": "expressive serif headings with sans serif body",
        "personality": ["creative", "joyful", "personal"],
        "logo": "hand-drawn style mark with wordmark", "background": "very light pink"},
}

# What helps US shoppers trust a store; shown to the operator as a checklist.
SHOPPER_CHECKLIST = (
    "상품 페이지에 배송비와 도착 예정일을 바로 보여 주기",
    "페이지 맨 아래에 Shipping Info, Return Policy 링크를 따로 두기",
    "무료배송 조건은 맨 위 한 줄과 상품 가격 옆에 두 번 보여 주기",
    "첫 화면에는 큰 사진 1장, 짧은 문장 1개, 버튼 1개만 두기",
    "사진 크기와 배경을 통일하고, 상품이 쓰이는 장면 사진을 한 장 이상 넣기",
    "실제 고객 후기만 쓰기 (가짜 후기와 가짜 할인 시계는 넣지 않기)",
    "문의 이메일과 답변 시간을 적기",
)


def apply_preset(profile: dict, preset_key: str) -> dict:
    """Return a copy of a store profile carrying the chosen look."""
    preset = PRESETS.get(preset_key)
    if preset is None:
        raise ValueError(f"없는 디자인입니다: {preset_key}")
    return {**profile, "design_preset": preset_key, "brand_colors": dict(preset["colors"]),
            "typography_style": preset["typography"], "brand_personality": list(preset["personality"]),
            "logo_style": preset["logo"], "background_preference": preset["background"]}


def contrast_ratio(first: str, second: str) -> float:
    """WCAG contrast ratio between two #RRGGBB colours."""
    def luminance(value):
        channels = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]
    high, low = sorted((luminance(first), luminance(second)), reverse=True)
    return (high + 0.05) / (low + 0.05)
