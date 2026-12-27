from app.live import live_chance, play_changes


def _play(text, kind, ath, scoring=False, value=0):
    return {"text": text, "type": {"text": kind}, "scoringPlay": scoring, "scoreValue": value,
            "participants": [{"athlete": {"id": a}} for a in ath]}


def test_play_changes_credit_the_right_players():
    assert play_changes(_play("A makes 26-foot three point jumper (B assists)", "Jump Shot", ["1", "2"], True, 3)) == \
        [("1", "pts", 3), ("1", "3pm", 1), ("2", "ast", 1)]
    assert play_changes(_play("A defensive rebound", "Defensive Rebound", ["1"])) == [("1", "reb", 1)]
    assert play_changes(_play("A bad pass turnover (B steals)", "Bad Pass Turnover", ["1", "2"])) == [("2", "stl", 1)]
    assert play_changes(_play("B blocks A's layup", "Layup Shot", ["1", "2"])) == [("2", "blk", 1)]
    assert play_changes(_play("Team rebound", "Offensive Rebound", [])) == []


def test_live_chance_follows_pace():
    leg = {"market": "pts", "line": 20.5, "our_chance": 0.55, "side": "over"}
    ahead = live_chance(leg, 14, 24, 48, "alive")
    behind = live_chance(leg, 6, 24, 48, "alive")
    assert behind < 0.55 < ahead
    assert live_chance(leg, 25, 30, 48, "cleared") == 1.0
    assert live_chance({**leg, "side": "under"}, 25, 30, 48, "dead") == 0.0
    assert live_chance(leg, 0, 0, 48, "alive") == 0.55          # before tip: the model's chance
