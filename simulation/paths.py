"""Where the simulation scripts read and write (the project's folder conventions):

- simulation/            this package: the generator, its configuration, the zone catalog and the stored road matrix;
- data/raw/              generated synthetic CSV files (git-ignored);
- data/cleaned/          the cleaned Boston profile and its cleaning report (git-ignored);
- evaluation/output/     experiment results (git-ignored); the small summaries are copied to app/static/evaluation/.
"""

from pathlib import Path

PACKAGE = Path(__file__).resolve().parent
PROJECT = PACKAGE.parent
DATA_RAW = PROJECT / "data" / "raw"
DATA_CLEANED = PROJECT / "data" / "cleaned"
OUTPUT = PROJECT / "evaluation" / "output"
CONFIG = PACKAGE / "egypt_config.json"
ZONES = PACKAGE / "zones_cairo_giza.json"
# The road matrix is small and is kept in Git (simulation/reference/) so the dataset, the zone graph and the tests
# can be rebuilt offline. It is re-fetched with `python -m simulation.routes`.
ROUTE_MATRIX = PACKAGE / "reference" / "zone_routes.json"
APP_STATIC = PROJECT / "app" / "static" / "evaluation"
