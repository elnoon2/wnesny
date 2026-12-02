# Walkthrough for the oral exam: the batch-assignment solver (step E)

Read with the code open: `app/ai/csp.py`, `ai_lab/assignment.py`, `ai_lab/assignment_experiment.py`,
`ai_lab/final_run.py`. The solver is explained in `CSP_SOLVER.md`, the numbers in `ASSIGNMENT_RESULTS.md`.

## 1. What each function does

| Function | Purpose |
|---|---|
| `csp.Candidate`, `Instance`, `Solution`, `TraceEvent` | plain data: one feasible pair; the problem; the answer; one step of the trace |
| `csp.overlaps`, `conflict`, `clashes_with_busy` | the constraints between two choices: same ride, or same driver with overlapping trips; and a clash with a confirmed trip |
| `csp.initial_domains` | each rider's candidates, best first, minus those that clash with a confirmed trip (a unary constraint) |
| `csp.score`, `better` | the objective (matched, probability sum) and the lexicographic comparison |
| `csp.greedy` | the incumbent and the main baseline: best pairs first, skipping conflicts |
| `Search.choose_rider` | MRV |
| `Search.forward_check` | removes conflicting candidates from the other open riders and reports wipe-outs |
| `Search.bound` | the optimistic value of a branch (rider limit and ride limit) |
| `Search.search` | backtracking with the bound and the node limit |
| `csp.solve` | runs the search and packs the Solution |
| `csp.violations` | counts broken constraints in any assignment (used to check the baselines) |
| `assignment.hungarian` | the exact reference for instances without same-driver pairs |
| `assignment.brute_force` | every combination; the reference for tiny instances with overlaps |
| `assignment.random_assignment`, `nearest_driver`, `independent_top_choice` | the other baselines |
| `assignment_experiment.run` | builds the batch instances, runs every method, times them, summarises, draws the chart |
| `protocol.write_model_freeze`, `verify_model_freeze` | the model freeze of protocol v1.2 |
| `final_run.main` | the one-time test run: preconditions, then the analysis (or the plan, or a dry run on validation) |

## 2. Design decisions and rejected alternatives

| Decision | Rejected alternative | Why |
|---|---|---|
| Backtracking with MRV, forward checking and a bound | Hungarian method in the app | the course technique; readable constraints; handles same-driver overlaps |
| UNMATCHED in every domain | force everyone to be matched | there can be more riders than rides; a solution must always exist |
| No backtrack on a wipe-out alone | backtrack on every wipe-out | that would throw away optimal solutions that leave someone unmatched |
| Bound from both riders and rides | riders only | the riders-only bound hit the node limit on dense instances (2 of 300) |
| Node limit | a time limit | a clock makes results depend on the computer; a node count always repeats |
| Start from greedy | start from nothing | a limit hit is then never worse than greedy |
| Fixed tie rules | random tie-breaking | the same instance must always give the same answer and trace |
| Hungarian only in `ai_lab/` and tests | SciPy in the app | the app has no SciPy; it is a correctness reference only |
| Final run as a guarded script | open the test split when convenient | the test split opens exactly once, after every rule is frozen |

## 3. Likely viva questions

1. **What is a CSP?** Variables, a domain of values for each, and constraints on which combinations are allowed; a
   solution gives every variable a value that breaks no constraint.
2. **Variables and domains here?** The riders; each rider's feasible rides plus "unmatched".
3. **What does MRV do and why does it help?** It decides the rider with the fewest options first. A rider with one
   ride left gets it before someone with alternatives takes it: in the teaching example MRV picks Rider 2 first and
   matches all three.
4. **What does forward checking prune?** After a choice it removes, from the other riders, the same ride and any ride
   of the same driver whose trip overlaps. Riders never consider an option that is already impossible.
5. **What is backtracking?** Depth-first search: make a choice, go deeper, and when the branch is finished or
   hopeless, undo the choice and try the next value.
6. **Why branch and bound?** We want the best solution, not any solution. The bound says how good a branch could
   possibly get; if that cannot beat the best so far, the branch is skipped.
7. **Why is it a COP and not a CSP?** A solution always exists (everybody unmatched); the question is which one is
   best: most matched riders, then the highest probability sum.
8. **Why is unmatched allowed?** There may be fewer rides than riders, or a rider may have no feasible ride.
9. **Why does the solver equal the Hungarian method here?** Without same-driver overlaps the problem is exactly a
   weighted assignment problem, which the Hungarian method solves optimally. Our search is exact too when it
   finishes, so both reach the same objective (250 of 250 random instances).
10. **Then why use the solver?** It is the course technique, every rule is explicit and explainable, the trace shows
    each step, and it handles the same-driver overlap rule that the Hungarian method cannot.
11. **What does the node limit mean?** At most 100,000 tried values. If reached, the answer is the best found, marked
    not optimal. Because the search starts from greedy, it is never worse than greedy.
12. **What happens when two rides of the same driver overlap?** At most one of them can be chosen: forward checking
    removes the other from every rider as soon as one is taken.
13. **What does the probability mean?** The model's expected probability of a good trip (rating 4 or 5). Nothing more.
14. **What will the demo page show?** The trace: which rider MRV picks and why, each try, what forward checking
    removes, each new best, each prune, in plain sentences, with a node limit of 20,000.

## 4. What you must read and run yourself

**Read:** `app/ai/csp.py` (all of it), `ai_lab/assignment.py` (`hungarian` and its proof, `greedy` in csp.py),
`CSP_SOLVER.md` section 3.

**Run:**

```powershell
venv-analysis\Scripts\python -m pytest tests\test_ai_csp.py -v
```

```powershell
venv-analysis\Scripts\python -m ai_lab.assignment_experiment
```

```powershell
venv-analysis\Scripts\python -m ai_lab.final_run
```

(The last one only prints the plan.) **Then do** `docs/ai/CSP_REWRITE_EXERCISE.md`, and solve the teaching example
on paper with MRV and forward checking before reading the trace.
