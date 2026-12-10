"""Oracle for the solver: a plain all-pairs dynamic programme it must agree with exactly.

The solver groups shapes to go faster; this file pins that the grouping changes
nothing. ``brute_force`` and ``brute_alternatives`` are written directly from the
public ``moments``, ``shapes_for``, ``shape_cost`` and ``move_cost`` with no
shortcuts: every shape of a moment against every shape of its neighbour, ties
going to the earlier shape in ``shapes_for`` order.
"""
import math
import random
from dataclasses import replace

import pytest
from helpers import note
from tabsolver.cost import Weights, move_cost, shape_cost
from tabsolver.instrument import PRESETS
from tabsolver.score import Score, moments
from tabsolver.shapes import shapes_for
from tabsolver import solver as solver_module
from tabsolver.solver import solve

G, W = PRESETS["guitar"], Weights()
SEEDS = range(40)


def random_score(seed: int) -> Score:
    """12 quarter-note moments of 1-3 distinct pitches (MIDI 45-72); 30% hold their lowest note 2 beats.

    Each moment is redrawn (up to 50 times) until its sounding notes, the new ones plus a
    note still held from the previous moment, have at least one shape.
    """
    rng = random.Random(seed)
    notes, nid, held = [], 0, None
    for beat in range(12):
        for _ in range(50):
            pitches = sorted(rng.sample(range(45, 73), rng.randint(1, 3)))
            long_low = rng.random() < 0.3
            new = [note(nid + i, p, onset=beat, dur=2 if (i == 0 and long_low) else 1)
                   for i, p in enumerate(pitches)]
            sounding = ([held] if held else []) + new
            if shapes_for(sounding, G):
                break
        notes.extend(new)
        nid += len(new)
        held = new[0] if long_low else None
    return Score.of(notes)


def layers(score: Score, inst, w: Weights):
    """Per moment: (moment, shapes of all sounding notes, each shape's own cost)."""
    by_id = {n.id: n for n in score.notes}
    out = []
    for m in moments(score):
        new = [by_id[i] for i in m.starting]
        held = [by_id[i] for i in m.sounding if i not in m.starting]
        shapes = shapes_for(held + new, inst)
        out.append((m, shapes, [shape_cost(s, inst, w) for s in shapes]))
    return out


def forward_table(lay, w: Weights):
    """All-pairs forward pass: path cost ending in each shape, and its predecessor index."""
    costs = [list(lay[0][2])]
    back = [[None] * len(lay[0][1])]
    for k in range(1, len(lay)):
        prev_shapes, prev_costs = lay[k - 1][1], costs[-1]
        row, brow = [], []
        for s, sc in zip(lay[k][1], lay[k][2]):
            best, arg = math.inf, None
            for j, (p, pc) in enumerate(zip(prev_shapes, prev_costs)):
                c = pc + move_cost(p, s, w)
                if c < best:  # strict: the earlier shape wins a tie
                    best, arg = c, j
            row.append(best + sc)
            brow.append(arg)
        costs.append(row)
        back.append(brow)
    return costs, back


def backward_table(lay, w: Weights):
    """All-pairs backward pass: cheapest cost from each shape (excluding its own) to the end."""
    to_go = [[] for _ in lay]
    to_go[-1] = [0.0] * len(lay[-1][1])
    for k in range(len(lay) - 2, -1, -1):
        for s in lay[k][1]:
            to_go[k].append(min((move_cost(s, t, w) + tc + tg
                                 for t, tc, tg in zip(lay[k + 1][1], lay[k + 1][2], to_go[k + 1])),
                                default=math.inf))
    return to_go


def brute_force(score: Score, inst, w: Weights):
    """Return ``(total_cost, {note_id: (string, fret)})`` from a plain all-pairs search.

    ``total_cost`` is ``math.inf`` (and the dict empty) when no consistent fingering exists.
    """
    lay = layers(score, inst, w)
    if any(not shapes for _, shapes, _ in lay):
        return math.inf, {}
    costs, back = forward_table(lay, w)
    last = costs[-1]
    end = min(range(len(last)), key=last.__getitem__)  # first index on a tie
    if last[end] == math.inf:
        return math.inf, {}
    path = [end]
    for k in range(len(lay) - 1, 0, -1):
        path.append(back[k][path[-1]])
    path.reverse()
    spots = {}
    for (m, shapes, _), i in zip(lay, path):
        for p in shapes[i].placements:
            if p.note_id in m.starting:
                spots[p.note_id] = (p.string, p.fret)
    return last[end], spots


