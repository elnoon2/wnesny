# Wnesny (ونسني): Final report (M5)

**Team:** <number> · **Members:** <names> · **Courses:** AI 306 Probability and Statistics, CS 312 Programming with Python, CO 208 Introduction to AI
*Draft built from the project's own documents and results. Items in angle brackets must be filled by the team. Keep the final PDF within 20 pages and check the order of sections against Appendix D of the guidelines.*

## 1. Problem and objectives
Wnesny is a ride-sharing web application for Cairo. Drivers publish trips; riders search or press "Ride now" and are matched with a driver whose route and time fit. The project question is whether a probabilistic ranking (Naive Bayes) on top of hard feasibility constraints gives better matches than simple rule-based baselines.

Objectives (measured on the objectives page of the site and in `docs/ai/FINAL_RESULTS.md`):
1. Never propose an infeasible match (hard constraints).
2. Rank feasible drivers better than the baselines (NDCG@3).
3. Assign many riders at once without conflicts (CSP/COP solver).
4. Build a tested, secure, documented web application.

## 2. System overview
Flask 3 application factory, Flask-SQLAlchemy and Alembic (SQLite), Flask-Login, 17 tables. Routes are thin; the service layer is the only layer that commits and raises `BusinessRuleError`. `app/ai/` is pure Python with no Flask or database imports. Security: CSP and security headers, 1 MB request limit, password length limit, random development secret key, rate limiting. See `docs/architecture.md`, `docs/database-schema.md`, `docs/requirements.md`.

## 3. Data
| Dataset | Size | Origin | Use |
| --- | --- | --- | --- |
| `ai_lab/data/pairs.csv` | 15,403 rows × 41 columns; train 11,850, validation 1,917, test 1,636 pairs (1,319 / 310 / 271 scenarios) | Synthetic: 3,000 riders, 900 drivers, seed 2026 | Train and evaluate the matcher |
| `data/raw/egypt_trips_full.csv` | 12,000 × 18 | Synthetic | Demo data, EDA, statistics |
| Boston Kaggle `rideshare_kaggle.csv` | 693,071 × 57 (636,929 after cleaning) | Public | Price profile only |

Limitation (state it openly): the labels of the synthetic data come from a hidden model written by the team, so results show internal consistency, not performance on real Cairo trips. Data dictionary: `data/README.md`, `docs/ai/DATA_GENERATING_MODEL.md`.

## 4. AI methods (CO 208)
- **Travel-time model:** matrix v3 of 231 points (81.1% populated coverage), snapping within 1.5 km.
- **Hard constraints:** 12 checks (`app/ai/constraints.py`), e.g. detour ≤ 10 min, time gap ≤ 15 min.
- **Naive Bayes ranking:** 7 evidence variables, Laplace alpha = 0.5, prior of a good match ≈ 0.6255, trained offline, parameters stored as JSON with a checksum; the app uses only `json` and `math`.
- **CSP/COP solver:** backtracking with MRV and forward checking, branch-and-bound, node limit 100,000, greedy incumbent. Checked against Hungarian (250/250 equal) and brute force (100/100 equal).
- **Live site:** constraints plus Naive Bayes. The solver is used in `ai_lab/`, tests and the results dashboard, not in the live request flow.

## 5. Evaluation (AI 306 statistics)
Protocol v1.2 was pre-registered and frozen; the test split was used once.

| Method | NDCG@3 |
| --- | --- |
| Naive Bayes | 0.846 [0.818, 0.873] |
| Logistic regression | 0.842 |
| Weighted engine | 0.799 |
| Route and time | 0.726 |
| Nearest driver | 0.712 |
| Random | 0.691 |

Naive Bayes classifier: AUC 0.735, log loss 0.597, Brier 0.2056, accuracy 0.682, ECE 0.043. H1 (Naive Bayes beats the baselines) is supported; against logistic regression the difference (+0.005) is **not** significant (Holm p = 0.1225). Tests: Wilcoxon, bootstrap intervals, Holm correction. Solver: 0 violations in every run; proven optimal at 20 riders (~24 ms), node limit reached at 40 and 80 riders (median ≈ 3.0 s and 1.9 s). Notebook and details: `docs/ai/FINAL_RESULTS.md`.

## 6. Software quality (CS 312)
1,452 tests in 70 files; full-suite run in chunks gave 1,438 passed and 14 skipped. Continuous integration workflow in `.github/`. Layers, migrations, and tests per module are in `docs/testing.md`. <Add: result of the suite on Windows and of flake8 once run.>

## 7. Responsible AI
Hard constraints always override the model; Naive Bayes only orders feasible candidates. Gender-preference rules are explicit options, not inferred. The model is small and explainable (each variable's contribution can be shown). Risks: synthetic data bias, coverage limited to mapped areas, no live traffic. See `docs/ai/AI_DESIGN.md`.

## 8. Limitations and future work
Synthetic data; solver not wired into the live site; solver not proven optimal at 40+ riders; no live traffic; browser GPS needs https; Docker image not built; contributions per member are uneven in Git history (see peer evaluation). Future work: real pilot data, solver in the live flow, live travel times.

## 9. Team contributions and AI use
<Table: member → parts they built and can explain.> AI tools used and how output was checked: `docs/ai_use_statement.md` and `docs/AI_USE_LOG.md`.

## 10. How to run
README: `setup_venv.bat`, `lan.bat`, `python -m pytest`. Regenerate data: `python -m simulation.generate_egypt`, `python -m ai_lab.generate`.
