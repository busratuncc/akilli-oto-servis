import re
from dataclasses import dataclass


DIGITS = dict(zip(("sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"), "0123456789"))
PREFIXES = {"pe": "P", "be": "B", "ce": "C", "yu": "U", "p": "P", "b": "B", "c": "C", "u": "U"}
HEX_LETTERS = {"a": "A", "be": "B", "ce": "C", "de": "D", "e": "E", "fe": "F", "ef": "F"}
HEX_LETTERS.update({letter: letter.upper() for letter in "abcdef"})

SEPARATOR = r"[ \t,.\-\u2013\u2014]*"
CODE_CUE = r"(?:(?:h?arıza|hata)\s+kod(?:u|ları)|O[ \t]*BD(?:[- ]?II|[- ]?2)?(?:\s+kod(?:u|ları))?)"
LETTER_WORD = r"(?:[ \t]+harfi\b)?"
UNCLEAR_PREFIX = r"(?:bey|bu|ve|o|hu)"
DIGIT = rf"(?:[0-9]|{'|'.join(DIGITS)})"
FIRST_DIGIT = r"(?:[0-3]|sıfır|bir|iki|üç)"
HEX = rf"(?:{DIGIT}|{'|'.join(HEX_LETTERS)})"
CODE_PREFIX = rf"(?:{'|'.join(PREFIXES)})"
LIST_SEPARATOR = r"(?:[ \t]*[,;/][ \t]*(?:(?:ve|ile)[ \t]+)?|[ \t]+(?:ve|ile)[ \t]+)"
CODE_END = rf"\b(?![ \t\-\u2013\u2014]+{DIGIT}\b|,[ \t]*{DIGIT}\b(?![ \t,\-]+{DIGIT}\b))"


def _characters(first: str, rest: str) -> str:
    return SEPARATOR.join([f"({first})"] + [f"({rest})"] * 3)


CODE = re.compile(
    rf"\b({CODE_PREFIX}){LETTER_WORD}{SEPARATOR}{_characters(FIRST_DIGIT, HEX)}{CODE_END}",
    re.IGNORECASE,
)
SPELLED_U = re.compile(
    rf"(\b{CODE_CUE}\b[ \t:.,-]*)(?:uşak|urfa)\b{LETTER_WORD}{SEPARATOR}"
    rf"{_characters(FIRST_DIGIT, HEX)}{CODE_END}",
    re.IGNORECASE,
)
CANONICAL_CODE = re.compile(r"\b[PBCU][0-3][0-9A-F]{3}\b", re.IGNORECASE)
CODE_LIST_CUE = re.compile(rf"\b{CODE_CUE}\b(?:[ \t]+olarak\b)?[ \t:.,-]*", re.IGNORECASE)
CODE_LIST_SEPARATOR = re.compile(LIST_SEPARATOR, re.IGNORECASE)
CODE_FRAGMENT = re.compile(
    rf"(?:(?P<prefix>{UNCLEAR_PREFIX}{LETTER_WORD}|[^\W\d_]{{1,3}}[ \t]+harfi)\b[ \t,.-]+)?"
    rf"(?P<suffix>{_characters(FIRST_DIGIT, HEX)}){CODE_END}",
    re.IGNORECASE,
)
NUMBER_BEFORE_CUE = re.compile(
    rf"\b(?:(?P<prefix>{UNCLEAR_PREFIX}[ \t]+harfi)\b[ \t,.-]+)?"
    rf"(?<!\d[.,\-\u2013\u2014])(?P<suffix>{_characters(FIRST_DIGIT, HEX)})"
    rf"\b(?=[ \t:,-]+\b{CODE_CUE}\b)",
    re.IGNORECASE,
)
NON_CODE_UNIT = re.compile(r"[ \t]+(?:km|kilometre\w*|TL|lira|devir|rpm)\b", re.IGNORECASE)
ISOLATED_CODE = re.compile(
    rf"[ \t]*(?:(?P<prefix>{UNCLEAR_PREFIX})\b[ \t,.-]+)?"
    rf"(?P<suffix>{_characters(FIRST_DIGIT, HEX)})[ \t.!?]*",
    re.IGNORECASE,
)
CHARACTERS = DIGITS | HEX_LETTERS


@dataclass(frozen=True)
class UnresolvedCode:
    start: int
    end: int
    suffix: str
    has_unclear_prefix: bool = False


def _character(value: str) -> str:
    folded = value.translate(str.maketrans("Iİ", "ıi")).lower()
    return CHARACTERS.get(folded, folded.upper())


def normalize_codes(text: str) -> str:
    text = CODE.sub(
        lambda match: PREFIXES[match[1].lower()] + "".join(_character(value) for value in match.groups()[1:]),
        text,
    )
    return SPELLED_U.sub(
        lambda match: match[1] + "U" + "".join(_character(value) for value in match.groups()[1:]),
        text,
    )


def extract_codes(text: str) -> set[str]:
    return {code.upper() for code in CANONICAL_CODE.findall(normalize_codes(text))}


def _code_suffix(fragment: str) -> str:
    return "".join(_character(value) for value in re.findall(HEX, fragment, flags=re.IGNORECASE))


def _unresolved_fragment(match: re.Match[str]) -> UnresolvedCode:
    return UnresolvedCode(match.start(), match.end("suffix"), _code_suffix(match["suffix"]), bool(match["prefix"]))


def unresolved_codes(text: str, *, isolated: bool = False) -> list[UnresolvedCode]:
    if isolated and (match := ISOLATED_CODE.fullmatch(text)):
        start = match.start("prefix") if match["prefix"] else match.start("suffix")
        return [UnresolvedCode(start, match.end("suffix"), _code_suffix(match["suffix"]), bool(match["prefix"]))]

    known = {match.start(): match.end() for pattern in (CODE, SPELLED_U) for match in pattern.finditer(text)}
    candidates: dict[int, UnresolvedCode] = {}
    for match in NUMBER_BEFORE_CUE.finditer(text):
        if any(match.start() < end and match.end() > start for start, end in known.items()):
            continue
        candidates[match.start()] = _unresolved_fragment(match)

    # Follow each list until a phrase stops looking like a code. Known codes can anchor
    # a list even when Whisper left the prefix off one of the neighbouring entries.
    starts = {cue.end() for cue in CODE_LIST_CUE.finditer(text)}
    starts.update(known)
    if isolated and (known or CODE_LIST_CUE.search(text)):
        starts.add(len(text) - len(text.lstrip()))
    visited = set()
    for position in sorted(starts):
        while position not in visited:
            visited.add(position)
            end = known.get(position)
            if end is None:
                match = CODE_FRAGMENT.match(text, position)
                if not match or NON_CODE_UNIT.match(text, match.end()):
                    break
                candidate = _unresolved_fragment(match)
                if not any(position < known_end and candidate.end > known_start for known_start, known_end in known.items()):
                    candidates[position] = candidate
                end = candidate.end
            separator = CODE_LIST_SEPARATOR.match(text, end)
            if not separator:
                break
            position = separator.end()
    ordered = []
    for candidate in sorted(candidates.values(), key=lambda item: item.start):
        if not ordered or ordered[-1].end <= candidate.start:
            ordered.append(candidate)
    return ordered
