"""Keep the inventory bookmark separate from the TTS document and UI state."""
import re


def bookmark_numbers(marker, count):
    parts = marker.split('|')[1:]
    if len(parts) != count or not all(re.fullmatch(r'-?[0-9]{1,10}', part) for part in parts):
        return None
    values = tuple(map(int, parts))
    if not 0 < values[0] < 2**31 or any(not -(2**31) <= value < 2**31 for value in values[1:]):
        return None
    return values


class BookBookmark:
    def __init__(self, session, publisher):
        self.session = session
        self.publisher = publisher
        self.incoming = self.selected = self.active = self.last = None
        self.play_selected = session.play_selected
        session.play_selected = self.play

    def play(self, *args, **kwargs):
        previous = self.session.active
        result = self.play_selected(*args, **kwargs)
        if self.session.active is not previous:
            self.active = self.selected if self.session.active == self.session.selected else None
        return result

    def observe(self, event, value):
        if event == 'inventory_book_item':
            self.incoming = value
            return True
        if event == 'book':
            self.selected, self.incoming = self.incoming, None
            if self.selected:
                self.last = self.selected
        elif event in ('close', 'reset', 'invalid'):
            self.selected = self.incoming = None
        elif event == 'reopen_book':
            preferred = self.active if self.session.active is not None and self.active else self.last
            item = preferred[1] if preferred and preferred[0] == value else 0
            self.publisher.open_book(value, item)
            return True
        return False
