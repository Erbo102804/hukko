"""Score a creator's Instagram or YouTube profile out of 100 and write the fixes.

Each platform has a fixed rubric (what a new visitor decides on in a few seconds). Claude
looks at the real profile — text fields plus the avatar, the grid of recent posts or
thumbnails and the banner — scores every part within its weight, says what is wrong and
writes ready-to-paste replacements. The total is summed here, never taken from the model.
"""
from __future__ import annotations

import json

from .strategy import MODEL, clip

RUBRIC = {
    "instagram": [
        ("name", "Имя профиля", 10, "the Name field is searchable: does it hold a niche keyword next to the name?"),
        ("bio", "Описание", 20, "in 2-4 short lines: who you are, what you give, for whom; specific, no fluff"),
        ("cta", "Призыв и ссылка", 10, "a clear next step and a working link that matches it"),
        ("avatar", "Аватар", 10, "face or logo readable at 110 px, contrasting background"),
        ("grid", "Сетка", 15, "the last 9 posts look like one creator: consistent look, readable covers"),
        ("covers", "Обложки и первые кадры", 10, "text on covers is big, short and tells the topic"),
        ("focus", "Фокус темы", 10, "a visitor understands the niche from the grid in 3 seconds"),
        ("rhythm", "Регулярность", 10, "posting cadence from days_ago of recent posts; gaps hurt"),
        ("captions", "Подписи", 5, "first line of captions hooks, has a call to comment/save"),
    ],
    "youtube": [
        ("name", "Название и @handle", 10, "memorable, matches the niche, handle equals the name"),
        ("description", "Описание канала", 15, "first 2 lines say the value; keywords people search; schedule; contacts"),
        ("avatar", "Аватар", 10, "face or logo readable at small size"),
        ("banner", "Шапка", 15, "says what the channel is about and how often; safe area; no banner = 0"),
        ("thumbnails", "Превью видео", 20, "readable at phone size, 3-4 words max, consistent style, faces/emotion"),
        ("titles", "Заголовки", 15, "curiosity + clear topic, under ~55 chars, no clickbait mismatch"),
        ("trailer", "Трейлер и плейлисты", 5, "a trailer for non-subscribers, playlists that group topics"),
        ("rhythm", "Регулярность", 10, "upload cadence from days_ago; gaps hurt"),
    ],
}

SYSTEM = """You audit a creator's {platform} profile the way a top growth consultant would.
A new visitor decides in about 3 seconds whether to follow; judge every part from that
visitor's point of view, using the real fields and the attached pictures (avatar, the grid
of recent posts or video thumbnails, the banner when present).

Score each rubric part from 0 to its max (be strict: max only when it is genuinely great,
a missing element gets 0). For each part write what is wrong or right ("finding", concrete,
naming what you actually see) and one specific fix ("fix", an action the creator can do today).

Then write replacements that can be pasted as is, in {lang}, in the creator's own niche and voice:
- names: 3 options for the {name_field} (keep the person's real name if they use one, add the niche)
- bios: 3 options for the {bio_field}, within {bio_limit} characters each, line breaks as \\n
- cta: one call to action line for the {link_field}
- keywords: {keywords_rule}
- quick_wins: the 3 changes that will matter most, in order, each one short sentence
- verdict: 1-2 sentences, plain words, what holds the profile back most

Never invent numbers you were not given. Write everything in {lang}.

Rubric:
{rubric}"""

FIELDS = {
    "instagram": {"name_field": "Name field (shown under the photo, searchable)", "bio_field": "bio",
                  "bio_limit": 150, "link_field": "bio link",
                  "keywords_rule": "an empty list (Instagram has no profile keywords)"},
    "youtube": {"name_field": "channel name",
                "bio_field": "full channel description: the first 2 lines say the value, then topics, "
                             "upload schedule and where to reach the author (no invented links or emails)",
                "bio_limit": 1000, "link_field": "banner text / description end",
                "keywords_rule": "10-15 channel keywords people actually search, in the creator's language"},
}


class AuditError(Exception):
    pass


