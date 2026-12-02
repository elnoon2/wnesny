# Open questions before implementing the AI part

Decisions you must take. Each has options and a recommendation. Details are in `AUDIT.md` and `AI_DESIGN.md`.

1. **Where do travel times come from?**
   - a) The stored matrix of 23 public points (exact, offline). b) Snap any click to the nearest public point.
     c) One live OSRM table call per search. d) Straight-line estimate.
   - **Recommendation:** a) for the solver, the model, the evaluation, the tests and the demo; c) with d) as a
     labelled fallback in the live app. Not b): it breaks the door-to-door decision.

2. **Change the time rule to "driver's arrival at the pickup"?** Today the app compares the driver's **departure**
   with the wanted time (`matching_service.hard_filter_reason`), which contradicts your decision.
   - a) Use `departure + T(A, B)` everywhere (search, request, CSP). b) Use it only in the new AI modules.
   - **Recommendation:** a), so the app and the AI agree. Some rides users see today will disappear from results.

3. **Free-flow or in-traffic minutes for the 10-minute detour and the 15-minute window?** OSRM is free-flow;
   `pricing.py` assumes 1.5× off-peak and 2.0× peak.
   - a) Free-flow (as today). b) Apply the pricing traffic factor.
   - **Recommendation:** b), so the constraints and the fares use the same assumption. It makes the rules stricter.

4. **Enforce "no overlapping confirmed bookings" in the product?** Today neither drivers nor riders are checked.
   - a) Only inside the CSP suggestion. b) Also in `request_service.accept_request`, in the same transaction.
   - **Recommendation:** b). A suggestion that the booking step does not enforce is not a constraint. The rider side
     ("one ride at a time") should be checked too.

5. **When OSRM fails at request time, refuse or send as "unverified"?** Today the request goes through and the
   10-minute rule is not enforced.
   - a) Keep "unverified". b) Refuse. c) Use the straight-line estimate and refuse only if it is over 10 minutes.
   - **Recommendation:** c), and keep the "not verified" label for the driver.

6. **Training data.** There are 4 real reviews; all synthetic ratings are noiseless formulas of engine features.
   - a) The new generator with hidden effects, noise and a negative control (design F). b) Reuse
     `run_objectives.true_rating`. c) Wait for real survey answers.
   - **Recommendation:** a) now, and collect c) in parallel for a small real check. Not b): it is circular.

7. **Update the project docs?** `docs/PROJECT.md` and `docs/development-guide.md` describe the weighted engine and
   say "no complex ML", which contradicts the M1 proposal.
   - **Recommendation:** yes, when you accept this design. Also confirm that the M1 proposal says what you
     described; I did not see the proposal file.

8. **What to show when calibration is poor?** a) Always a percentage. b) A percentage only if validation calibration
   is acceptable, otherwise high / medium / low.
   - **Recommendation:** b).

9. **Neutral wording for the same-gender refusal?** The current messages let a passenger infer the driver's gender.
   - **Recommendation:** yes, change to a neutral message in a later product step.

10. **Who writes which part by hand?** The feasibility check, the CSP solver and the Naive Bayes counting and
    prediction should be written by team members (design section I). Please name the owner of each.
