"""WSGI entry point: ``gunicorn main:app`` (Cloud Run) or ``python main.py`` (local)."""

import logging
import os

from app import create_app

logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(levelname)s %(name)s %(message)s")
app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", "8080")), debug=False)