def brute_alternatives(score: Score, inst, w: Weights, chosen: dict, best_total: float):
    """``{note_id: [(string, fret, extra_cost), ...]}``: chosen spot first, then by (extra, string, fret)."""
    lay = layers(score, inst, w)
    costs, _ = forward_table(lay, w)
    to_go = backward_table(lay, w)
    result = {}
    for k, (m, shapes, _) in enumerate(lay):
        for nid in m.starting:
            spot_best = {}
            for shape, f, b in zip(shapes, costs[k], to_go[k]):
                total = f + b
                if total == math.inf:
                    continue
                p = next(p for p in shape.placements if p.note_id == nid)
                spot = (p.string, p.fret)
                spot_best[spot] = min(spot_best.get(spot, math.inf), total)
            others = sorted((max(0.0, round(t - best_total, 9)), s, fr)
                            for (s, fr), t in spot_best.items() if (s, fr) != chosen[nid])
            result[nid] = [(*chosen[nid], 0.0)] + [(s, fr, e) for e, s, fr in others]
    return result


def playable_cases():
    """The seeds whose score has a consistent fingering, with the oracle's answer."""
    cases = []
    for seed in SEEDS:
        score = random_score(seed)
        cost, spots = brute_force(score, G, W)
        if cost < math.inf:
            cases.append((seed, score, cost, spots))
    return cases


CASES = playable_cases()


def test_enough_random_scores_are_playable():
    assert len(CASES) >= 25


# Path costs that differ only in their last bits, as sums taken in different orders do.
# Adding a shift cost (>= 3.5) to them rounds several of them to the same float, which is
# exactly where a grouping that kept only each group's single cheapest shape would pick
# a different (later) predecessor than the plain loop.
NOISY = [1.0, 1.0 + 2 ** -52, 1.0 + 2 ** -51, 1.0 + 3 * 2 ** -52, 2.0, 2.0 + 2 ** -51, math.inf]


def plain_step(prev_shapes, prev_costs, shapes, shape_costs, w):
    """The all-pairs forward step, as ``forward_table`` does it for one layer."""
    costs, back = [], []
    for s, sc in zip(shapes, shape_costs):
        best, arg = math.inf, None
        for j, (p, pc) in enumerate(zip(prev_shapes, prev_costs)):
            c = pc + move_cost(p, s, w)
            if c < best:
                best, arg = c, j
        costs.append(best + sc)
        back.append(arg)
    return costs, back


@pytest.mark.parametrize("seed", range(10))
def test_step_is_bit_identical_to_plain_loop_on_near_ties(seed):
    from tabsolver.solver import _step
    rng = random.Random(seed)
    lay = layers(random_score(seed), G, W)
    for (_, prev_shapes, _), (_, shapes, sc) in zip(lay, lay[1:]):
        if not prev_shapes or not shapes:
            continue
        prev_costs = [rng.choice(NOISY) for _ in prev_shapes]
        assert _step(prev_shapes, prev_costs, shapes, sc, W) == plain_step(
            prev_shapes, prev_costs, shapes, sc, W)


@pytest.mark.parametrize("seed", range(10))
def test_backward_is_bit_identical_to_plain_loop_on_near_ties(seed):
    from tabsolver.solver import _backward, _Segment
    rng = random.Random(seed)
    lay = layers(random_score(seed), G, W)
    if any(not shapes for _, shapes, _ in lay):
        pytest.skip("score has an unplayable moment")
    noisy = [(m, shapes, [rng.choice(NOISY[:-1]) for _ in shapes]) for m, shapes, _ in lay]
    seg = _Segment()
    for m, shapes, sc in noisy:
        seg.append(m, shapes, sc, list(sc), [None] * len(shapes))
    assert _backward(seg, W) == backward_table(noisy, W)


# --- Infinite weights -------------------------------------------------------------------
# An infinite weight is a legitimate way to say "never shift". The plain all-pairs passes
# simply never pick an infinite candidate; the grouped passes must do the same (and not crash).

INF_SHIFT = Weights(shift_count=math.inf)
INF_DIST = Weights(shift_dist=math.inf)
# inf * 0 in shape_cost: every shape without a barre costs NaN, which the plain loops never pick.
INF_BARRE = Weights(barre=math.inf)


