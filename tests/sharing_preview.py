"""Isolated browser QA server. Uses temporary SQLite and mocked providers only.

Run after npm run build: python -m tests.sharing_preview
The temporary records are removed when the server exits normally.
"""

import os
import tempfile
from pathlib import Path


def main():
    with tempfile.TemporaryDirectory(prefix="travel-sharing-qa-") as directory:
        # Set this before importing main: its module-level app must also use this temporary DB.
        os.environ["DATABASE_PATH"] = str(Path(directory) / "preview.sqlite3")
        import httpx
        import uvicorn
        from backend.app.amap import AmapService
        from backend.app.config import Settings
        from backend.app.itinerary import ItineraryPlanner
        from backend.app.main import create_app
        from tests.test_itinerary_graph import JsonModel, amap_response

        settings = Settings(_env_file=None, database_path=Path(directory) / "preview.sqlite3",
                            llm_api_key="qa-placeholder", llm_base_url="https://example.invalid/v1", llm_model="qa",
                            amap_web_service_key="qa-placeholder", amap_js_key="", amap_security_code="")
        app = create_app(settings=settings, itinerary_planner_factory=lambda _: ItineraryPlanner(
            settings, amap_service=AmapService(settings, transport=httpx.MockTransport(amap_response)),
            model_client_factory=lambda _: JsonModel(),
        ))
        print("Isolated sharing QA: http://127.0.0.1:3012 | mocked providers, temporary records", flush=True)
        uvicorn.run(app, host="127.0.0.1", port=3012, access_log=False)


if __name__ == "__main__":
    main()
