"""Unit tests for noisy YouTube title normalization and 4-digit year extraction."""

from __future__ import annotations

import pytest

from backend.services.matcher import normalize_youtube_title


@pytest.mark.parametrize(
    ("raw_title", "expected_title", "expected_year"),
    [
        (
            "Stalker (1979) | Full Movie [4K Restoration] | Andrei Tarkovsky | English Subtitles",
            "Stalker",
            1979,
        ),
        (
            "[FULL MOVIE] Night of the Living Dead (1968) - HD Remastered",
            "Night of the Living Dead",
            1968,
        ),
        (
            "2001: A Space Odyssey (1968) | Full Movie | HD 1080p",
            "2001: A Space Odyssey",
            1968,
        ),
        (
            "1917 (2019) [Official Full Movie] 4K",
            "1917",
            2019,
        ),
        (
            "1984 (1984) | Full Movie | Official",
            "1984",
            1984,
        ),
        (
            "Blade Runner 2049 (2017) | Full Movie [UHD]",
            "Blade Runner 2049",
            2017,
        ),
        (
            "Anand (1971) | Full Hindi Movie | Rajesh Khanna, Amitabh Bachchan | Rajshri",
            "Anand",
            1971,
        ),
        (
            "Metropolis 1927 Full Movie English Subtitles",
            "Metropolis",
            1927,
        ),
        (
            "His Girl Friday - 1940 - Official Free Movie | FilmRise Movies",
            "His Girl Friday",
            1940,
        ),
        (
            "The General [1926] (Complete Film) [2160p]",
            "The General",
            1926,
        ),
        (
            "Classic Mystery Feature 1080p Full HD (Full Movie)",
            "Classic Mystery Feature",
            None,
        ),
        (
            "Die Legende von Paul und Paula (1973) | Ganzer Spielfilm | DEFA Filmwelt",
            "Die Legende von Paul und Paula",
            1973,
        ),
        (
            "Force Full Movie | John Abraham, Genelia D'Souza | Action Thriller | 4K Movie",
            "Force",
            None,
        ),
        (
            "Drishyam Full Hindi Movie | अजय देवगन की चालाकी | 4K Movie | Ajay Devgn",
            "Drishyam",
            None,
        ),
        (
            "Mohenjo Daro Full Movie | Hrithik Roshan, Pooja Hegde | Drama | Hindi 4K Movie (2016)",
            "Mohenjo Daro",
            2016,
        ),
        (
            "Gangs of Wasseypur (2012) Full Hindi Movie | Manoj Bajpayee | Nawazuddin Siddiqui",
            "Gangs of Wasseypur",
            2012,
        ),
        (
            "Margarita with a Straw | Kalki Koechlin's Powerful Love Story | Superhit 4K Movie | Full Moive",
            "Margarita with a Straw",
            None,
        ),
        (
            "RAGHUVEER Full Movie - Suneil Shetty, Shilpa Shirodkar | Best Action Picture",
            "RAGHUVEER",
            None,
        ),
    ],
)
def test_normalize_youtube_title(raw_title: str, expected_title: str, expected_year: int | None) -> None:
    cleaned, year = normalize_youtube_title(raw_title)
    assert cleaned == expected_title
    assert year == expected_year
