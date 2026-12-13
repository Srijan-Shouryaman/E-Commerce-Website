"""Export the FastAPI OpenAPI 3.x specification to openapi.json."""

from __future__ import annotations

import json
from pathlib import Path

from app.main import create_app


def main() -> None:
    app = create_app()
    out_path = Path(__file__).resolve().parents[1] / "openapi.json"
    out_path.write_text(json.dumps(app.openapi(), indent=2), encoding="utf-8")
    print(f"Exported OpenAPI spec to {out_path}")


if __name__ == "__main__":
    main()
