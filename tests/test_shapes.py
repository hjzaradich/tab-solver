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

# --- Fix round 1: rule 7 and edge cases the brief's tests leave uncovered ---

from tabsolver.instrument import custom
from tabsolver.shapes import Shape

def test_barre_never_keeps_an_open_string_inside_its_span():
    # F2 (6,1) and F4 (1,1) can be barred with finger 1, but G3 open on string 3
    # sits inside the span; without rule 7 that barre shape would be produced.
    shapes = shapes_for(chord(41, 55, 65), G)
    assert shapes
    for s in shapes:
        if s.barre:
            assert (3, 0, 0) not in triples(s)

def test_barre_accepts_a_string_fretted_above_it_inside_the_span():
    # A3 on string 3 fret 2 lies inside a fret-1 barre from string 6 to string 1.
    want = {(6, 1, 1), (3, 2, 2), (1, 1, 1)}
    match = [s for s in shapes_for(chord(41, 57, 65), G) if triples(s) == want]
    assert len(match) == 1 and match[0].barre and match[0].position == 1

def test_conflicting_pins_on_unison_notes_give_no_shapes():
    assert shapes_for(chord(64, 64), G, pins={0: (1, 0), 1: (2, 5)}) == []

def test_pins_for_unknown_note_ids_are_ignored():
    assert shapes_for(chord(64), G, pins={7: (2, 5)}) == shapes_for(chord(64), G)

def test_position_is_an_absolute_fret_with_a_capo():
    capo2 = custom("E2 A2 D3 G3 B3 E4", capo=2)
    # G4 on string 1 is capo-relative fret 1, absolute fret 3.
    by_finger = {s.placements[0].finger: s.position for s in shapes_for(chord(67), capo2)
                 if (s.placements[0].string, s.placements[0].fret) == (1, 1)}
    assert by_finger == {1: 3, 2: 2, 3: 1, 4: 1}

def test_same_fret_different_fingers_put_lower_finger_on_higher_string():
    # B2 on (5, 2) and E3 on (4, 2): both on fret 2.
    seen = 0
    for s in shapes_for(chord(47, 52), G):
        by_string = {p.string: p for p in s.placements}
        if set(by_string) == {4, 5} and by_string[4].fret == by_string[5].fret == 2:
            if by_string[4].finger != by_string[5].finger:
                seen += 1
                assert by_string[5].finger < by_string[4].finger
    assert seen

def test_empty_notes_give_one_empty_shape():
    assert shapes_for([], G) == [Shape((), None, False)]
