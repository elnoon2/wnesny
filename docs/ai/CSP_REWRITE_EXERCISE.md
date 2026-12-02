# Exercise: write MRV and forward checking by hand

Goal: write the two heuristics of the solver yourself, on paper first, then in one small Python file, **without any
tool**. Then let the test check you. Time: about 45 minutes.

## The two functions

```python
def mrv(domains: dict, assigned: set) -> str:
    """The unassigned rider with the fewest options; ties go to the smaller rider id."""

def forward_check(domains: dict, rider: str, ride: str, conflicting: dict) -> dict:
    """After `rider` takes `ride`: a NEW dict where every OTHER rider loses `ride` and every ride in
    conflicting.get(ride, set()) (same driver, overlapping trip). The rider's own list stays as it is.
    The input dict must not change."""
```

`domains` maps a rider id to a list of ride ids, for example `{"R1": ["A", "B"], "R2": ["A"], "R3": ["B", "C"]}`.

## Three cases to work out by hand first

1. **MRV.** Sizes: R1 has 2, R2 has 1, R3 has 2, so `mrv(domains, set())` is **R2**. If R2 is already assigned, R1
   and R3 both have 2: the tie goes to the smaller id, **R1**.
2. **Forward checking, one seat.** R2 takes A. R1 loses A and keeps `["B"]`; R3 had no A and keeps `["B", "C"]`; R2
   keeps `["A"]`. Result: `{"R1": ["B"], "R2": ["A"], "R3": ["B", "C"]}`.
3. **Forward checking, same driver.** Rides X and Y belong to one driver and overlap:
   `conflicting = {"X": {"Y"}, "Y": {"X"}}`. Domains `{"R1": ["X"], "R2": ["Y", "Z"], "R3": ["X", "Y"]}`. R1 takes
   X: R2 loses Y (the overlap) and keeps `["Z"]`; R3 loses X (the seat) and Y (the overlap) and keeps `[]`.
   R3 is now a wipe-out: in the real solver that is not a failure, because R3 can still stay unmatched; the bound
   decides whether the branch is worth continuing.

## Run the check

```powershell
$env:CSP_EXERCISE_FILE = "C:\Users\you\my_csp.py"
```

```powershell
venv\Scripts\python -m pytest tests\exercises\test_csp_exercise.py -v
```

Without the variable the test is skipped, so it never disturbs the normal test run.

## Then compare

Find your two functions in `app/ai/csp.py`: `Search.choose_rider` (MRV) and `Search.forward_check`. Explain to a
teammate why the real `forward_check` uses `conflict(chosen, c)` instead of a `conflicting` table, and what `bound`
adds that your version does not have.
