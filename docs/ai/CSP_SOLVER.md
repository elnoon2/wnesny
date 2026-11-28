# The batch-assignment solver (CSP / COP)

Code: `app/ai/csp.py` (standard library only). References and baselines: `ai_lab/assignment.py`. Experiment:
`ai_lab/assignment_experiment.py`. Protocol: `EVALUATION_PROTOCOL.md` version 1.2, section 6.

## 1. The problem

Given riders and their feasible rides (every pair already passed `app.ai.constraints.check_all`), choose at most one
ride per rider.

| Part | In this problem |
|---|---|
| Variables | the riders |
| Domain of a rider | its feasible candidates, plus UNMATCHED |
| Constraint: one seat | each ride gets at most one rider |
| Constraint: one ride per rider | automatic: one value per variable |
| Constraint: no overlap | two chosen trips of the same driver must not overlap, and none may overlap a confirmed trip of that driver (half-open intervals; touching is fine) |
| Objective | lexicographic: (1) the most matched riders, (2) then the largest sum of P(good trip) |

A plain CSP asks "is there an assignment that breaks no constraint?". Here one always exists (everybody unmatched),
and we want the **best** one, so it is a **Constraint Optimisation Problem (COP)**. UNMATCHED is allowed because
there can be more riders than rides, or riders with no feasible ride at all.

The probability is the model's expected probability of a good trip (the raw Naive Bayes output, protocol v1.2). It
says nothing else about the people.

## 2. The search

```
solve(instance, node_limit):
    best = greedy(instance)                       # the incumbent (v1.2): never return anything worse than greedy
    search({}, domains)

search(assignment, domains):
    if every rider has a value: keep it if it is better than best; return
    if bound(assignment, domains) cannot beat best: prune; return
    rider = MRV: the open rider with the fewest candidates left (ties: rider id)
    for value in rider's candidates by probability (ties: ride id), then UNMATCHED:
        stop if node_limit values were tried
        assign; forward-check; search deeper; undo        # backtracking
```

- **MRV (minimum remaining values):** choose the rider with the fewest options first. If a rider has only one ride,
  deciding it early stops another rider from taking that ride by accident (exactly what greedy does wrong).
- **Value order:** best probability first, so good solutions appear early and the bound prunes more.
- **Forward checking:** after a choice, remove from every OTHER open rider the same ride (one seat) and every ride of
  the same driver whose trip overlaps (no overlap).
- **How UNMATCHED keeps the search complete:** UNMATCHED is in every domain and is always tried last. So when forward
  checking empties a rider's list (a "wipe-out"), that is NOT a contradiction: the rider can still stay unmatched,
  and the solution may be optimal (for example 10 riders and 9 rides). We therefore do not backtrack on a wipe-out
  itself; the wipe-out lowers the bound (that rider can add nothing more), and the bound backtracks at once if the
  branch can no longer beat the best known solution. Backtracking on every wipe-out would wrongly throw away
  optimal solutions that leave someone unmatched.
- **Branch and bound:** an optimistic value for the rest of the branch, from two limits that hold for any
  completion: every open rider gets at most one ride, worth at most its best remaining candidate, and every
  remaining ride gets at most one rider, worth at most its best remaining candidate. Extra matches are at most
  min(open riders, distinct rides); extra probability is at most the smaller of the two sums. If even that cannot
  beat the best known solution lexicographically, the branch is pruned. (A first version used only the rider limit;
  it hit the node limit on 2 of 300 dense random instances. The ride limit fixed that: 0 of 300.)
- **Node limit:** a node is one tried value. The limit is a count, never a clock, so the same instance always gives
  the same answer. At the limit the solver returns the best solution found with `complete=False, optimal=False`;
  because it started from greedy, that is never worse than greedy.
- **Ties:** riders by rider id, candidates by probability then ride id, greedy pairs by probability, ride id, rider
  id. No randomness anywhere.
- **Trace:** with `trace=True` every step is recorded as a short sentence (incumbent, choose, try, remove, wipeout,
  new_best, prune, backtrack, limit) for the demo page. Tracing does not change the result (tested).

## 3. Worked example (the teaching case)

