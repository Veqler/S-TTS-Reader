"""P5 log commands layered over the existing document parser."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bridge'))
from bridge import Frames


class PanelFrames(Frames):
    COMMANDS = {'W3TTS_P5_TOGGLE': 'panel_toggle', 'W3TTS_P5_STOP': 'panel_stop'}

    def line(self, line):
        marker = line.removeprefix('[Script] ')
        if marker in self.COMMANDS:
            if self.step is not None:
                self.reset()
                self.emit('invalid', None)
                return
            self.emit(self.COMMANDS[marker], None)
            return
        super().line(line)


def dispatch_panel(session, event, value):
    if event == 'panel_stop':
        session.command('stop')
    elif event == 'panel_toggle':
        if session.selected is not None:
            if session.active == session.selected and session.player is not None:
                session.command('pause_toggle')
            else:
                session.command('play')
    else:
        session.event(event, value)
