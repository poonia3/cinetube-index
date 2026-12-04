"""YouTube title normalization, multi-candidate extraction, runtime verification, and IMDb matching."""

from __future__ import annotations

import json
import math
import re
import sqlite3
from dataclasses import dataclass
from typing import Any

from rapidfuzz import fuzz

from backend.db import build_fts_query, sync_movie_fts, utc_now_iso


_RESOLUTION_RE = re.compile(
    r"\b(?:full\s+hd|ultra\s+hd|4k|8k|2k|uhd|fhd|hd|sd|720p|1080p|1440p|2160p|480p|360p|60fps|24fps|hdr|dolby)\b",
    re.IGNORECASE,
)

_PAREN_YEAR_RE = re.compile(r"[\(\[]\s*(189\d|19\d\d|20[0-3]\d)\s*[\)\]]")
_TRAILING_YEAR_RE = re.compile(r"(?:[\s,\-–—/|]+)(189\d|19\d\d|20[0-3]\d)(?:\s*$|\s*(?=[\|\-–—]))")
_INLINE_YEAR_RE = re.compile(r"(?<!^)\b(189\d|19\d\d|20[0-3]\d)\b")

_EMOJI_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+",
)

_NOISE_BRACKET_KEYWORDS = (
    "full movie",
    "full moive",
    "full hindi movie",
    "full picture",
    "complete film",
    "complete movie",
    "feature film",
    "free movie",
    "watch free",
    "official",
    "remastered",
    "restored",
    "restoration",
    "uncut",
    "unrated",
    "director's cut",
    "directors cut",
    "colorized",
    "colour",
    "subtitles",
    "subtitle",
    "eng sub",
    "english sub",
    "subbed",
    "dubbed",
    "hindi",
    "english",
    "spanish",
    "french",
    "german",
    "russian",
    "korean",
    "audio",
    "classic",
    "hd",
    "4k",
    "hdrip",
    "bluray",
    "blu-ray",
    "widescreen",
    "cinema",
    "picture",
    "with subs",
    "cc",
    "ganzer film",
    "spielfilm",
    "полный фильм",
    "전체영화",
)