def schema(platform: str) -> dict:
    keys = [k for k, *_ in RUBRIC[platform]]
    part = {"type": "object", "additionalProperties": False, "required": ["key", "score", "finding", "fix"],
            "properties": {"key": {"type": "string", "enum": keys}, "score": {"type": "integer"},
                           "finding": {"type": "string"}, "fix": {"type": "string"}}}
    texts = {"type": "array", "items": {"type": "string"}}
    return {"type": "object", "additionalProperties": False,
            "required": ["verdict", "parts", "names", "bios", "cta", "keywords", "quick_wins"],
            "properties": {"verdict": {"type": "string"}, "parts": {"type": "array", "items": part},
                           "names": texts, "bios": texts, "cta": {"type": "string"}, "keywords": texts,
                           "quick_wins": texts}}


def finalize(platform: str, data: dict) -> dict:
    """Clamp every score to its weight, keep the rubric order, and sum the total here."""
    got = {p.get("key"): p for p in data.get("parts") or []}
    parts = []
    for key, name, weight, _ in RUBRIC[platform]:
        p = got.get(key) or {}
        score = max(0, min(weight, int(p.get("score") or 0)))
        parts.append({"key": key, "name": name, "score": score, "max": weight,
                      "status": "good" if score >= weight * 0.8 else "ok" if score >= weight * 0.5 else "bad",
                      "finding": clip(p.get("finding", "") or "Нет данных", 400),
                      "fix": clip(p.get("fix", ""), 400)})
    limit = FIELDS[platform]["bio_limit"]
    return {"platform": platform, "score": sum(p["score"] for p in parts), "parts": parts,
            "verdict": clip(data.get("verdict", ""), 400),
            "names": [clip(n, 64) for n in data.get("names") or []][:3],
            "bios": [b.strip()[:limit] for b in data.get("bios") or [] if b.strip()][:3],
            "cta": clip(data.get("cta", ""), 200),
            "keywords": [clip(k, 40) for k in data.get("keywords") or [] if k.strip()][:15]
            if platform == "youtube" else [],
            "quick_wins": [clip(q, 240) for q in data.get("quick_wins") or []][:3]}


def _image(b64: str) -> dict:
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}}


def content(profile: dict) -> list[dict]:
    """The user message: profile JSON, then each picture after a label saying what it is."""
    blocks: list[dict] = [{"type": "text", "text": "Profile (JSON):\n" + json.dumps(
        {"fields": profile["fields"], "recent": profile["recent"]}, ensure_ascii=False)}]
    images = profile.get("images") or {}
    if images.get("avatar"):
        blocks += [{"type": "text", "text": "Avatar:"}, _image(images["avatar"])]
    else:
        blocks.append({"type": "text", "text": "Avatar: the picture could not be loaded. Do not treat it as "
                       "missing: score avatar at half its max and give general avatar advice."})
    if images.get("banner"):
        blocks += [{"type": "text", "text": "Channel banner:"}, _image(images["banner"])]
    grid = images.get("grid") or []
    if grid:
        what = "video thumbnails" if profile["platform"] == "youtube" else "posts (covers), newest first"
        blocks.append({"type": "text", "text": f"Last {len(grid)} {what}:"})
        blocks += [_image(g) for g in grid]
    return blocks


class ClaudeProfileAuditor:
    def __init__(self, client=None) -> None:
        if client is None:
            import anthropic

            client = anthropic.Anthropic()
        self.client = client

    def __call__(self, profile: dict, lang: str = "ru") -> dict:
        platform = profile["platform"]
        rubric = "\n".join(f"- {k} (max {w}): {name} — {hint}" for k, name, w, hint in RUBRIC[platform])
        system = SYSTEM.format(platform="Instagram" if platform == "instagram" else "YouTube",
                               lang="Russian" if lang == "ru" else "English", rubric=rubric, **FIELDS[platform])
        response = self.client.beta.messages.create(
            model=MODEL, max_tokens=8000,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "medium", "format": {"type": "json_schema", "schema": schema(platform)}},
            system=system, messages=[{"role": "user", "content": content(profile)}],
        )
        text = next((b.text for b in response.content if b.type == "text"), None)
        if response.stop_reason in ("refusal", "max_tokens") or text is None:
            raise AuditError("Claude не вернул разбор профиля, попробуйте ещё раз")
        return finalize(platform, json.loads(text))
