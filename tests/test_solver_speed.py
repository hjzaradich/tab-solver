"""Speed guard: a dense chordal piece must solve in a few seconds."""
import time

from helpers import note
from tabsolver.instrument import PRESETS
from tabsolver.score import Score
from tabsolver.solver import solve

BASS = [48, 45, 41, 43]                                # C3 A2 F2 G2, one whole note per bar
CHORDS = [(55, 60, 64), (57, 60, 64), (57, 60, 65), (55, 59, 62)]


def dense_piece(bars):
    """A bass whole note per bar under a three-note chord on every beat."""
    notes, nid = [], 0
    for bar in range(bars):
        notes.append(note(nid, BASS[bar % 4], onset=bar * 4, dur=4)); nid += 1
        for beat in range(4):
            for p in CHORDS[bar % 4]:
                notes.append(note(nid, p, onset=bar * 4 + beat, dur=1)); nid += 1
    return Score.of(notes)


def test_dense_piece_solves_quickly():
    score = dense_piece(48)                             # 192 moments, 4 sounding notes each
    start = time.perf_counter()
    sol = solve(score, PRESETS["guitar"])
    elapsed = time.perf_counter() - start
    assert not [f for f in sol.flags if f.kind == "unplayable"]
    assert len(sol.placements) == len(score.notes)
    assert elapsed < 4.0
