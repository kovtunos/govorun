"""Expand Roman centuries only in the text sent to the speech model."""
import re

# The numeral must be a whole token in canonical subtractive notation (1–3999).
# Match the noun in a lookahead so its spelling, case and stress survive intact.
_CENTURY = re.compile(
    r"(?<![\w/–—-])(?=[MDCLXVI])M{0,3}(?:CM|CD|D?C{0,3})"
    r"(?:XC|XL|L?X{0,3})(?:IX|IV|V?I{0,3})"
    r"(?=[^\S\n]+(?i:в\+?ек(?P<ending>\+?[аеу]|\+?ом)?)(?![\w+]))"
)
# Bare «век» can start a new subject after a monarch's regnal number.
# Only expand it at a clause boundary or after an explicit century cue.
_BARE_CONTEXT = re.compile(
    r"(?:^|[.!?:;,(«—]|\b(?:в|на|про|это|наступил|начался|закончился|завершился))\s*\Z",
    re.IGNORECASE,
)
_ROMAN = dict(zip("IVXLCDM", (1, 5, 10, 50, 100, 500, 1000)))
_SMALL = ("_ первый второй третий четвёртый пятый шестой седьмой восьмой девятый десятый "
          "одиннадцатый двенадцатый тринадцатый четырнадцатый пятнадцатый шестнадцатый "
          "семнадцатый восемнадцатый девятнадцатый").split()
# At each place use the cardinal before a lower digit, otherwise the ordinal.
_PLACES = (
    (1000, ("", "тысяча", "две тысячи", "три тысячи"),
     "_ тысячный двухтысячный трёхтысячный".split()),
    (100, "_ сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот".split(),
     "_ сотый двухсотый трёхсотый четырёхсотый пятисотый шестисотый семисотый восьмисотый девятисотый".split()),
    (10, "_ _ двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто".split(),
     "_ _ двадцатый тридцатый сороковой пятидесятый шестидесятый семидесятый восьмидесятый девяностый".split()),
)
_HARD = {"а": "ого", "е": "ом", "у": "ому", "ом": "ым"}
_THIRD = {"а": "третьего", "е": "третьем", "у": "третьему", "ом": "третьим"}


def _ordinal(match: re.Match[str]) -> str:
    ending = match["ending"]
    if not ending and not _BARE_CONTEXT.search(match.string, 0, match.start()):
        return match.group()
    value = previous = 0
    for letter in reversed(match.group()):
        digit = _ROMAN[letter]
        value += -digit if digit < previous else digit
        previous = digit

    words = []
    for place, cardinals, ordinals in _PLACES:
        if value < 20:
            break
        digit, value = divmod(value, place)
        if digit:
            words.append((cardinals if value else ordinals)[digit])
    if value:
        words.append(_SMALL[value])
    if ending:
        ending = ending.lower().lstrip("+")
        last = words[-1]
        words[-1] = _THIRD[ending] if last == "третий" else last[:-2] + _HARD[ending]
    return " ".join(words)


def expand_centuries(text: str) -> str:
    return _CENTURY.sub(_ordinal, text)
