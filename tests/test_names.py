import pytest

from app.names import match_player, norm_name


@pytest.mark.parametrize("raw, expected", [
    ("Nikola Jokić", "nikola jokic"),
    ("Luka Dončić", "luka doncic"),
    ("Jaren Jackson Jr.", "jaren jackson"),
    ("Jaren Jackson Jr", "jaren jackson"),
    ("Dereck Lively II", "dereck lively"),
    ("Robert Williams III", "robert williams"),
    ("De'Aaron Fox", "deaaron fox"),
    ("De’Aaron Fox", "deaaron fox"),
    ("Shai Gilgeous-Alexander", "shai gilgeous alexander"),
    ("Karl-Anthony Towns", "karl anthony towns"),
    ("  P.J.   Washington ", "pj washington"),
    ("Lively II, Dereck", "lively dereck"),
    ("", ""),
])
def test_norm_name(raw, expected):
    assert norm_name(raw) == expected


CANDS = {
    norm_name("Shai Gilgeous-Alexander"): 1,
    norm_name("Jaren Jackson Jr."): 2,
    norm_name("Nicolas Claxton"): 3,
    norm_name("Jalen Williams"): 4,
    norm_name("Jaylin Williams"): 5,
    norm_name("Cameron Johnson"): 6,
}


def test_exact_match_handles_accents_suffixes():
    assert match_player("Shai Gilgeous Alexander", CANDS, overrides={}) == 1
    assert match_player("Jaren Jackson", CANDS, overrides={}) == 2


def test_override_wins():
    ov = {"Nic Claxton": "Nicolas Claxton"}
    assert match_player("Nic Claxton", CANDS, overrides=ov) == 3


def test_initial_fallback_unique():
    assert match_player("Cam Johnson", CANDS, overrides={}) == 6
    assert match_player("N. Claxton", CANDS, overrides={}) == 3


def test_initial_fallback_ambiguous_returns_none():
    assert match_player("J. Williams", CANDS, overrides={}) is None


def test_no_match():
    assert match_player("Nobody Here", CANDS, overrides={}) is None
    assert match_player("", CANDS, overrides={}) is None
