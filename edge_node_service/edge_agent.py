"""Optional local-only fixture server. Do not expose this service to a network."""
import os
from pathlib import Path

from flask import Flask, jsonify, request

app = Flask(__name__)
ROOT = Path(os.getenv("FIXTURE_ROOT", Path(__file__).parent / "fixtures")).resolve()


def safe_file(name: str, suffix: str) -> Path:
    if not name or Path(name).name != name:
        raise ValueError("Invalid file name")
    path = (ROOT / f"{name}{suffix if not name.endswith(suffix) else ''}").resolve()
    if ROOT not in path.parents or not path.is_file():
        raise FileNotFoundError
    return path


@app.get("/health")
def health():
    return {"status": "healthy", "mode": "local-fixture"}


@app.get("/api/logs")
def logs():
    try:
        lines = min(max(int(request.args.get("lines", 100)), 1), 500)
        content = safe_file(request.args.get("name", ""), ".log").read_text(encoding="utf-8").splitlines()
        return jsonify({"content": "\n".join(content[-lines:]), "returned_lines": min(len(content), lines)})
    except (ValueError, FileNotFoundError):
        return jsonify({"error": "Log not found"}), 404


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=False)