_NOISE_SEGMENT_PATTERNS = [
    re.compile(
        r"\b(?:(?:bollywood|hollywood|tollywood|south|superhit|blockbuster|latest|new|best|must\s+watch)?\s*"
        r"full\s+(?:[a-z]+\s+){0,2}(?:movie|film|moive|picture)s?"
        r"|complete\s+(?:[a-z]+\s+){0,2}(?:movie|film|picture|saga)s?"
        r"|free\s+(?:full\s+)?(?:movie|film|picture)s?"
        r"|watch\s+free"
        r"|official(?:\s+(?:movie|film|picture|release|channel|upload))?"
        r"|remastered|restored|restoration(?:\s+version)?|colorized|uncut|복원본"
        r"|english\s+sub(?:title)?s?|eng\s+subs?|with\s+subtitles|subtitled"
        r"|(?:hindi|tamil|telugu|south|new|latest|released|superhit|blockbuster)\s+dub(?:bed)?(?:\s+(?:movie|film|picture)s?)?"
        r"|dubbed(?:\s+in\s+\w+)?|dual\s+audio"
        r"|(?:south\s+|bollywood\s+|new\s+|latest\s+|best\s+|must\s+watch\s+|superhit\s+|blockbuster\s+|classic\s+)+"
        r"(?:superhit\s+|blockbuster\s+|mystery\s+|horror\s+|comedy\s+|action\s+|romantic\s+|thriller\s+|drama\s+|crime\s+|sci[- ]?fi\s+|family\s+|hindi\s+|dubbed\s+)*"
        r"(?:movie|film|picture|cinema|drama|thriller|comedy|action|blockbuster|love\s+story)s?"
        r"|action\s+thriller|crime\s+thriller|revenge\s+thriller|biopic\s+movie"
        r"|romantic\s+(?:comedy|action\s+movie|drama|movie|picture)s?"
        r"|directed\s+by\b.*|written\s+by\b.*|starring\b.*|featuring\b.*|ft\.\b.*"
        r"|ganzer\s+film|spielfilm|полный\s+фильм|전체영화"
        r"|subscribe|trailer|teaser|full\s+episode)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"^(?:mosfilm|filmrise(?:\s+movies)?|popcornflix|shout!?\s*factory(?:\s*tv)?|shout!?\s*studios"
        r"|rajshri|shemaroo(?:\s+movies)?|goldmines(?:\s+telefilms)?|korean\s+classic\s+film"
        r"|defa\s+filmwelt|maverick\s+movies|star\s+studios(?:\s+premiere?)?|warner\s+bros\.?|paramount|sony\s+pictures)$",
        re.IGNORECASE,
    ),
]

_INLINE_NOISE_PHRASES_RE = re.compile(
    r"\b(?:"
    r"(?:bollywood|hollywood|tollywood|south|superhit|blockbuster|new\s+released|latest)?\s*full\s+"
    r"(?:(?:hindi|english|tamil|telugu|malayalam|kannada|punjabi|marathi|bengali|free|length|romantic|action|comedy|drama|horror|thriller|dubbed)\s+){0,2}"
    r"(?:movie|film|moive|picture)s?"
    r"|(?:new\s+released\s+)?(?:hindi|tamil|telugu)\s+dubbed\s+(?:movie|film|picture)s?"
    r"|complete\s+(?:movie|film|picture)s?"
    r"|free\s+(?:full\s+)?(?:movie|film|picture)s?"
    r"|watch\s+free(?:\s+online)?"
    r"|official\s+(?:full\s+)?(?:movie|film|picture|release|video)?"
    r"|english\s+sub(?:title)?s?"
    r"|eng\s+subs?"
    r"|hindi\s+dub(?:bed)?"
    r"|dubbed\s+in\s+\w+"
    r"|restoration(?:\s+version)?|remastered(?:\s+edition)?|restored|colorized|uncut|unrated|복원본"
    r"|ganzer\s+film|spielfilm|полный\s+фильм|전체영화"
    r")\b",
    re.IGNORECASE,
)

_PROMO_SUFFIX_RE = re.compile(
    r"\b(?:south\s+)?(?:best\s+|superhit\s+|blockbuster\s+|new\s+released\s+|latest\s+)?"
    r"(?:(?:hindi|tamil|telugu|south|dubbed|horror|comedy|action|romantic|mystery|thriller|drama|crime)\s+)+"
    r"(?:movie|film|picture)s?\s*$",
    re.IGNORECASE,
)

_LEADING_HYPE_RE = re.compile(
    r"^(?:best\s+(?:gangster|action|comedy|horror|romantic|thriller|drama|bollywood|south|hindi)\s+"
    r"(?:action|comedy|drama|thriller|film|movie|picture|ever)?[\s!:\-]*)",
    re.IGNORECASE,
)

_GENERIC_SECONDARY_STOPWORDS = frozenset(
    {
        "picture",
        "pictures",
        "movie",
        "movies",
        "film",
        "films",
        "cinema",
        "free",
        "new",
        "best",
        "full",
        "hit",
        "part",
        "version",
        "story",
        "love story",
        "kahani",
        "dubbed",
        "subtitled",
        "full episode",
        "comedy",
        "drama",
        "action",
        "horror",
        "thriller",
        "western",
        "romance",
        "romantic",
        "romantic comedy",
        "musical",
        "crime",
        "crime thriller",
        "mystery",
        "adventure",
        "fantasy",
        "sci fi",
        "scifi",
        "science fiction",
        "documentary",
        "animation",
        "family",
        "war",
        "history",
        "biography",
        "biopic",
        "cult",
        "classic",
        "sequel",
        "serial killer",
        "hitman",
        "bugs",
        "hindi",
        "english",
        "tamil",
        "telugu",
        "marathi",
        "malayalam",
        "kannada",
        "punjabi",
        "bengali",
        "korean",
        "russian",
        "german",
        "italian",
        "french",
        "spanish",
        "bollywood",
        "hollywood",
        "superhit",
        "blockbuster",
        "vijay",
        "salman khan",
        "shah rukh khan",
        "akshay kumar",
        "ajay devgn",
        "amitabh bachchan",
        "nicolas cage",
        "kevin bacon",
    }
)

_GENERIC_HASHTAGS = frozenset(
    {
        "fullmovie",
        "fullmovies",
        "fullhindimovie",
        "fullhindimovies",
        "hindimovie",
        "hindimovies",
        "hindifullmovie",
        "besthindimovies",
        "besthindimovie",
        "comedyfilms",
        "comedyfilm",
        "comedymovie",
        "comedymovies",
        "actionmovie",
        "actionmovies",
        "actionfilms",
        "bollywood",
        "bollywoodmovies",
        "bollywoodmovie",
        "bollywoodclassics",
        "shemaroo",
        "shemaroomovies",
        "rajshri",
        "goldmines",
        "penmovies",
        "southmovie",
        "southmovies",
        "hindidubbed",
        "hindidubbedmovie",
        "dubbedmovie",
        "superhit",
        "superhitmovie",
        "blockbuster",
        "movies",
        "movie",
        "cinema",
        "free",
        "freemovies",
        "freemovie",
        "watchfree",
        "4kmovie",
        "hdmovie",
        "classicmovies",
    }
)


def _is_cast_list_segment(seg: str) -> bool:
    """Return True if a dash/pipe segment looks like 'Actor One, Actor Two'."""
    s = seg.strip()
    if "," not in s:
        return False
    parts = [p.strip() for p in s.split(",") if p.strip()]
    if len(parts) < 2:
        return False
    # Check that comma-separated items look like person names (1-3 words, no digits)
    name_like = 0
    for p in parts:
        words = p.split()
        if 1 <= len(words) <= 3 and not any(ch.isdigit() for ch in p):
            if any(w[0].isupper() for w in words if w):
                name_like += 1
    return name_like == len(parts) and sum(len(p.split()) for p in parts) >= 3


def extract_description_hints(description: str | None) -> tuple[list[str], int | None]:
    """Extract non-generic movie hashtags and explicit release years from a YouTube video description."""
    if not description:
        return [], None
    text = description[:2500]
    year: int | None = None
    for rx in (
        re.compile(r"प्रदर्शन\s*तिथि\s*[:\-]?\s*(189\d|19\d\d|20[0-3]\d)"),
        re.compile(r"release(?:d)?(?:\s+(?:date|year))?\s*[:\-]\s*[^\n]{0,20}?(189\d|19\d\d|20[0-3]\d)", re.IGNORECASE),
    ):
        m = rx.search(text)
        if m:
            year = int(m.group(1))
            break

    tags: list[str] = []
    seen: set[str] = set()
    for m in re.finditer(r"#([A-Za-z][A-Za-z0-9]{3,35})", text):
        raw_tag = m.group(1)
        low = raw_tag.lower()
        if low in _GENERIC_HASHTAGS or low in _GENERIC_SECONDARY_STOPWORDS:
            continue
        if any(suf in low for suf in ("movie", "movies", "films", "cinema", "bollywood", "shemaroo", "rajshri", "goldmines", "dubbed")):
            continue
        if low not in seen:
            seen.add(low)
            tags.append(raw_tag)
    return tags[:6], year


def _strip_noise_brackets(text: str) -> str:
    def _repl(match: re.Match[str]) -> str:
        inner = match.group(1).strip().lower()
        if not inner:
            return " "
        if any(kw in inner for kw in _NOISE_BRACKET_KEYWORDS):
            return " "
        if _RESOLUTION_RE.fullmatch(inner):
            return " "
        return match.group(0)

    out = re.sub(r"\[([^\[\]]*)\]", _repl, text)
    out = re.sub(r"\(([^()]*)\)", _repl, out)
    return out


def _is_noise_segment(segment: str) -> bool:
    s = _EMOJI_RE.sub(" ", segment).strip()
    if not s:
        return True
    cleaned = _RESOLUTION_RE.sub("", s).strip(" -–—,:;.!|/")
    if not cleaned:
        return True
    for pat in _NOISE_SEGMENT_PATTERNS:
        remainder = pat.sub("", cleaned).strip(" -–—,:;.!|/")
        if not remainder:
            return True
    return False


def _clean_single_segment(seg: str) -> str:
    s = _EMOJI_RE.sub(" ", seg)
    s = _RESOLUTION_RE.sub(" ", s)
    s = _PAREN_YEAR_RE.sub(" ", s)
    s = _strip_noise_brackets(s)
    s = _INLINE_NOISE_PHRASES_RE.sub(" ", s)
    s = _PROMO_SUFFIX_RE.sub(" ", s)
    s = _LEADING_HYPE_RE.sub(" ", s)
    s = re.sub(r"\(\s*\)|\[\s*\]", " ", s)
    s = re.sub(r"\s{2,}", " ", s).strip(" -–—|:;/,.!?'\"")
    return s


def normalize_youtube_title(raw_title: str) -> tuple[str, int | None]:
    """Normalize a noisy studio YouTube title into (cleaned_title, extracted_year)."""
    if not raw_title or not raw_title.strip():
        return "", None

    text = _EMOJI_RE.sub(" ", raw_title).strip()
    # 1. Remove resolution/quality tags first so 1080p/2160p cannot look like years.
    text = _RESOLUTION_RE.sub(" ", text)

    # 2. Extract release year with priority on parenthesized/bracketed years.
    extracted_year: int | None = None
    paren_matches = list(_PAREN_YEAR_RE.finditer(text))
    if paren_matches:
        last_match = paren_matches[-1]
        extracted_year = int(last_match.group(1))
        text = _PAREN_YEAR_RE.sub(" ", text)

    # 3. Strip noise tags in brackets/parentheses.
    text = _strip_noise_brackets(text)

    # 4. Split by pipe "|" and keep substantive non-noise title segment(s).
    pipe_parts = [p.strip() for p in re.split(r"\s*[|｜]\s*", text) if p.strip()]
    kept_parts: list[str] = []
    for part in pipe_parts:
        if _is_noise_segment(part):
            continue
        kept_parts.append(part)

    candidate = kept_parts[0] if kept_parts else (pipe_parts[0] if pipe_parts else text)

    # 5. Handle spaced dash segments ("Title - Full Movie", "Title - 1979", or "Title - Actor1, Actor2").
    dash_parts = [p.strip() for p in re.split(r"\s+[-–—]\s+", candidate) if p.strip()]
    filtered_dash: list[str] = []
    for idx, seg in enumerate(dash_parts):
        if extracted_year is None and re.fullmatch(r"(189\d|19\d\d|20[0-3]\d)", seg) and idx > 0:
            extracted_year = int(seg)
            continue
        if _is_noise_segment(seg):
            continue
        if idx > 0 and _is_cast_list_segment(seg):
            continue
        filtered_dash.append(seg)
    if filtered_dash:
        candidate = " - ".join(filtered_dash)

    # 6. If year still missing, try extracting trailing or inline non-leading year.
    if extracted_year is None:
        m_trail = _TRAILING_YEAR_RE.search(candidate)
        if m_trail:
            extracted_year = int(m_trail.group(1))
            candidate = candidate[: m_trail.start()] + " " + candidate[m_trail.end() :]
        else:
            m_inline = _INLINE_YEAR_RE.search(candidate)
            if m_inline:
                before = candidate[: m_inline.start()].strip()
                after = candidate[m_inline.end() :].strip()
                if before and (not after or _INLINE_NOISE_PHRASES_RE.search(after)):
                    extracted_year = int(m_inline.group(1))
                    candidate = before + " " + after

    # 7. Strip leftover inline boilerplate phrases.
    candidate = _INLINE_NOISE_PHRASES_RE.sub(" ", candidate)
    candidate = _PROMO_SUFFIX_RE.sub(" ", candidate)
    candidate = re.sub(r"\(\s*\)|\[\s*\]", " ", candidate)
    candidate = re.sub(r"\s{2,}", " ", candidate).strip(" -–—|:;/,.")

    return candidate, extracted_year


def extract_title_candidates(raw_title: str) -> tuple[list[str], int | None]:
    """Extract ordered candidate film titles from bilingual, dubbed, or clickbait YouTube titles.

    Handles:
    - Korean bilingual slash format: '만다라(1981) / Mandara (Mandala)' -> ['Mandara', 'Mandala', '만다라']
    - Clickbait prefix before pipe: 'कॉलेज से करियर तक... | Wake Up Sid | Ranbir Kapoor' -> includes 'Wake Up Sid'
    - Dubbed original title in parens: 'Raj Mahal 4 (HD) (Yaamirukka Bayamey)' -> includes 'Yaamirukka Bayamey'
    - Clickbait dash prefix: 'SHOCKING Truth... - BLACK FRIDAY (Full Movie 4K)' -> includes 'BLACK FRIDAY'
    """
    primary, year = normalize_youtube_title(raw_title)
    candidates: list[str] = []
    seen_norm: set[str] = set()

    def _add(val: str, is_primary: bool = False) -> None:
        c = val.strip(" -–—|:;/,.!?'\"")
        if not c or len(c) < 2:
            return
        # Skip segments that clearly look like cast lists
        if not is_primary and (c.count(",") >= 2 or _is_cast_list_segment(c)):
            return
        if _is_noise_segment(c):
            return
        key = canonicalize_for_match(c)
        if not key or key in seen_norm:
            return
        if not is_primary and (key in _GENERIC_SECONDARY_STOPWORDS or re.fullmatch(r"\d{4}", key)):
            return
        seen_norm.add(key)
        candidates.append(c)

    if primary:
        _add(primary, is_primary=True)

    cleaned_raw = _EMOJI_RE.sub(" ", raw_title or "")
    cleaned_raw = _RESOLUTION_RE.sub(" ", cleaned_raw)

    # 1. Extract non-noise parenthesized alternate/original titles (e.g. (Mandala), (Yaamirukka Bayamey))
    for m in re.finditer(r"\(([^()]{3,60})\)", cleaned_raw):
        inner = m.group(1).strip()
        if _PAREN_YEAR_RE.fullmatch(f"({inner})"):
            continue
        low = inner.lower()
        if any(kw in low for kw in _NOISE_BRACKET_KEYWORDS):
            continue
        if inner.count(",") >= 2:
            continue
        # Strip trailing romanized brackets or special angle brackets if any
        inner_clean = re.sub(r"[ᐸ<][^ᐳ>]*[ᐳ>]", "", inner).strip()
        if inner_clean:
            _add(_clean_single_segment(inner_clean))

    # 2. Split on "|" and " / " (bilingual Korean/English, Hindi clickbait + English title, etc.)
    major_parts = [p.strip() for p in re.split(r"\s*[|｜]\s*|\s+/\s+", cleaned_raw) if p.strip()]
    for part in major_parts:
        # Remove parenthesized sub-titles from the outer segment to expose the clean English title
        # e.g. "Mandara (Mandala)" -> "Mandara", "Village of Haze (Angemaeul)" -> "Village of Haze"
        without_parens = re.sub(r"\([^()]*\)", " ", part)
        outer_clean = _clean_single_segment(without_parens)
        if outer_clean:
            _add(outer_clean)

        # Also check dash sub-segments ("SHOCKING Truth... - BLACK FRIDAY", "Raju Gari Gadhi 3 - South Superhit...")
        dash_subs = [d.strip() for d in re.split(r"\s+[-–—]\s+", without_parens) if d.strip()]
        if len(dash_subs) >= 2:
            for sub in dash_subs:
                sub_clean = _clean_single_segment(sub)
                if sub_clean:
                    _add(sub_clean)

        full_clean = _clean_single_segment(part)
        if full_clean:
            _add(full_clean)

    return candidates, year


def canonicalize_for_match(title: str) -> str:
    """Lowercase alphanumeric normalization for rapidfuzz comparison."""
    cleaned = re.sub(r"[^\w\s]", " ", title.casefold())
    return re.sub(r"\s+", " ", cleaned).strip()


def is_runtime_within_tolerance(
    duration_seconds: int,
    runtime_minutes: int | None,
    tolerance: float = 0.10,
) -> bool:
    """Validate that YouTube duration falls within ±tolerance (default ±10%) of IMDb runtimeMinutes."""
    if runtime_minutes is None or runtime_minutes <= 0 or duration_seconds <= 0:
        return False
    imdb_seconds = runtime_minutes * 60
    return abs(duration_seconds - imdb_seconds) <= (imdb_seconds * tolerance) + 1e-6


def compute_runtime_verification(
    duration_seconds: int,
    official_runtime_minutes: int | None,
    imdb_id: str | None,
    tolerance: float = 0.15,
) -> tuple[float | None, bool]:
    """Return (runtime_diff_pct, runtime_verified) comparing YouTube length against official runtime."""
    if not official_runtime_minutes or official_runtime_minutes <= 0 or duration_seconds <= 0:
        return None, False
    yt_min = duration_seconds / 60.0
    diff_pct = round(((yt_min - official_runtime_minutes) / official_runtime_minutes) * 100.0, 1)
    is_canonical = bool(imdb_id and str(imdb_id).startswith("tt"))
    verified = is_canonical and (abs(diff_pct) <= tolerance * 100.0 + 1e-6)
    return diff_pct, verified


@dataclass(frozen=True)
class IMDbCandidate:
    imdb_id: str
    title: str
    original_title: str | None
    year: int | None
    runtime_minutes: int | None
    genres: list[str]
    imdb_rating: float | None = None
    imdb_votes: int = 0


@dataclass(frozen=True)
class MatchResult:
    candidate: IMDbCandidate
    confidence: float


def score_candidate(
    cleaned_title: str,
    extracted_year: int | None,
    duration_seconds: int,
    candidate: IMDbCandidate,
    runtime_tolerance: float = 0.10,
) -> float | None:
    """Compute a 0-100 match confidence score, or None if runtime falls outside tolerance."""
    if not cleaned_title.strip():
        return None
    if not is_runtime_within_tolerance(duration_seconds, candidate.runtime_minutes, runtime_tolerance):
        return None

    q = canonicalize_for_match(cleaned_title)
    titles_to_check = [canonicalize_for_match(candidate.title)]
    if candidate.original_title and candidate.original_title != candidate.title:
        titles_to_check.append(canonicalize_for_match(candidate.original_title))

    base_score = 0.0
    exact_match = False
    for target in titles_to_check:
        if not target:
            continue
        if q == target:
            exact_match = True
            score = 100.0
        else:
            score = max(
                float(fuzz.ratio(q, target)),
                float(fuzz.token_sort_ratio(q, target)),
            )
        if score > base_score:
            base_score = score

    # Year alignment adjustment
    if extracted_year is not None and candidate.year is not None:
        diff = abs(extracted_year - candidate.year)
        if diff == 0:
            base_score += 8.0
        elif diff == 1:
            base_score += 4.0
        else:
            base_score -= 25.0
    elif extracted_year is None and base_score >= 88.0:
        base_score += min(4.0, math.log10(max(0, candidate.imdb_votes) + 1))

    # Runtime closeness tiebreaker
    if candidate.runtime_minutes:
        imdb_seconds = candidate.runtime_minutes * 60
        rel_diff = abs(duration_seconds - imdb_seconds) / imdb_seconds
        if rel_diff <= 0.03:
            base_score += 2.0

    if not exact_match and extracted_year is None and len(q) <= 6:
        base_score -= 6.0

    return round(max(0.0, min(100.0, base_score)), 2)


def match_upload_against_candidates(
    cleaned_title: str,
    extracted_year: int | None,
    duration_seconds: int,
    candidates: list[IMDbCandidate],
    min_confidence: float = 82.0,
    runtime_tolerance: float = 0.10,
) -> MatchResult | None:
    """Find the highest-scoring IMDb candidate above min_confidence and within runtime tolerance."""
    best: MatchResult | None = None
    for cand in candidates:
        conf = score_candidate(
            cleaned_title=cleaned_title,
            extracted_year=extracted_year,
            duration_seconds=duration_seconds,
            candidate=cand,
            runtime_tolerance=runtime_tolerance,
        )
        if conf is None or conf < min_confidence:
            continue
        if best is None or conf > best.confidence or (
            conf == best.confidence and cand.imdb_votes > best.candidate.imdb_votes
        ):
            best = MatchResult(candidate=cand, confidence=conf)
    return best


def _row_to_candidate(row: sqlite3.Row) -> IMDbCandidate:
    try:
        genres = json.loads(row["genres"] or "[]")
    except json.JSONDecodeError:
        genres = []
    return IMDbCandidate(
        imdb_id=row["imdb_id"],
        title=row["title"],
        original_title=row["original_title"],
        year=row["year"],
        runtime_minutes=row["runtime_minutes"],
        genres=genres,
        imdb_rating=row["imdb_rating"],
        imdb_votes=int(row["imdb_votes"] or 0),
    )


def _fetch_imdb_candidates(
    conn: sqlite3.Connection,
    cleaned_title: str,
    extracted_year: int | None,
    duration_seconds: int,
    tolerance: float = 0.10,
    limit: int = 60,
    allow_year_only_fallback: bool = True,
) -> list[IMDbCandidate]:
    """Retrieve plausible candidates from imdb_reference using exact title index + FTS5 + runtime bounds."""
    if not cleaned_title:
        return []
    pad = tolerance + 0.02
    min_min = max(1, int((duration_seconds / 60.0) * (1.0 - pad)))
    max_min = int((duration_seconds / 60.0) * (1.0 + pad)) + 1

    norm = canonicalize_for_match(cleaned_title)
    seen_ids: set[str] = set()
    rows: list[sqlite3.Row] = []

    if norm:
        exact_rows = conn.execute(
            """
            SELECT * FROM imdb_reference
            WHERE norm_title = ?
              AND runtime_minutes BETWEEN ? AND ?
            ORDER BY imdb_votes DESC
            LIMIT 30
            """,
            (norm, min_min, max_min),
        ).fetchall()
        for r in exact_rows:
            seen_ids.add(r["imdb_id"])
            rows.append(r)

    fts_query = build_fts_query(cleaned_title)
    if fts_query:
        fts_rows = conn.execute(
            """
            SELECT r.*
            FROM imdb_reference_fts f
            JOIN imdb_reference r ON r.imdb_id = f.imdb_id
            WHERE imdb_reference_fts MATCH ?
              AND r.runtime_minutes BETWEEN ? AND ?
            ORDER BY r.imdb_votes DESC
            LIMIT ?
            """,
            (fts_query, min_min, max_min, limit),
        ).fetchall()
        for r in fts_rows:
            if r["imdb_id"] not in seen_ids:
                seen_ids.add(r["imdb_id"])
                rows.append(r)

    if not rows and allow_year_only_fallback and extracted_year is not None:
        yr_rows = conn.execute(
            """
            SELECT * FROM imdb_reference
            WHERE year BETWEEN ? AND ?
              AND runtime_minutes BETWEEN ? AND ?
            ORDER BY imdb_votes DESC
            LIMIT ?
            """,
            (extracted_year - 1, extracted_year + 1, min_min, max_min, limit * 2),
        ).fetchall()
        rows.extend(yr_rows)

    return [_row_to_candidate(r) for r in rows]


def _match_two_part_split(
    conn: sqlite3.Connection,
    cleaned_title: str,
    extracted_year: int | None,
    duration_seconds: int,
) -> MatchResult | None:
    """Match an exact title that YouTube uploaded as Part 1/2 (e.g., Gangs of Wasseypur 161m vs 321m combined)."""
    norm = canonicalize_for_match(cleaned_title)
    if not norm or len(norm) < 5:
        return None
    doubled_min = (duration_seconds / 60.0) * 2.0
    min_min = int(doubled_min * 0.90)
    max_min = int(doubled_min * 1.10) + 1

    rows = conn.execute(
        """
        SELECT * FROM imdb_reference
        WHERE norm_title = ?
          AND runtime_minutes BETWEEN ? AND ?
        ORDER BY imdb_votes DESC
        LIMIT 10
        """,
        (norm, min_min, max_min),
    ).fetchall()
    for r in rows:
        cand = _row_to_candidate(r)
        if extracted_year is not None and cand.year is not None and abs(extracted_year - cand.year) <= 1:
            return MatchResult(candidate=cand, confidence=95.0)
        if extracted_year is None and cand.imdb_votes >= 15000:
            return MatchResult(candidate=cand, confidence=92.0)
    return None


def cleanup_orphaned_fallback_movie(conn: sqlite3.Connection, old_imdb_id: str | None) -> None:
    """Remove a synthetic yt:... movie row once no upload references it."""
    if not old_imdb_id or not old_imdb_id.startswith("yt:"):
        return
    remaining = conn.execute(
        "SELECT COUNT(*) FROM youtube_uploads WHERE imdb_id = ?", (old_imdb_id,)
    ).fetchone()[0]
    if remaining == 0:
        conn.execute("DELETE FROM movies_fts WHERE imdb_id = ?", (old_imdb_id,))
        conn.execute("DELETE FROM movies WHERE imdb_id = ?", (old_imdb_id,))


def auto_match_uploads(
    conn: sqlite3.Connection,
    min_confidence: float = 82.0,
    log_cb: Any = None,
) -> dict[str, int]:
    """Match unmatched/fallback uploads against local imdb_reference using multi-candidate + runtime verification."""
    ref_count = conn.execute("SELECT COUNT(*) FROM imdb_reference").fetchone()[0]
    if ref_count == 0:
        if log_cb:
            log_cb("Skipping local IMDb auto-match: imdb_reference table is empty.")
        return {"checked": 0, "matched": 0}

    uploads = conn.execute(
        """
        SELECT video_id, imdb_id, raw_title, cleaned_title, extracted_year, duration_seconds, description, thumbnail_url
        FROM youtube_uploads
        WHERE match_status IN ('unmatched', 'fallback')
          AND (imdb_id IS NULL OR imdb_id LIKE 'yt:%')
          AND is_available = 1
        """
    ).fetchall()

    checked = 0
    matched = 0
    now = utc_now_iso()

    for up in uploads:
        checked += 1
        title_candidates, year = extract_title_candidates(up["raw_title"])
        if not title_candidates and up["cleaned_title"]:
            title_candidates = [str(up["cleaned_title"])]
        if year is None:
            year = up["extracted_year"]
        if year is None and up["description"]:
            _desc_tags, desc_year = extract_description_hints(up["description"])
            if desc_year is not None:
                year = desc_year
        if not title_candidates:
            continue

        dur_sec = int(up["duration_seconds"])
        primary = title_candidates[0]
        result: MatchResult | None = None

        # Pass 1: Primary title at strict ±10% runtime
        cands_10 = _fetch_imdb_candidates(conn, primary, year, dur_sec, tolerance=0.10)
        result = match_upload_against_candidates(
            cleaned_title=primary,
            extracted_year=year,
            duration_seconds=dur_sec,
            candidates=cands_10,
            min_confidence=min_confidence,
            runtime_tolerance=0.10,
        )

        # Pass 2: Primary title at ±18% runtime ONLY for exact normalized titles or exact year hits
        if not result:
            cands_18 = _fetch_imdb_candidates(conn, primary, year, dur_sec, tolerance=0.18)
            norm_q = canonicalize_for_match(primary)
            filtered_wide = [
                c
                for c in cands_18
                if canonicalize_for_match(c.title) == norm_q
                or (c.original_title and canonicalize_for_match(c.original_title) == norm_q)
                or (year is not None and c.year == year)
            ]
            result = match_upload_against_candidates(
                cleaned_title=primary,
                extracted_year=year,
                duration_seconds=dur_sec,
                candidates=filtered_wide,
                min_confidence=max(90.0, min_confidence),
                runtime_tolerance=0.18,
            )

        # Pass 3: Secondary candidate phrases (Korean '/' English half, Hindi clickbait segment #2,
        # dubbed parenthesized original titles, dash segments) verified strictly against public IMDb runtime!
        if not result and len(title_candidates) > 1:
            best_sec: MatchResult | None = None
            for sec_title in title_candidates[1:7]:
                sec_norm = canonicalize_for_match(sec_title)
                if len(sec_norm) < 4:
                    continue
                sec_tol = 0.16 if year is not None else 0.12
                sec_cands = _fetch_imdb_candidates(
                    conn,
                    sec_title,
                    year,
                    dur_sec,
                    tolerance=sec_tol,
                    limit=30,
                    allow_year_only_fallback=False,
                )
                sec_res = match_upload_against_candidates(
                    cleaned_title=sec_title,
                    extracted_year=year,
                    duration_seconds=dur_sec,
                    candidates=sec_cands,
                    min_confidence=92.0,
                    runtime_tolerance=sec_tol,
                )
                if sec_res and (
                    best_sec is None
                    or sec_res.confidence > best_sec.confidence
                    or (
                        sec_res.confidence == best_sec.confidence
                        and sec_res.candidate.imdb_votes > best_sec.candidate.imdb_votes
                    )
                ):
                    best_sec = sec_res
            result = best_sec

        # Pass 4: Exact 2-part split check (e.g., Gangs of Wasseypur Part 1 161m vs IMDb 321m combined)
        if not result:
            result = _match_two_part_split(conn, primary, year, dur_sec)

        if not result:
            continue

        cand = result.candidate
        old_imdb_id = up["imdb_id"]

        conn.execute(
            """
            INSERT INTO movies (
                imdb_id, title, original_title, year, runtime_minutes,
                imdb_rating, imdb_votes, genres, synopsis, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(imdb_id) DO UPDATE SET
                title = excluded.title,
                original_title = COALESCE(excluded.original_title, movies.original_title),
                year = COALESCE(excluded.year, movies.year),
                runtime_minutes = COALESCE(excluded.runtime_minutes, movies.runtime_minutes),
                imdb_rating = COALESCE(excluded.imdb_rating, movies.imdb_rating),
                imdb_votes = CASE
                    WHEN excluded.imdb_votes > movies.imdb_votes THEN excluded.imdb_votes
                    ELSE movies.imdb_votes
                END,
                genres = CASE
                    WHEN movies.genres = '[]' OR movies.genres IS NULL THEN excluded.genres
                    ELSE movies.genres
                END,
                synopsis = COALESCE(movies.synopsis, excluded.synopsis),
                updated_at = excluded.updated_at
            """,
            (
                cand.imdb_id,
                cand.title,
                cand.original_title,
                cand.year,
                cand.runtime_minutes,
                cand.imdb_rating,
                cand.imdb_votes,
                json.dumps(cand.genres, ensure_ascii=False),
                (up["description"] or "")[:1200] or None,
                now,
            ),
        )
        conn.execute(
            """
            UPDATE youtube_uploads
            SET imdb_id = ?, match_confidence = ?, match_status = 'auto',
                cleaned_title = ?, extracted_year = ?
            WHERE video_id = ?
            """,
            (cand.imdb_id, result.confidence, primary, year, up["video_id"]),
        )
        cleanup_orphaned_fallback_movie(conn, old_imdb_id)
        sync_movie_fts(conn, cand.imdb_id)
        matched += 1
        if log_cb and matched <= 40:
            log_cb(
                f"IMDb matched '{up['raw_title'][:55]}' -> {cand.title} ({cand.year}) "
                f"[{cand.imdb_id}] ({result.confidence:.1f}%)"
            )

    conn.commit()
    if log_cb and matched > 40:
        log_cb(f"...and {matched - 40} more uploads matched against IMDb.")
    return {"checked": checked, "matched": matched}


def promote_unmatched_uploads(
    conn: sqlite3.Connection,
    log_cb: Any = None,
) -> int:
    """Promote remaining unmatched legal uploads into fallback catalog entries (yt:<video_id>) so none stay hidden."""
    uploads = conn.execute(
        """
        SELECT video_id, raw_title, cleaned_title, extracted_year,
               duration_seconds, description, thumbnail_url
        FROM youtube_uploads
        WHERE imdb_id IS NULL
          AND match_status = 'unmatched'
          AND is_available = 1
        """
    ).fetchall()

    promoted = 0
    now = utc_now_iso()
    for up in uploads:
        vid = str(up["video_id"])
        synth_id = f"yt:{vid}"
        cleaned, year = normalize_youtube_title(up["raw_title"])
        title = cleaned or up["cleaned_title"] or up["raw_title"]
        year = year if year is not None else up["extracted_year"]
        runtime_minutes = max(1, round(int(up["duration_seconds"]) / 60))
        synopsis = (up["description"] or "").strip()[:1200] or None

        conn.execute(
            """
            INSERT INTO movies (
                imdb_id, title, original_title, year, runtime_minutes,
                imdb_rating, imdb_votes, genres, synopsis, poster_url, updated_at
            ) VALUES (?, ?, ?, ?, ?, NULL, 0, '[]', ?, ?, ?)
            ON CONFLICT(imdb_id) DO UPDATE SET
                title = excluded.title,
                year = COALESCE(excluded.year, movies.year),
                runtime_minutes = excluded.runtime_minutes,
                synopsis = COALESCE(movies.synopsis, excluded.synopsis),
                poster_url = COALESCE(movies.poster_url, excluded.poster_url),
                updated_at = excluded.updated_at
            """,
            (
                synth_id,
                title,
                title,
                year,
                runtime_minutes,
                synopsis,
                up["thumbnail_url"],
                now,
            ),
        )
        conn.execute(
            """
            UPDATE youtube_uploads
            SET imdb_id = ?, match_status = 'fallback', cleaned_title = ?, extracted_year = ?
            WHERE video_id = ?
            """,
            (synth_id, title, year, vid),
        )
        sync_movie_fts(conn, synth_id)
        promoted += 1

    conn.commit()
    if log_cb and promoted > 0:
        log_cb(f"Promoted {promoted} unmatched legal uploads using YouTube thumbnails & descriptions.")
    return promoted
