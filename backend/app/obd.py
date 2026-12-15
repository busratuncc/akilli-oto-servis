import re
from dataclasses import dataclass


DIGITS = dict(zip(("sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"), "0123456789"))
PREFIXES = {"pe": "P", "be": "B", "ce": "C", "yu": "U", "p": "P", "b": "B", "c": "C", "u": "U"}
HEX_LETTERS = {"a": "A", "be": "B", "ce": "C", "de": "D", "e": "E", "fe": "F", "ef": "F"}
HEX_LETTERS.update({letter: letter.upper() for letter in "abcdef"})

SEPARATOR = r"[ \t,.\-\u2013\u2014]*"
CODE_CUE = r"(?:(?:h?arıza|hata)\s+kodu|O[ \t]*BD(?:[- ]?II|[- ]?2)?(?:\s+kodu)?)"
LETTER_WORD = r"(?:[ \t]+harfi\b)?"
UNCLEAR_PREFIX = r"(?:bey|bu|ve|o|hu)"
DIGIT = rf"(?:[0-9]|{'|'.join(DIGITS)})"
FIRST_DIGIT = r"(?:[0-3]|sıfır|bir|iki|üç)"
HEX = rf"(?:{DIGIT}|{'|'.join(HEX_LETTERS)})"
CODE_PREFIX = rf"(?:{'|'.join(PREFIXES)})"


def _characters(first: str, rest: str) -> str:
    return SEPARATOR.join([f"({first})"] + [f"({rest})"] * 3)


CODE = re.compile(
    rf"\b({CODE_PREFIX}){LETTER_WORD}{SEPARATOR}{_characters(FIRST_DIGIT, HEX)}\b"
    rf"(?![ \t,\-\u2013\u2014]+{DIGIT}\b)",
    re.IGNORECASE,
)
SPELLED_U = re.compile(
    rf"(\b{CODE_CUE}\b[ \t:.,-]*)(?:uşak|urfa)\b{LETTER_WORD}{SEPARATOR}"
    rf"{_characters(FIRST_DIGIT, HEX)}\b(?![ \t,\-\u2013\u2014]+{DIGIT}\b)",
    re.IGNORECASE,
)
CANONICAL_CODE = re.compile(r"\b[PBCU][0-3][0-9A-F]{3}\b", re.IGNORECASE)
NUMBER_WITH_CUE = re.compile(
    rf"\b{CODE_CUE}\b(?:[ \t]+olarak\b)?[ \t:.,-]*"
    rf"(?:(?P<unclear_prefix>{UNCLEAR_PREFIX}{LETTER_WORD}|[^\W\d_]{{1,3}}[ \t]+harfi)\b[ \t,.-]+)?"
    rf"(?P<after>{_characters(FIRST_DIGIT, HEX)})\b(?![ \t,\-\u2013\u2014]+{DIGIT}\b)"
    rf"|\b(?:(?P<unclear_before>{UNCLEAR_PREFIX}[ \t]+harfi)\b[ \t,.-]+)?"
    rf"(?<!\d[.,\-\u2013\u2014])"
    rf"(?P<before>{_characters(FIRST_DIGIT, HEX)})\b[ \t:,-]+\b{CODE_CUE}\b",
    re.IGNORECASE,
)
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


def unresolved_codes(text: str, *, isolated: bool = False) -> list[UnresolvedCode]:
    if isolated and (match := ISOLATED_CODE.fullmatch(text)):
        start = match.start("prefix") if match["prefix"] else match.start("suffix")
        return [UnresolvedCode(start, match.end("suffix"), _code_suffix(match["suffix"]), bool(match["prefix"]))]

    candidates = []
    known = [match.span() for pattern in (CODE, SPELLED_U) for match in pattern.finditer(text)]
    for match in NUMBER_WITH_CUE.finditer(text):
        group = "after" if match["after"] is not None else "before"
        start, end = match.span(group)
        uncertain = "unclear_prefix" if group == "after" else "unclear_before"
        if match[uncertain]:
            start = match.start(uncertain)
        if any(start < code_end and end > code_start for code_start, code_end in known):
            continue
        candidates.append(UnresolvedCode(start, end, _code_suffix(match[group]), bool(match[uncertain])))
    return candidates
