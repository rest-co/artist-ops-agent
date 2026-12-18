"""위키 본문에 섞인 사이트 공통 footer를 제거하는 순수 함수."""

SITE_BOILERPLATE_MARKERS = (
    "이 저작물은 cc by-nc-sa",
    "namu.wiki\ncontáctenos",
    "this site is protected by recaptcha",
    "this site is protected by hcaptcha",
    "google privacy policy",
    "operado por umanle",
)


def strip_site_boilerplate(text: str) -> str:
    """첫 footer marker 앞의 실제 본문만 반환한다."""
    stripped = text.strip()
    lowered = stripped.lower()
    indexes = [
        index
        for marker in SITE_BOILERPLATE_MARKERS
        if (index := lowered.find(marker)) >= 0
    ]
    if not indexes:
        return stripped
    return stripped[: min(indexes)].strip()