def plain_backward(seg, w):
    """The all-pairs backward pass the solver used before grouping (commit e8e4999)."""
    last = len(seg.moments) - 1
    to_go = [[] for _ in seg.moments]
    to_go[last] = [0.0] * len(seg.shapes[last])
    for k in range(last - 1, -1, -1):
        next_layer = list(zip(seg.shapes[k + 1], seg.shape_costs[k + 1], to_go[k + 1]))
        for s in seg.shapes[k]:
            best = math.inf
            for t, tc, tg in next_layer:
                c = move_cost(s, t, w) + tc + tg
                if c < best:
                    best = c
            to_go[k].append(best)
    return to_go


def reference_solve(score, w):
    """``solve`` with both passes swapped for the plain all-pairs loops: the pre-grouping solver.

    Everything else (segments, flags, alternatives) is the solver's own code, which grouping
    did not touch, so this is the old behaviour even where the oracle has no answer
    (no shift-free path, so the solver flags and drops notes).
    """
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(solver_module, "_step", plain_step)
        mp.setattr(solver_module, "_backward", plain_backward)
        return solve(score, G, w)


def assert_matches_oracle(score, w):
    """Solver == brute force (cost, spots, alternatives) for a score with a finite oracle cost."""
    cost, spots = brute_force(score, G, w)
    assert cost < math.inf
    sol = solve(score, G, w)
    assert sol.total_cost == cost
    assert {nid: (p.string, p.fret) for nid, p in sol.placements.items()} == spots
    expected = brute_alternatives(score, G, w, spots, cost)
    assert set(sol.alternatives) == set(expected)
    for nid, alts in sol.alternatives.items():
        assert [(a.string, a.fret) for a in alts] == [(s, f) for s, f, _ in expected[nid]], nid
        assert [a.extra_cost for a in alts] == pytest.approx(
            [e for _, _, e in expected[nid]], abs=1e-9), nid
    assert sol == reference_solve(score, w)


def test_infinite_shift_reviewer_case_60_then_72():
    # C4 then C5: string 3 fret 5 and string 1 fret 8 share position 5, so no shift is needed.
    assert_matches_oracle(Score.of([note(0, 60, onset=0), note(1, 72, onset=1)]), INF_SHIFT)


def test_infinite_shift_with_a_shift_free_path():
    score = Score.of([note(0, 48, onset=0), note(1, 55, onset=1), note(2, 60, onset=2),
                      note(3, 52, onset=2), note(4, 64, onset=3)])
    assert_matches_oracle(score, INF_SHIFT)
    assert_matches_oracle(score, INF_DIST)


@pytest.mark.parametrize("held", [False, True])
def test_infinite_shift_without_a_shift_free_path_behaves_as_before(held):
    # F2 exists only at string 6 fret 1 (position 1); G5 only at fret 15 (position >= 12).
    score = Score.of([note(0, 41, onset=0, dur=2 if held else 1), note(1, 79, onset=1)])
    assert brute_force(score, G, INF_SHIFT)[0] == math.inf
    sol = solve(score, G, INF_SHIFT)
    assert sol == reference_solve(score, INF_SHIFT)
    # What the old solver does: every step is infinite, so the moment counts as unplayable.
    # A held note is let go ("held_note") and G5 starts afresh; without one, G5 is dropped and
    # flagged with the reason why_unplayable gives for notes that do have shapes ("too_wide").
    unplayable = [(f.reason, f.note_ids) for f in sol.flags if f.kind == "unplayable"]
    if held:
        assert unplayable == [("held_note", (1,))] and set(sol.placements) == {0, 1}
    else:
        assert unplayable == [("too_wide", (1,))] and set(sol.placements) == {0}


@pytest.mark.parametrize("w", [INF_SHIFT, INF_DIST, INF_BARRE],
                         ids=["inf_shift_count", "inf_shift_dist", "inf_barre_nan"])
@pytest.mark.parametrize("seed", SEEDS)
def test_infinite_weights_match_plain_passes_on_random_scores(seed, w):
    score = random_score(seed)
    sol = solve(score, G, w)
    # repr, not ==: with INF_BARRE the old solver's own total_cost is often NaN (NaN != NaN).
    # Float reprs round-trip, so equal reprs still mean bit-identical results.
    assert repr(sol) == repr(reference_solve(score, w))
    if w is INF_BARRE:
        return  # brute_force assumes no NaN costs; the plain-pass reference above is the oracle
    cost, spots = brute_force(score, G, w)
    if cost < math.inf:
        assert sol.total_cost == cost
        assert {nid: (p.string, p.fret) for nid, p in sol.placements.items()} == spots


