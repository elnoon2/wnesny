"""Development entry point: python run.py  (or: flask --app run run).

`python run.py --lan` serves the site to other devices on the same Wi-Fi (for example a phone): see run_lan.py.
"""

import os

from dotenv import load_dotenv

load_dotenv()

from app import create_app  # noqa: E402  (load .env before reading config)

app = create_app(os.environ.get("FLASK_CONFIG", "development"))

if __name__ == "__main__":
    # The Werkzeug debugger runs code typed into the browser: only ever on this computer, never on the network.
    app.run(host="127.0.0.1", debug=app.config.get("DEBUG", False))
