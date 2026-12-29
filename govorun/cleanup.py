"""Conservative, offline cleanup of pasted article text for reading aloud."""

import re


_BRACKET = re.compile(r'(?<![A-Za-z0-9_])\[[1-9][0-9]{0,2}\]|\[\^[\w-]+\]')
# A lowercase Cyrillic word or closing quotation mark is stronger evidence than
# an arbitrary alphanumeric suffix (CO2, XII1, etc.). Require document evidence too.
_BARE = re.compile(r'(?:(?<=[а-яё][а-яё])|(?<=[»”)]))([1-9][0-9]{0,2})(?!\.\w)(?=$|[.,;:!?\s\\*])')
_STAR = r'(?:\\?\*)+'
_STAR_DEF = re.compile(r'^[«‘]?(' + _STAR + r')(?=\s|Цит\.\s*по:)')
_STAR_CALL = re.compile(r'(?<=[\w»)])(' + _STAR + r')(?=$|[\s.,;:!?])')
_DEFINITION = re.compile(r'^\[(?:\^[\w-]+|\d+)\]:\s*\S')
_NOTE_ENTRY = re.compile(r'^(?:(?P<bracket>\[\^?[\w-]+\]:?)\s+\S|(?P<number>\d+[.)])\s+\S'
                         r'|(?P<bullet>[-*+])\s+\S|(?P<url>https?://\S+$)|(?P<link>\[[^]]+\]\([^\n]*\)$))')
_NOTE_HEADING = re.compile(r'^(?:#{1,6}\s+)?(?:примечания|сноски|источники|список литературы|библиография):?$', re.I)
_TAG_LINK = re.compile(r'^[-*+]\s+\[[^]]+\]\(')
_FOOTER = re.compile(r'^[-*]\s+(?:HTML original:|LLMS guide:)|^\[[^]]*\]\([^()]*[?&]_format=llms\b[^()]*\)$')
_QUOTE = re.compile(r'^ {0,3}(?:>[ \t]?)+')
_COMPARISON = re.compile(r'^ {0,3}>\s*=?\s*[-+]?\d+(?:[.,]\d+)?(?:\s|$)')
_DECORATION = re.compile(r'(?<![\w\\])(?P<mark>\*{1,3}|_{1,3})(?!\s)(.+?)(?<![\s\\])(?P=mark)(?!\w)')
_BRACKETS = re.compile(r'\\.|[\[\]]')


def _links(line: str) -> str:
    """Keep labels; balance parentheses in destinations, including citation URLs."""
    if '](' not in line:
        return line
    parts = []
    openings = []
    start = pos = 0
    for match in _BRACKETS.finditer(line):
        if match.start() < pos:
            continue
        if match[0] == '[':
            openings.append(match.start())
            continue
        if match[0] != ']' or not openings:
            continue
        opening = openings.pop()
        if not line.startswith('(', match.end()) or opening < start:
            continue
        label = line[opening + 1:match.start()].strip()
        depth, pos = 1, match.end() + 1
        while pos < len(line) and depth:
            char = line[pos]
            pos += 1
            if char == '\\':
                pos += 1
            elif char == '(':
                depth += 1
            elif char == ')':
                depth -= 1
        if depth:
            break  # An ambiguous, unclosed link is prose, not disposable markup.
        if opening > start and line[opening - 1] == '!':
            opening -= 1
        prefix = line[start:opening]
        citation = re.search(r'\s*\(\s*см\.\s*$', prefix, re.I)
        close = re.match(r'\s*\)', line[pos:]) if citation else None
        if citation and close:
            parts.append(prefix[:citation.start()])
            pos += close.end()
        else:
            parts.extend((prefix, label))
        start = pos
    if not parts:
        return line
    parts.append(line[start:])
    return ''.join(parts)


def _removed_blocks(lines: list[str], stars: set[str], references: set[str]) -> set[int]:
    """Identify only recognizable records, never everything after a heading."""
    removed = set()
    pending_plain_stars = set()
    i = 0
    while i < len(lines):
        first = i
        line = lines[i].strip()
        i += 1
        if _FOOTER.match(line) or re.match(r'^[-*]\s+Дата (?:создания|публикации):', line):
            removed.add(first)
            continue
        star = _STAR_DEF.match(line)
        number = re.match(r'^(\[\d+\])\s+\S', line)
        is_note = star and star[1] in stars and ('\\' in star[1] or star[1] in pending_plain_stars)
        if is_note:
            pending_plain_stars.discard(star[1])
        else:
            pending_plain_stars.update(m[1] for m in _STAR_CALL.finditer(line))
        if is_note or (number and number[1] in references) or _DEFINITION.match(line):
            while i < len(lines) and lines[i].startswith(('    ', '\t')):
                i += 1
            removed.update(range(first, i))
            continue
        tags = bool(re.fullmatch(r'#{1,6}\s+Теги', line, re.I))
        if tags or _NOTE_HEADING.fullmatch(line):
            entry = _TAG_LINK if tags else _NOTE_ENTRY
            j = i
            while j < len(lines) and not lines[j].strip():
                j += 1
            first_entry = entry.match(lines[j].strip()) if j < len(lines) else None
            if first_entry:
                while j < len(lines):
                    if lines[j].strip() and not lines[j].startswith(('    ', '\t')):
                        item = entry.match(lines[j].strip())
                        if not item or item.lastgroup != first_entry.lastgroup:
                            break
                    j += 1
                removed.update(range(first, j))
                i = j
    return removed


