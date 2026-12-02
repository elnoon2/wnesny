"""Development entry point: python run.py  (or: flask --app run run)."""

import os

from dotenv import load_dotenv

load_dotenv()

from app import create_app  # noqa: E402  (load .env before reading config)

app = create_app(os.environ.get("FLASK_CONFIG", "development"))

if __name__ == "__main__":
    app.run(debug=app.config.get("DEBUG", False))
