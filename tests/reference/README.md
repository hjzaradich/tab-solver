# Reference tabs

These are short pieces with a tab that is known to be good: the tab a guitar player would
actually play. `tests/test_reference_tabs.py` checks how many notes the solver puts on the
same string and fret as the file. We use it to tune the solver's weights.

There is one sub-folder for each instrument preset. Today only `guitar` has pieces.

## Add a piece

1. Open the piece in Tab Solver.
2. Pin notes until the tab is the one you play.
3. Choose **Export → MusicXML** and save the file in `tests/reference/guitar`.
4. Run `python -m tabsolver.compare tests/reference/guitar`.
5. Add the file's line to `EXPECTED` in `tests/test_reference_tabs.py`.

Only music that is free of copyright belongs here.