def _context(lines: list[str], i: int, step: int) -> str:
    i += step
    while 0 <= i < len(lines):
        line = lines[i].strip()
        if line:
            if step < 0:
                return ('…' if len(line) > 40 else '') + line[-40:] + ' '
            return ' ' + line[:40] + ('…' if len(line) > 40 else '')
        i += step
    return ''


def _record_removals(changes: list[dict], source: str, kept: str) -> None:
    """Cleanup only deletes characters. Match the retained prefix and suffix first."""
    if source == kept:
        return
    i = j = 0
    stop = len(kept)
    while j < stop and source[i] == kept[j]:
        i += 1
        j += 1
    right = len(source)
    while stop > j and source[right - 1] == kept[stop - 1]:
        right -= 1
        stop -= 1
    while i < right:
        if j < stop and source[i] == kept[j]:
            i += 1
            j += 1
            continue
        next_kept = source.index(kept[j], i, right) if j < stop else right
        changes.append({"before": ('…' if j > 42 else '') + kept[max(0, j-42):j],
                        "removed": source[i:next_kept],
                        "after": kept[j:j+42] + ('…' if len(kept)-j > 42 else '')})
        i = next_kept


def clean_text(text: str, *, changes: list[dict] | None = None) -> str:
    """Remove editorial scaffolding without correcting words or reflowing verse."""
    raw = text.splitlines(keepends=True)
    lines = [line.rstrip('\r\n') for line in raw]
    endings = [line[len(body):] for body, line in zip(lines, raw)]
    calls: set[str] = set()
    definitions: set[str] = set()
    references: set[str] = set()
    for i, line in enumerate(lines):
        if not _COMPARISON.match(line):
            line = _QUOTE.sub('', line)
        if '*' in line or '_' in line:
            while True:
                line, count = _DECORATION.subn(r'\2', line)
                if not count:
                    break
        lines[i] = line
        if '*' in line:
            calls.update(m[1] for m in _STAR_CALL.finditer(line))
            if star := _STAR_DEF.match(line.strip()):
                definitions.add(star[1])
        if '[' in line:
            references.update(m[0] for m in _BRACKET.finditer(line)
                              if m.start() or not line[m.end():].strip())
    stars = calls & definitions
    # Some scanned exports mangle ** and *** in the definition, but retain
    # the explicit Markdown escapes on every reference and on the definitions.
    if r'\*' in stars:
        stars.update(s for s in calls if s.startswith('\\'))
    removed = _removed_blocks(lines, stars, references)
    # A separately linked bibliography at the end is not a prose link or a
    # quoted signature. Require a recognizable bibliographic title/label.
    for i in reversed(range(len(lines))):
        line = lines[i].strip()
        if i in removed or not line or line == '---':
            continue
        if _QUOTE.match(raw[i]) or not re.fullmatch(
                r'\[(?:[^\]]+[.,]\s*«[^\]]+»|(?:Источник|Source)[^\]]*)\]\(.*\)', line, re.I):
            break
        removed.add(i)

    numbers = {int(m[1]) for i, line in enumerate(lines) if i not in removed for m in _BARE.finditer(line)}
    numbered = any(n + 1 in numbers for n in numbers)
    result = []
    blanks = []
    gap = False
    for i, line in enumerate(lines):
        if i in removed or re.fullmatch(r'\s*(?:---+|___+|\*\*\*+)\s*', line):
            if changes is not None and raw[i].strip():
                changes.append({"before": _context(lines, i, -1), "removed": raw[i].rstrip('\r\n'),
                                "after": _context(lines, i, 1)})
            gap = True
            continue
        if not line.strip():
            if changes is not None:
                _record_removals(changes, raw[i].rstrip('\r\n'), line)
            blanks.append(line + endings[i])
            continue
        line = re.sub(r'^ {0,3}(?:#{1,6}|[-*+])\s+', '', line)
        line = _links(line)
        if stars:
            line = _STAR_CALL.sub(lambda m: '' if m[1] in stars else m[0], line)
        if numbered:
            line = _BARE.sub('', line)
        line = re.sub(r'\\([\[\]])', r'\1', line)
        line = _BRACKET.sub('', line)
        if changes is not None:
            if not line.strip():
                changes.append({"before": _context(lines, i, -1), "removed": raw[i].rstrip('\r\n'),
                                "after": _context(lines, i, 1)})
            else:
                _record_removals(changes, raw[i].rstrip('\r\n'), line)
        if not line.strip():
            gap = True
            continue
        if gap:
            if blanks and result:
                result.append(blanks[0])
        else:
            result.extend(blanks)
        blanks.clear()
        gap = False
        result.extend((line, endings[i]))
    if gap:
        if result:
            result[-1] = endings[-1]
    else:
        result.extend(blanks)
    return ''.join(result)
