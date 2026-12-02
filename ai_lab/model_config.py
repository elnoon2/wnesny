"""Settings of the Naive Bayes model and its evaluation, taken from docs/ai/EVALUATION_PROTOCOL.md (version 1.1).

Kept apart from ai_lab/config.py on purpose: config.py describes how the DATA was generated and is hashed in the
protocol freeze; these settings describe how the MODEL is built and evaluated, and they quote the protocol.
"""

PROTOCOL_VERSION = "1.1"
SEED = 2026

# Section 8: quantile bins, at most 5 per variable, equal-frequency, edges rounded to one decimal; counts keep their
# values 0, 1, 2 and "3 or more".
N_QUANTILE_BINS = 5
EDGE_DECIMALS = 1
COUNT_CAP = 3

# Section 8: the Laplace alpha is chosen from this grid on the validation split by log loss. Ties go to the first
# value in the grid. DEFAULT_ALPHA is only used before tuning (for example in unit tests).
ALPHA_GRID = (0.5, 1.0, 2.0)
DEFAULT_ALPHA = 1.0

# How each candidate variable is binned.
COUNT_VARIABLES = ("shared_interest_count",)
CATEGORY_VARIABLES = ("peak_flag", "conversation_pair", "education_match")
# Everything else is quantile-binned: jaccard, detour_min, arrival_gap_min, arrival_gap_abs_min, hour_of_day,
# ride_distance_km.

# Section 5 (v1.1): one variable per concept. The variable of each pair with the higher mutual information with
# `good` on TRAIN is kept; ties go to the first of the pair (dictionary order).
REDUNDANT_PAIRS = (("shared_interest_count", "jaccard"), ("arrival_gap_min", "arrival_gap_abs_min"))
ALWAYS_IN_PRIMARY = ("detour_min", "peak_flag", "conversation_pair", "education_match", "ride_distance_km")
# The 10 evidence columns of version 1, used by the "naive full" diagnostic model.
FULL_EVIDENCE = ("shared_interest_count", "jaccard", "detour_min", "arrival_gap_min", "arrival_gap_abs_min",
                 "peak_flag", "hour_of_day", "conversation_pair", "education_match", "ride_distance_km")

# Explanations: a reason is shown only when |contribution| is above this many log-odds (about a 20% change in odds).
EXPLANATION_THRESHOLD = 0.2

# Sections 4, 5, 7 and 10.
CALIBRATION_BINS = 10
CV_FOLDS = 5
BOOTSTRAP_RESAMPLES = 2000
RIDGE_ALPHA = 0.01                  # used only if the plain logistic fit does not converge or separates
HIGH_OVERLAP_JACCARD = 0.4          # the interaction subgroup: both talkative and Jaccard >= 0.4
CONTROL_LLR_LIMIT = 0.1             # section 5: |log-likelihood ratio| of education_match at most 0.1
DEVELOPMENT_LABEL = "development result, not a final claim"
