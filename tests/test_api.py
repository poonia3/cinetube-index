"""FastAPI integration tests for FTS5 search, IMDb rating sorting, min-votes, country filtering, and detail payloads."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_health_and_filters(api_client: TestClient) -> None:
    assert api_client.get("/api/health").status_code == 200
    resp = api_client.get("/api/filters")
    assert resp.status_code == 200
    data = resp.json()
    assert data["default_country"] == "US"
    assert len(data["channels"]) >= 10
    assert "Drama" in data["genres"]
    assert any(c["code"] == "ALL" for c in data["countries"])


def test_search_by_actor_director_title_and_channel(api_client: TestClient) -> None:
    # Actor search
    r_actor = api_client.get("/api/movies", params={"q": "Aleksandr Kaydanovskiy", "country": "ALL"})
    assert r_actor.status_code == 200
    titles = [m["title"] for m in r_actor.json()["items"]]
    assert titles == ["Stalker"]

    # Actor appearing in multiple movies (Cary Grant -> Charade + His Girl Friday)
    r_grant = api_client.get("/api/movies", params={"q": "Cary Grant", "country": "US"})
    assert r_grant.status_code == 200
    grant_titles = {m["title"] for m in r_grant.json()["items"]}
    assert grant_titles == {"Charade", "His Girl Friday"}

    # Director search
    r_dir = api_client.get("/api/movies", params={"q": "Akira Kurosawa", "country": "US"})
    assert r_dir.status_code == 200
    assert [m["title"] for m in r_dir.json()["items"]] == ["Rashomon"]

    # Studio channel name search
    r_studio = api_client.get("/api/movies", params={"q": "Korean Classic Film", "country": "ALL"})
    assert r_studio.status_code == 200
    studio_titles = {m["title"] for m in r_studio.json()["items"]}
    assert {"The Housemaid", "Aimless Bullet", "The Coachman"}.issubset(studio_titles)


def test_imdb_rating_sorting_and_min_votes_filter(api_client: TestClient) -> None:
    # Default min_votes=500 excludes the 14-vote 9.7/10 obscure movie
    r_default = api_client.get(
        "/api/movies",
        params={"sort": "imdb_rating_desc", "min_votes": 500, "country": "ALL", "page_size": 50},
    )
    assert r_default.status_code == 200
    items_500 = r_default.json()["items"]
    assert len(items_500) == 24
    assert all(m["imdb_votes"] >= 500 for m in items_500)
    assert "Midnight on the Volga" not in [m["title"] for m in items_500]
    ratings_desc = [m["imdb_rating"] for m in items_500]
    assert ratings_desc == sorted(ratings_desc, reverse=True)
    assert items_500[0]["title"] == "Gol Maal"  # 8.5

    # Toggling min_votes=0 reveals the 14-vote 9.7/10 movie at the top
    r_zero = api_client.get(
        "/api/movies",
        params={"sort": "imdb_rating_desc", "min_votes": 0, "country": "ALL", "page_size": 50},
    )
    assert r_zero.status_code == 200
    items_0 = r_zero.json()["items"]
    assert len(items_0) == 25
    assert items_0[0]["title"] == "Midnight on the Volga"
    assert items_0[0]["imdb_rating"] == 9.7

    # Ascending IMDb rating sort
    r_asc = api_client.get(
        "/api/movies",
        params={"sort": "imdb_rating_asc", "min_votes": 500, "country": "ALL", "page_size": 50},
    )
    assert r_asc.status_code == 200
    ratings_asc = [m["imdb_rating"] for m in r_asc.json()["items"]]
    assert ratings_asc == sorted(ratings_asc)


def test_country_availability_filtering(api_client: TestClient) -> None:
    # The Legend of Paul and Paula is allowed ONLY in DE, AT, CH
    r_us = api_client.get("/api/movies", params={"country": "US", "min_votes": 0, "page_size": 50})
    us_titles = {m["title"] for m in r_us.json()["items"]}
    assert "The Legend of Paul and Paula" not in us_titles
    assert "His Girl Friday" in us_titles
    assert "Metropolis" in us_titles

    # In DE: Paul and Paula IS available; His Girl Friday and Metropolis (blocked in DE) are excluded
    r_de = api_client.get("/api/movies", params={"country": "DE", "min_votes": 0, "page_size": 50})
    de_titles = {m["title"] for m in r_de.json()["items"]}
    assert "The Legend of Paul and Paula" in de_titles
    assert "His Girl Friday" not in de_titles
    assert "Metropolis" not in de_titles

    # In ALL: all 25 seeded movies appear
    r_all = api_client.get("/api/movies", params={"country": "ALL", "min_votes": 0, "page_size": 50})
    assert r_all.json()["total"] == 25


def test_movie_detail_and_manual_override(api_client: TestClient) -> None:
    resp = api_client.get("/api/movies/tt0079944", params={"country": "US"})
    assert resp.status_code == 200
    detail = resp.json()
    assert detail["title"] == "Stalker"
    assert detail["director"] == "Andrei Tarkovsky"
    assert len(detail["lead_cast"]) == 5
    assert detail["lead_cast"][0]["name"] == "Aleksandr Kaydanovskiy"
    assert detail["lead_cast"][0]["character"] == "Stalker"
    assert len(detail["uploads"]) == 2
    assert detail["uploads"][0]["watch_url"].startswith("https://www.youtube.com/watch?v=")
    assert detail["uploads"][0]["embeddable"] is True
    assert detail["uploads"][0]["runtime_verified"] is True
    assert detail["uploads"][0]["official_runtime_minutes"] == 162

    # Runtime-verified-only filter returns verified movies
    rv = api_client.get("/api/movies", params={"runtime_verified_only": "true", "country": "ALL"})
    assert rv.status_code == 200
    assert rv.json()["total"] >= 20
    assert all(m["runtime_verified"] is True for m in rv.json()["items"])

    # Manual unmatch + re-match override
    vid = detail["uploads"][0]["video_id"]
    unmatch = api_client.patch(f"/api/uploads/{vid}/match", json={"imdb_id": None})
    assert unmatch.status_code == 200
    assert unmatch.json()["imdb_id"] is None

    rematch = api_client.patch(f"/api/uploads/{vid}/match", json={"imdb_id": "tt0079944"})
    assert rematch.status_code == 200
    assert rematch.json()["match_status"] == "manual"