@pytest.mark.parametrize("seed", range(10))
def test_step_and_backward_with_infinite_shift_match_plain_loops(seed):
    from tabsolver.solver import _backward, _Segment, _step
    rng = random.Random(seed)
    lay = layers(random_score(seed), G, INF_SHIFT)
    for (_, prev_shapes, _), (_, shapes, sc) in zip(lay, lay[1:]):
        if prev_shapes and shapes:
            prev_costs = [rng.choice(NOISY) for _ in prev_shapes]
            assert _step(prev_shapes, prev_costs, shapes, sc, INF_SHIFT) == plain_step(
                prev_shapes, prev_costs, shapes, sc, INF_SHIFT)
    if all(shapes for _, shapes, _ in lay):
        seg = _Segment()
        for m, shapes, sc in lay:
            seg.append(m, shapes, sc, list(sc), [None] * len(shapes))
        assert _backward(seg, INF_SHIFT) == plain_backward(seg, INF_SHIFT)


@pytest.mark.parametrize("seed", range(10))
def test_step_and_backward_with_nan_costs_match_plain_loops(seed):
    # NaN path or shape costs (an infinite weight times zero) are never picked by the plain
    # loops; the grouped passes must not let one block the other shapes of its group.
    from tabsolver.solver import _backward, _Segment, _step
    rng = random.Random(seed)
    values = NOISY + [math.nan]
    lay = layers(random_score(seed), G, W)
    for (_, prev_shapes, _), (_, shapes, sc) in zip(lay, lay[1:]):
        if prev_shapes and shapes:
            prev_costs = [rng.choice(values) for _ in prev_shapes]
            assert _step(prev_shapes, prev_costs, shapes, sc, W) == plain_step(
                prev_shapes, prev_costs, shapes, sc, W)
    if all(shapes for _, shapes, _ in lay):
        seg = _Segment()
        for m, shapes, _ in lay:
            sc = [rng.choice(values) for _ in shapes]
            seg.append(m, shapes, sc, list(sc), [None] * len(shapes))
        assert repr(_backward(seg, W)) == repr(plain_backward(seg, W))


@pytest.mark.parametrize("seed, score, cost, spots", CASES, ids=[f"seed{c[0]}" for c in CASES])
def test_solver_matches_brute_force(seed, score, cost, spots):
    sol = solve(score, G, W)
    # Exact: one segment, so the solver's total is 0.0 + the same forward sums the oracle makes.
    assert sol.total_cost == cost
    assert {nid: (p.string, p.fret) for nid, p in sol.placements.items()} == spots
    assert not [f for f in sol.flags if f.kind == "unplayable"]


@pytest.mark.parametrize("seed, score, cost, spots", CASES, ids=[f"seed{c[0]}" for c in CASES])
def test_alternatives_and_close_calls_match_brute_force(seed, score, cost, spots):
    sol = solve(score, G, W)
    expected = brute_alternatives(score, G, W, spots, cost)
    assert set(sol.alternatives) == set(expected)
    for nid, alts in sol.alternatives.items():
        want = expected[nid]
        assert [(a.string, a.fret) for a in alts] == [(s, f) for s, f, _ in want], nid
        assert [a.extra_cost for a in alts] == pytest.approx([e for _, _, e in want], abs=1e-9), nid
    close = sorted(nid for nid, want in expected.items()
                   if len(want) > 1 and want[1][2] <= W.close_call_margin)
    assert sorted(f.note_ids[0] for f in sol.flags if f.kind == "close_call") == close


@pytest.mark.parametrize("seed", [c[0] for c in CASES][:10])
def test_a_rest_splits_the_search_exactly(seed):
    """A score, silence, the same score again: the answer is the oracle's on each half."""
    score = random_score(seed)
    n = len(score.notes)
    later = [replace(x, id=x.id + n, onset=x.onset + 20) for x in score.notes]
    both = solve(Score.of(list(score.notes) + later), G, W)
    cost, spots = brute_force(score, G, W)
    assert both.total_cost == cost + cost
    assert {i: (p.string, p.fret) for i, p in both.placements.items()} == \
        {**spots, **{i + n: s for i, s in spots.items()}}
