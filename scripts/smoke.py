"""Exercise the running homepage and API without any third-party service keys."""
import argparse
from html.parser import HTMLParser

import httpx


class ScriptParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.sources: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            source = dict(attrs).get("src")
            if source and source.startswith("/"):
                self.sources.append(source)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:5173")
    args = parser.parse_args()
    with httpx.Client(base_url=args.url, timeout=20, trust_env=False) as client:
        home = client.get("/")
        assert home.status_code == 200, ("homepage", home.status_code)
        assert "AI城市旅游助手" in home.text, "Unexpected homepage"
        parsed = ScriptParser()
        parsed.feed(home.text)
        assert parsed.sources, "Missing frontend entry script"
        for source in parsed.sources:
            script = client.get(source)
            assert script.status_code == 200, ("script", source, script.status_code)
            assert "javascript" in script.headers.get("content-type", ""), ("script type", source)
        photo = client.get("/images/shanghai.jpg")
        assert photo.status_code == 200 and photo.content[:2] == b"\xff\xd8", "Missing city photo"
        health = client.get("/api/health")
        assert health.status_code == 200 and health.json()["status"] == "ok", "Unhealthy API"
        for path in ["/docs", "/openapi.json"]:
            assert client.get(path).status_code == 200, path
        payload = {"city": "上海", "start_date": "2026-10-01", "end_date": "2026-10-03",
                   "budget_fen": 90000, "interests": ["当地美食"]}
        result = client.post("/api/trips/validate", json=payload)
        assert result.status_code == 200 and result.json()["data"]["days"] == 3, "Validation failed"
        assert client.post("/api/trips/validate", json=payload | {"budget_fen": 0}).status_code == 422
        assert client.get("/api/missing").status_code == 404
        print(f"PASS {args.url}: homepage, frontend scripts, photo, health, docs, trip validation, error responses")
        print(f"Health request ID: {health.json()['request_id']}")


if __name__ == "__main__":
    main()
