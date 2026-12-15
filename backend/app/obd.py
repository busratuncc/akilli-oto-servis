import re
from dataclasses import dataclass


DIGITS = dict(zip(("sıfır", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"), "0123456789"))
PREFIXES = {"pe": "P", "be": "B", "ce": "C", "yu": "U", "p": "P", "b": "B", "c": "C", "u": "U"}
HEX_LETTERS = {"a": "A", "be": "B", "ce": "C", "de": "D", "e": "E", "fe": "F", "ef": "F"}
HEX_LETTERS.update({letter: letter.upper() for letter in "abcdef"})

SEPARATOR = r"[ \t,.\-\u2013\u2014]*"
CODE_CUE = r"(?:(?:arıza|hata)\s+kodu|OBD(?:[- ]?II|[- ]?2)?(?:\s+kodu)?)"
DIGIT = rf"(?:[0-9]|{'|'.join(DIGITS)})"
FIRST_DIGIT = r"(?:[0-3]|sıfır|bir|iki|üç)"
HEX = rf"(?:{DIGIT}|{'|'.join(HEX_LETTERS)})"
CODE_PREFIX = rf"(?:{'|'.join(PREFIXES)})"


def _characters(first: str, rest: str) -> str:
    return SEPARATOR.join([f"({first})"] + [f"({rest})"] * 3)


CODE = re.compile(
    rf"\b({CODE_PREFIX}){SEPARATOR}{_characters(FIRST_DIGIT, HEX)}\b"
    rf"(?![ \t,\-\u2013\u2014]+{DIGIT}\b)",
    re.IGNORECASE,
)
CANONICAL_CODE = re.compile(r"\b[PBCU][0-3][0-9A-F]{3}\b", re.IGNORECASE)
NUMBER_WITH_CUE = re.compile(
    rf"\b{CODE_CUE}\b[ \t:,-]*(?:(?P<unclear_prefix>bey|bu|ve)\b[ \t,.-]+)?"
    rf"(?P<after>{_characters(FIRST_DIGIT, DIGIT)})\b(?![ \t,\-\u2013\u2014]+{DIGIT}\b)"
    rf"|\b(?<!\d[.,\-\u2013\u2014])(?P<before>{_characters(FIRST_DIGIT, DIGIT)})\b[ \t:,-]+\b{CODE_CUE}\b",
    re.IGNORECASE,
)
CHARACTERS = DIGITS | HEX_LETTERS


@dataclass(frozen=True)
class UnresolvedCode:
    start: int
    end: int
    digits: str


def _character(value: str) -> str:
    folded = value.translate(str.maketrans("Iİ", "ıi")).lower()
    return CHARACTERS.get(folded, folded.upper())


def normalize_codes(text: str) -> str:
    return CODE.sub(
        lambda match: PREFIXES[match[1].lower()] + "".join(_character(value) for value in match.groups()[1:]),
        text,
    )


def extract_codes(text: str) -> set[str]:
    return {code.upper() for code in CANONICAL_CODE.findall(normalize_codes(text))}


def unresolved_codes(text: str) -> list[UnresolvedCode]:
    candidates = []
    known = [match.span() for match in CODE.finditer(text)]
    for match in NUMBER_WITH_CUE.finditer(text):
        group = "after" if match["after"] is not None else "before"
        start, end = match.span(group)
        if any(code_start <= start < code_end for code_start, code_end in known):
            continue
        values = re.findall(DIGIT, match[group], flags=re.IGNORECASE)
        if match["unclear_prefix"]:
            start = match.start("unclear_prefix")
        candidates.append(UnresolvedCode(start, end, "".join(_character(value) for value in values)))
    return candidates
