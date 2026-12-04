"""Document offsets and observed PCM marks for playback highlighting."""
from bisect import bisect_right
from dataclasses import dataclass
from html.parser import HTMLParser
import re


_BREAK = re.compile(r'(?:\r\n|[\r\n])(?:[ \t]*(?:\r\n|[\r\n]))+')
_SENTENCE_END = re.compile(r'''[。！？]+["”’»」』）)\]]*|[.!?…]+["”’»」』）)\]]*(?=\s|$)''')
_LAST_WORD = re.compile(r'[^\W\d_]+$')
_CONTENT = re.compile(r'[^\W_]')
_DIALOGUE_TAG = re.compile(r'[-—–]\s*([^\W\d_])')
_ABBREVIATIONS = frozenset('''
    mr mrs ms dr prof st sr sra srta jr dra ud uds mme mlle mgr
    bzw usw vgl ca nr pág págs vol fig pp
    г гг ул стр см рис им гр ред т д п е н пр др ст мин сек зам
'''.split())
SAMPLE_RATE = 24000
SENTENCE_PAUSE_SAMPLES = SAMPLE_RATE * 350 // 1000


class _Document(HTMLParser):
    """Match the reader's plain text, but keep structural paragraph breaks."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows = [[]]
        self.line_breaks = 0
        self.hidden = 0

    def _boundary(self):
        if self.rows[-1]:
            self.rows.append([])
        self.line_breaks = 0

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style'):
            self.hidden += 1
        if self.hidden:
            return
        if tag in ('p', 'div'):
            self._boundary()
        elif tag == 'br':
            self.line_breaks += 1
            if self.line_breaks == 2:
                self._boundary()
            else:
                self.rows[-1].append(' ')

    def handle_endtag(self, tag):
        if tag in ('script', 'style'):
            self.hidden = max(0, self.hidden - 1)
        if not self.hidden and tag in ('p', 'div'):
            self._boundary()

    def handle_data(self, data):
        if self.hidden:
            return
        for index, part in enumerate(_BREAK.split(data)):
            if index:
                self._boundary()
            if part:
                self.rows[-1].append(part)
                if part.strip():
                    self.line_breaks = 0


def _utf16(text):
    return text.encode('utf-16-le', errors='surrogatepass')


def _fingerprint(text):
    """Same unsigned polynomial over non-whitespace UTF-16 as Flash."""
    units = _utf16(text)
    result = 0
    for pos in range(0, len(units), 2):
        result = ((result * 31) + units[pos] + (units[pos + 1] << 8)) & 0xFFFFFFFF
    return result


def _sentences(paragraph):
    start = 0
    content = _CONTENT.search(paragraph)
    last_content = next((index for index in range(len(paragraph) - 1, -1, -1)
                         if paragraph[index].isalnum()), -1)
    for ending in _SENTENCE_END.finditer(paragraph):
        if content is None or content.start() >= ending.end():
            continue
        stops = ending.group().rstrip('"”’»」』）)]')
        following = ending.end()
        while following < len(paragraph) and paragraph[following].isspace():
            following += 1
        if last_content < following < len(paragraph):
            continue
        if stops == '.' and following < len(paragraph):
            preceding = _LAST_WORD.search(paragraph, start, ending.start())
            if preceding and (preceding[0].casefold() in _ABBREVIATIONS or
                              (len(preceding[0]) == 1 and preceding[0].isupper() and
                               preceding[0] not in ('Я', 'I'))):
                continue
        if stops in ('…', '...') and following < len(paragraph) and paragraph[following].islower():
            continue
        attribution = _DIALOGUE_TAG.match(paragraph, following)
        if attribution and attribution[1].islower():
            continue
        yield paragraph[start:ending.end()].strip()
        start = ending.end()
        content = _CONTENT.search(paragraph, start)
    if start < len(paragraph):
        tail = paragraph[start:].strip()
        if tail:
            yield tail


@dataclass(frozen=True)
class ParagraphLayout:
    paragraphs: tuple[str, ...]
    ranges: tuple[tuple[int, int], ...]
    fingerprint: int
    sentences: tuple[str, ...] = ()

    @classmethod
    def from_html(cls, html, plain, *, by_sentence=False):
        document = _Document()
        document.feed(html)
        document.close()
        rows = tuple(' '.join(''.join(row).split()) for row in document.rows)
        paragraphs = tuple(row for row in rows if row)
        if not paragraphs or ' '.join(paragraphs) != plain:
            return None
        sentences = tuple(line for paragraph in paragraphs for line in _sentences(paragraph)) if by_sentence else ()
        ranges = []
        offset = 0
        for row in sentences or paragraphs:
            end = offset + len(_utf16(row.replace(' ', ''))) // 2
            ranges.append((offset, end))
            offset = end
        # Flash can remove or insert visual spacing around HTML tags.
        return cls(paragraphs, tuple(ranges), _fingerprint(plain.replace(' ', '')), sentences)


@dataclass(frozen=True)
class ParagraphTiming:
    total_samples: int
    starts: tuple[int, ...]

    @classmethod
    def from_sidecar(cls, payload, paragraph_count):
        if not isinstance(payload, dict) or payload.get('sample_rate') != SAMPLE_RATE:
            return None
        total = payload.get('total_samples')
        pairs = payload.get('starts')
        if type(total) is not int or total <= 0 or not isinstance(pairs, list):
            return None
        if not pairs or len(pairs) > paragraph_count:
            return None
        starts = []
        for ordinal, pair in enumerate(pairs):
            if (not isinstance(pair, list) or len(pair) != 2 or type(pair[0]) is not int or
                    pair[0] != ordinal or type(pair[1]) is not int or
                    not (starts[-1] if starts else -1) < pair[1] < total):
                return None
            starts.append(pair[1])
        if starts[0] != 0:
            return None
        return cls(total, tuple(starts))

    def capture(self, layout, position_ms, wav_length_ms):
        """Return the visible range and one measured next transition."""
        if (type(position_ms) is not int or type(wav_length_ms) is not int or
                not 0 <= position_ms < wav_length_ms):
            return None
        # The observed length is for the active WAV, including any tempo edit.
        # Measurements in the sidecar were taken before converting its speed.
        ordinal = bisect_right(self.starts, position_ms * self.total_samples // wav_length_ms) - 1
        start, end = layout.ranges[ordinal]
        if ordinal + 1 == len(self.starts):
            return layout.fingerprint, start, end, -1, -1, -1, wav_length_ms
        next_start, next_end = layout.ranges[ordinal + 1]
        next_ms = -(-self.starts[ordinal + 1] * wav_length_ms // self.total_samples)
        if next_ms == wav_length_ms:
            return layout.fingerprint, start, end, -1, -1, -1, wav_length_ms
        return layout.fingerprint, start, end, next_start, next_end, next_ms, wav_length_ms
