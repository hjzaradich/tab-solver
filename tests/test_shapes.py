from helpers import note
from tabsolver.instrument import PRESETS
from tabsolver.shapes import shapes_for, why_unplayable

G = PRESETS["guitar"]

def chord(*pitches):
    return [note(i, p) for i, p in enumerate(pitches)]

def triples(shape):
    return {(p.string, p.fret, p.finger) for p in shape.placements}

def test_open_string_shape():
    shapes = shapes_for(chord(64), G)
    opens = [s for s in shapes if triples(s) == {(1, 0, 0)}]
    assert len(opens) == 1 and opens[0].position is None and not opens[0].barre

def test_single_fretted_note_offers_each_finger():
    fingers = {p.finger for s in shapes_for(chord(64), G) for p in s.placements if p.string == 2}
    assert fingers == {1, 2, 3, 4}

def test_open_c_major_chord_is_found():
    want = {(5, 3, 3), (4, 2, 2), (3, 0, 0), (2, 1, 1), (1, 0, 0)}
    match = [s for s in shapes_for(chord(48, 52, 55, 60, 64), G) if triples(s) == want]
    assert len(match) == 1 and match[0].position == 1 and not match[0].barre

def test_f_major_needs_a_barre():
    shapes = shapes_for(chord(41, 48, 53, 57, 60, 65), G)
    assert shapes and all(s.barre for s in shapes)
    want = {(6, 1, 1), (5, 3, 3), (4, 3, 4), (3, 2, 2), (2, 1, 1), (1, 1, 1)}
    assert any(triples(s) == want for s in shapes)

def test_open_string_inside_a_barre_is_invalid():
    # F2 and C4 on fret 1 with open G between them: the barre version must be absent
    for s in shapes_for(chord(41, 55, 60), G):
        if s.barre:
            assert (3, 0, 0) not in triples(s)

def test_pin_restricts_placement():
    shapes = shapes_for(chord(64), G, pins={0: (2, 5)})
    assert shapes and all(p.string == 2 for s in shapes for p in s.placements)

def test_unison_notes_share_a_placement():
    shapes = shapes_for(chord(41, 41), G)
    assert shapes
    for s in shapes:
        a, b = s.placements
        assert (a.string, a.fret, a.finger) == (b.string, b.fret, b.finger) == (6, 1, a.finger)

def test_shapes_are_sorted_and_stable():
    a = shapes_for(chord(48, 52, 55), G)
    assert a == sorted(a) == shapes_for(chord(48, 52, 55), G)

def test_reasons():
    assert why_unplayable(chord(39), G) == "out_of_range"
    assert why_unplayable(chord(41, 43), G) == "same_string"
    assert why_unplayable(chord(41, 71), G) == "too_wide"
    pins = {0: (6, 1), 1: (5, 2), 2: (4, 3), 3: (3, 4), 4: (2, 5)}
    assert why_unplayable(chord(41, 47, 53, 59, 64), G, pins) == "too_many_fingers"
