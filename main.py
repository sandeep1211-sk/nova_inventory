"""NovaRace Inventory - Main entry file (Railway / local production runner).

Start locally:   python main.py
Start on Railway: gunicorn main:app --bind 0.0.0.0:$PORT  (see Procfile)
"""
import os

from app import app  # noqa: F401 - Flask application object

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=False)
