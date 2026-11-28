from flask import Blueprint, render_template, redirect, url_for, flash, abort, request
from flask_login import current_user
from app import db
from app.models.user import User
from app.models.tournament import Tournament
from app.models.league import League
from app.models.invite import InviteToken

bp = Blueprint('admin', __name__, url_prefix='/admin')


@bp.before_request
def admin_required():
    if not current_user.is_authenticated or not current_user.is_admin():
        abort(403)


@bp.route('/')
def dashboard():
    users = User.query.order_by(User.created_at.desc()).all()
    user_data = []
    for u in users:
        user_data.append({
            'user': u,
            'tournament_count': u.tournaments.count(),
            'league_count': u.leagues.count(),
        })
    invites = InviteToken.query.order_by(InviteToken.created_at.desc()).all()
    return render_template('admin/dashboard.html', user_data=user_data, invites=invites)


@bp.route('/users/<int:user_id>/toggle-role', methods=['POST'])
def toggle_role(user_id):
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash("You can't change your own role.", 'error')
        return redirect(url_for('admin.dashboard'))
    if user.role == 'admin':
        user.role = 'to'
    elif user.role == 'to':
        user.role = 'player'
    else:
        user.role = 'to'
    db.session.commit()
    flash(f'{user.name} is now {user.role.upper()}.', 'success')
    return redirect(url_for('admin.dashboard'))


@bp.route('/users/<int:user_id>/delete', methods=['POST'])
def delete_user(user_id):
    user = User.query.get_or_404(user_id)
    if user.id == current_user.id:
        flash("You can't delete yourself.", 'error')
        return redirect(url_for('admin.dashboard'))

    # Reassign tournaments and leagues to current admin
    Tournament.query.filter_by(owner_id=user.id).update({'owner_id': current_user.id})
    League.query.filter_by(owner_id=user.id).update({'owner_id': current_user.id})

    db.session.delete(user)
    db.session.commit()
    flash(f'{user.name} has been deleted. Their tournaments/leagues were reassigned to you.', 'success')
    return redirect(url_for('admin.dashboard'))


@bp.route('/invites/create', methods=['POST'])
def create_invite():
    invite = InviteToken(role='to')
    db.session.add(invite)
    db.session.commit()
    flash('TO invite link created!', 'success')
    return redirect(url_for('admin.dashboard'))


@bp.route('/invites/<int:invite_id>/delete', methods=['POST'])
def delete_invite(invite_id):
    invite = InviteToken.query.get_or_404(invite_id)
    db.session.delete(invite)
    db.session.commit()
    flash('Invite deleted.', 'success')
    return redirect(url_for('admin.dashboard'))


# --- Design lab (admin-only UI direction preview; touches no real page) ------

_LAB_VARIANTS = {
    'a': ('House polish', 'Your dark theme, Inter and gold, with gold reserved for the one thing that matters on each screen'),
    'b': ('Tournament program', 'Warm dark, serif page titles, ember accent, like a printed event bracket'),
    'c': ('Scoreboard', 'Ink dark, mono figures, teal accent, seats as keycaps, built to read on a TV'),
}

_LAB_SNAPSHOT = {
    'league': {'name': 'Resistance CEDH league', 'weeks': 6, 'weeks_done': 6, 'status': 'Completed', 'players': 23},
    'standings': [
        (1, 'AngelCypher', 30, 8, 9, 1, .444, .233, 6, 0), (2, 'Wilderness Reclamations', 26, 7, 6, 2, .467, .220, 5, 0),
        (3, 'gah_baye', 21, 5, 10, 3, .278, .234, 6, 0), (4, 'Lem-Shane', 18, 4, 13, 0, .235, .249, 6, 0),
        (5, 'AMCoffee', 15, 3, 12, 2, .176, .269, 6, 0), (6, 'Nybar', 13, 3, 6, 2, .273, .210, 4, 0),
        (7, 'Jordan L.', 12, 3, 0, 0, 1.0, .270, 1, 2), (8, 'DJRketcher', 11, 2, 12, 1, .133, .263, 5, 0),
        (9, 'Ian Berg', 9, 2, 6, 1, .222, .245, 3, 0), (10, 'Paradigm', 6, 1, 7, 1, .111, .279, 3, 0),
    ],
    'round': {'label': 'Week 5 · Round 1', 'pods': [
        {'table': 1, 'bye': False, 'draw': False, 'seats': [('AngelCypher', True), ('gah_baye', False), ('Lem-Shane', False), ('Jason S', False)]},
        {'table': 2, 'bye': False, 'draw': False, 'seats': [('Paradigm', False), ('lichking4390', False), ('Wilderness Reclamations', True), ('Nybar', False)]},
        {'table': 3, 'bye': True, 'draw': False, 'seats': [('AMCoffee', False)]},
    ]},
}


def _lab_live_data(league_id=None):
    from app.models.round import Round
    from app.services.league_service import calculate_league_standings
    if league_id:
        league = League.query.get(league_id)
    else:  # newest league that has finished at least one week
        league = League.query.join(Tournament, Tournament.league_id == League.id).filter(
            Tournament.status == 'completed').order_by(League.id.desc()).first()
    if not league:
        return None
    st = calculate_league_standings(league)
    weeks = Tournament.query.filter_by(league_id=league.id).order_by(Tournament.week_number.desc()).all()
    done = sum(1 for t in weeks if t.status == 'completed')
    rnd = None
    for t in weeks:
        rnd = Round.query.filter_by(tournament_id=t.id, is_playoff=False).order_by(Round.round_number.desc()).first()
        if rnd:
            rnd_label = f'Week {t.week_number} · Round {rnd.round_number}'
            break
    pods = []
    if rnd:
        for pod in rnd.pods.order_by('pod_number'):
            asg = pod.assignments.order_by('seat_position').all()
            won = [a.placement == 1 for a in asg]
            pods.append({'table': pod.table_number or pod.pod_number, 'bye': pod.is_bye,
                         'draw': pod.status == 'completed' and not pod.is_bye and not any(won),
                         'seats': [(a.player.name, w) for a, w in zip(asg, won)]})
    return {
        'league': {'name': league.name, 'weeks': league.num_weeks, 'weeks_done': done,
                   'status': 'Completed' if done and done == league.num_weeks else 'In progress',
                   'players': len(st)},
        'standings': [(s['rank'], s['league_player'].name, s['league_points'], s['wins'], s['losses'], s['draws'],
                       s['win_pct'], s['opp_win_pct'], s['weeks_played'], s['late_join_pts'])
                      for s in st if s['total_matches'] or s['checkins']][:10],
        'round': {'label': rnd_label, 'pods': pods} if rnd else None,
    }


@bp.route('/design-lab')
def design_lab():
    v = request.args.get('v', 'a')
    if v not in _LAB_VARIANTS:
        v = 'a'
    data = _lab_live_data(request.args.get('league', type=int)) or _LAB_SNAPSHOT
    return render_template('admin/design_lab.html', v=v, variants=_LAB_VARIANTS, **data)