Feasible pairs: Rider 1: A 0.95, B 0.85. Rider 2: A 0.90. Rider 3: B 0.92, C 0.80. All other pairs infeasible.

**Greedy:** takes 0.95 (R1-A), then 0.92 (R3-B); Rider 2's only ride A is gone. 2 matched, total 1.87.

**The solver** (the real trace):

| Step | Event |
|---|---|
| 1 | Start from the greedy solution: 2 matched, total 1.87. |
| 2 | MRV picks rider R2: 1 option left (R1 and R3 have 2). |
| 3 | Try R2 with A (0.90). Forward checking removes A from R1, which keeps only B. |
| 4 | MRV picks R1: 1 option left (R3 has 2). Try R1 with B (0.85). Forward checking removes B from R3, which keeps C. |
| 5 | MRV picks R3: 1 option. Try R3 with C (0.80). |
| 6 | New best: 3 matched, total 0.90 + 0.85 + 0.80 = 2.55. |
| 7 | Backtracking tries the remaining values (R3 unmatched, and so on); the bound prunes every branch, because none can match 3 riders with more than 2.55. |

Result: R2-A, R1-B, R3-C, 3 matched, 2.55, proven optimal after 6 nodes.

## 4. Correctness and the honest note

With one seat per ride and no same-driver overlaps, this is a **weighted bipartite assignment problem**, solved
exactly in polynomial time by the **Hungarian method** (`scipy.optimize.linear_sum_assignment`, used only in
`ai_lab/` and tests). The cost `-(M + probability)` with `M = riders + 1` turns "most matched first, then highest
sum" into one linear assignment (the proof is in `ai_lab/assignment.py`). Our backtracking search is exponential in
the worst case, so **it is not faster**. Checks: it reaches the Hungarian objective on all 250 random instances
without overlaps in the tests (sizes up to 12 x 12, densities 0 to 1, empty domains included), equals brute force
on 100 tiny instances with overlaps, and is never worse than greedy.

**Why we use it anyway:** it is the course technique; every constraint is a separate readable rule, so we can say
why a rider was not matched; the trace shows the search step by step; and it handles the **same-driver overlap**
rule, which the Hungarian method cannot represent (a driver with two overlapping rides is not an assignment
constraint). In the validation data such overlaps really occur (section 5 of `ASSIGNMENT_RESULTS.md`).

## 5. Decisions of protocol v1.2 (2026-11-28)

1. **No refitting for the final run.** The final run applies the frozen TRAIN-only Naive Bayes, the frozen
   TRAIN-only logistic models (`ai_lab/results/logistic_models_v1.json`) and the Platt recalibrator fitted on the
   whole validation split. `docs/ai/model_freeze.json` (written by `ai_lab/protocol.py` before any test access)
   holds their checksums, the Platt parameters (a = 1.0236, b = 0.0033), the config hash and the protocol version;
   `ai_lab/final_run.py` refuses to run on any mismatch.
2. **Assignment experiment.** Confirmatory on the TEST split only (the solver, Hungarian as reference, greedy,
   random); a development run on validation is allowed and labelled; nearest driver and independent top choice are
   descriptive comparisons outside the Holm family. Sizes 5, 10, 20, 40 and 80 riders, 10 seeded instances each.
3. **Weights:** the raw Naive Bayes probabilities. Platt is a diagnostic; a sensitivity rerun with Platt
   probabilities changed 0 of 50 validation assignments.
4. **Node limit:** 100,000 per instance (20,000 reserved for the demo page). The solver starts from greedy, so a
   limit hit is never worse than greedy. A limit hit is a reported result, not a reason to change the limit.

## 6. Limits

- At 40 and 80 riders the solver hits the node limit on every validation instance (`ASSIGNMENT_RESULTS.md`). Its
  answer is then the best found, not proven optimal.
- The Hungarian method applies only to instances where no driver has two rides (protocol section 6). In the
  validation batches that holds for 7 of 10 instances at 5 riders, 3 of 10 at 10 riders and none from 20 riders up.
- There are no confirmed bookings in the simulated data, so the "confirmed trip" part of the overlap rule is only
  exercised by unit tests.
