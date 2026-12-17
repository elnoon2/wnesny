# AI-use statement

Tools used, what for, and how the output was checked. **Final version for M5.** The full, dated, per-use record is in
[`AI_USE_LOG.md`](AI_USE_LOG.md); this page is the summary.

| Tool | Used for | How output was checked |
| --- | --- | --- |
| Claude (Anthropic) | M2: synthetic data layer in `simulation/`, its tests, the first EDA notebook, the data dictionary; review fixes with regression tests; requirements document, diagrams, optional Dockerfile, M2 report | Generator, validator and loader were run; tests passed at the time; every number in `data/README.md` was compared with the generated files; diagrams were checked against the models |
| Claude Code (Opus 5.5) | M3-M4: audit and design of the AI matching, travel-time model, 12 hard constraints, Naive Bayes, CSP/COP solver, simulated training data, the pre-registered evaluation protocol, the statistics notebook, switching the site to the AI matcher, demo-video tooling | Each step has its own tests (the hard constraints, the solver against Hungarian and brute force, the Naive Bayes against hand calculations); the protocol was frozen before the single test-split run; each step is recorded in `AI_USE_LOG.md` |
| Claude (Anthropic) | M5: security hardening, objectives page, CI, LAN launcher, redirect after saving data, removal of the email-verification feature, the viva guide (`Wnesny_Viva_Guide.html`), the final report draft and this statement | Full test suite run in chunks (1,438 passed, 14 skipped of 1,452); pages and the guide opened in a headless browser; figures in the guide and report copied from `docs/ai/FINAL_RESULTS.md` and the generated files |

**Not checked by a team member yet:** the suite on the Windows PC, `flake8`, and the Docker build. Do not claim these
until someone has run them.

No data was invented: figures come from running the project's own code. Datasets are synthetic (see `data/README.md`
and `ai_lab/data/`), except the Boston Kaggle file, used only for a price profile.

**Team confirmation (each member, before submission):** I read the parts I am responsible for, I can explain them at the
viva, and this list is accurate.

| Member | Parts they can explain | Confirmed (name, date) |
| --- | --- | --- |
| | | |
| | | |
| | | |
| | | |
| | | |

Add one row per tool if anyone used another AI tool.
