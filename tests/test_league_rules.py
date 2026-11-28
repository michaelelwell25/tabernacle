"""League rules: bye cap, late-join bonus cap, wins-first tiebreaker."""
import sys
import os
from collections import Counter
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from app import create_app, db
from app.models import Tournament, Player, Pod
from app.services.league_service import (
    create_league, create_week_tournament, get_or_create_league_player,
    add_player_to_week, calculate_league_standings,
)
from app.services.pairing_service import generate_swiss_pairings


@pytest.fixture
def app():
    app = create_app('testing')
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


def _tournament(n, allow_byes=True):
    t = Tournament(name=f'{n}p', date=date.today(), status='active', current_round=0,
                   scoring_system='3-1-0-0', bye_points=1, allow_byes=allow_byes)
    db.session.add(t)
    db.session.flush()
    for i in range(n):
        db.session.add(Player(tournament_id=t.id, name=f'P{i}', dropped=False))
    db.session.commit()
    return t


def _shape(round_obj):
    pods = Pod.query.filter_by(round_id=round_obj.id).all()
    byes = sum(p.get_player_count() for p in pods if p.is_bye)
    sizes = sorted(p.get_player_count() for p in pods if not p.is_bye)
    return byes, sizes


@pytest.mark.parametrize('n,byes,sizes', [
    (8, 0, [4, 4]),
    (9, 1, [4, 4]),
    (10, 2, [4, 4]),
    (11, 0, [3, 4, 4]),   # 3 left over -> one 3-pod, never 3 byes
    (7, 0, [3, 4]),
    (15, 0, [3, 4, 4, 4]),
])
def test_never_more_than_two_byes(app, n, byes, sizes):
    t = _tournament(n)
    for rd in (1, 2, 3):
        got_byes, got_sizes = _shape(generate_swiss_pairings(t.id, rd))
        assert (got_byes, got_sizes) == (byes, sizes)
        t.current_round = rd
        db.session.commit()


def _play_week(league, week, names, winners=()):
    t = create_week_tournament(league, week)
    for name in names:
        add_player_to_week(get_or_create_league_player(league.id, name, week), t)
    t.status = 'active'
    db.session.commit()
    rnd = generate_swiss_pairings(t.id, 1)
    for pod in rnd.pods:
        for a in pod.assignments:
            won = a.player.name in winners
            a.placement = 1 if won else None
            a.points_earned = 3 if won else 0
    t.status = 'completed'
    db.session.commit()


def test_late_join_bonus_capped_at_two(app):
    lg = create_league('L', num_weeks=6)
    for wk in range(1, 6):
        create_week_tournament(lg, wk).status = 'completed'
    db.session.commit()
    _play_week(lg, 6, ['A', 'B', 'C', 'D'])
    s = {x['league_player'].name: x for x in calculate_league_standings(lg)}
    assert s['A']['joined_week'] == 6
    assert s['A']['late_join_pts'] == 2
    assert s['A']['league_points'] == 3  # 1 check-in + 2 capped bonus


def test_tie_on_points_goes_to_more_wins(app):
    lg = create_league('L', num_weeks=6)
    # Week 1: W wins one pod (3 + 1 check-in = 4). A, B, C just check in.
    _play_week(lg, 1, ['W', 'A', 'B', 'C'], winners={'W'})
    # A attends three more weeks with no wins -> 4 points, tied with W.
    for wk in (2, 3, 4):
        _play_week(lg, wk, ['A', 'B', 'C', 'D'])
    s = calculate_league_standings(lg)
    by_name = {x['league_player'].name: x for x in s}
    assert by_name['W']['league_points'] == by_name['A']['league_points'] == 4
    assert by_name['W']['rank'] < by_name['A']['rank']


def _seats(round_obj):
    return {a.player.name: a.seat_position for pod in round_obj.pods if not pod.is_bye
            for a in pod.assignments}


def _run_night(league, week, names, rounds=3):
    t = create_week_tournament(league, week)
    for name in names:
        add_player_to_week(get_or_create_league_player(league.id, name, week), t)
    t.status = 'active'
    db.session.commit()
    seats = {n: [] for n in names}
    for rd in range(1, rounds + 1):
        r = generate_swiss_pairings(t.id, rd)
        for n, s in _seats(r).items():
            seats[n].append(s)
        for pod in r.pods:
            for i, a in enumerate(pod.assignments):
                a.placement = 1 if i == 0 else None
                a.points_earned = 3 if i == 0 else 0
        t.current_round = rd
        db.session.commit()
    t.status = 'completed'
    db.session.commit()
    return seats


@pytest.mark.parametrize('trial', range(5))  # seat ties are random; repeat
def test_seats_balance_across_league_weeks(app, trial):
    lg = create_league('L', num_weeks=6)
    names = ['A', 'B', 'C', 'D']
    week1 = _run_night(lg, 1, names)
    for n in names:
        assert len(set(week1[n])) == 3  # within-night rotation still holds
    week2 = _run_night(lg, 2, names, rounds=1)
    for n in names:
        missed = ({1, 2, 3, 4} - set(week1[n])).pop()
        assert week2[n] == [missed]


def test_season_seat_spread_stays_tight(app):
    # 6 weeks x 3 rounds, 4 players: everyone gets each seat 4-5 times (18 games / 4 seats)
    lg = create_league('L', num_weeks=6)
    names = ['A', 'B', 'C', 'D']
    totals = {n: Counter() for n in names}
    for wk in range(1, 7):
        for n, seats in _run_night(lg, wk, names).items():
            totals[n].update(seats)
    for n in names:
        assert max(totals[n].values()) - min(totals[n][s] for s in (1, 2, 3, 4)) <= 1
