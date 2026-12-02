"""Wnesny AI modules (course AI component): travel times, hard constraints, and later the solver and the model.

Every module in this package uses only the Python standard library and other modules of this package. It never
imports Flask, SQLAlchemy, the app's models or services, pandas or NumPy, so the Flask app, the offline training
scripts and the demo can all reuse it. `tests/test_ai_constraints.py` checks this by scanning the imports.
"""
