"""Admin-only design lab renders every variant and is closed to non-admins."""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
from app import create_app, db
from app.models.user import User


@pytest.fixture
def client_for():
    app = create_app('testing')
    with app.app_context():
        db.create_all()
        ids = {}
        for role in ('admin', 'player'):
            u = User(email=f'{role}@test.local', name=role, role=role, password_hash='x')
            db.session.add(u)
            db.session.commit()
            ids[role] = u.id

    def make(role):
        c = app.test_client()
        with c.session_transaction() as s:
            s['_user_id'] = str(ids[role])
            s['_fresh'] = True
        return c
    yield make
    with app.app_context():
        db.drop_all()


@pytest.mark.parametrize('v', ['a', 'b', 'c', 'zzz'])
def test_admin_sees_each_variant(client_for, v):
    r = client_for('admin').get(f'/admin/design-lab?v={v}')
    assert r.status_code == 200
    assert b'Design lab' in r.data and b'Standings' in r.data


def test_player_is_forbidden(client_for):
    assert client_for('player').get('/admin/design-lab').status_code == 403


def test_defaults_to_league_with_completed_weeks(client_for):
    from flask import current_app
    from app.services.league_service import create_league, create_week_tournament
    c = client_for('admin')
    with c.application.app_context():
        done = create_league('Finished Season', num_weeks=2)
        create_week_tournament(done, 1).status = 'completed'
        create_league('Brand New Season', num_weeks=6)  # newer, nothing played
        db.session.commit()
    body = c.get('/admin/design-lab').data
    assert b'Finished Season' in body and b'Brand New Season' not in body
