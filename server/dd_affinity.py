"""Local Team Affinity tracks and division Moments index."""

from dataclasses import dataclass

import dd_programs as programs


AFFINITY = 10015
CLUB_GROUP = 10030
AL_GROUP, NL_GROUP = 10007, 10008
TRACK_BASE = 26500
FAN_BASE = 26530
BLUE_JAYS = 4
TEMPLATE = 'local (template from Blue Jays)'
DIVISIONS = ('AL East', 'AL Central', 'AL West', 'NL East', 'NL Central', 'NL West')
DIVISION_KEYS = ('ALE', 'ALC', 'ALW', 'NLE', 'NLC', 'NLW')


@dataclass(frozen=True)
class Club:
    name: str
    abbreviation: str
    hitter: str
    pitcher: str


# LE90 club order. Boss identities are local selections from the imported Jolt series.
CLUBS = tuple(Club(*row) for row in (
    ('Orioles', 'BAL', 'Adam Jones', "Darren O'Day"),
    ('Red Sox', 'BOS', 'David Ortiz', 'Dennis Eckersley'),
    ('Yankees', 'NYY', 'Derek Jeter', 'Andy Pettitte'),
    ('Rays', 'TB', 'Fred McGriff', 'Drew Rasmussen'),
    ('Blue Jays', 'TOR', 'José Bautista', 'Roger Clemens'),
    ('White Sox', 'CWS', 'Harold Baines', 'Rich Gossage'),
    ('Guardians', 'CLE', 'Jim Thome', 'Corey Kluber'),
    ('Tigers', 'DET', 'Hank Greenberg', 'Hal Newhouser'),
    ('Royals', 'KC', 'Mike Moustakas', 'Jeff Suppan'),
    ('Twins', 'MIN', 'Justin Morneau', 'Johan Santana'),
    ('Astros', 'HOU', 'Jeff Bagwell', 'Billy Wagner'),
    ('Angels', 'LAA', 'Wally Joyner', 'Jered Weaver'),
    ('Athletics', 'OAK', 'Jason Giambi', 'Vida Blue'),
    ('Mariners', 'SEA', 'Mike Cameron', 'Cliff Lee'),
    ('Rangers', 'TEX', 'Rafael Palmeiro', 'Gaylord Perry'),
    ('Braves', 'ATL', 'Terry Pendleton', 'Greg Maddux'),
    ('Marlins', 'MIA', 'Gary Sheffield', 'Al Leiter'),
    ('Mets', 'NYM', 'Mike Piazza', 'Tom Seaver'),
    ('Phillies', 'PHI', 'Chase Utley', 'Steve Carlton'),
    ('Nationals', 'WAS', 'Andre Dawson', 'Pedro Martinez'),
    ('Cubs', 'CHC', 'Ryne Sandberg', 'Jake Arrieta'),
    ('Reds', 'CIN', "Paul O'Neill", 'Rob Dibble'),
    ('Brewers', 'MIL', 'Ted Simmons', 'CC Sabathia'),
    ('Pirates', 'PIT', 'Roberto Clemente', 'Bert Blyleven'),
    ('Cardinals', 'STL', 'Matt Carpenter', 'Lee Smith'),
    ('Diamondbacks', 'ARI', 'Luis Gonzalez', 'Corbin Burnes'),
    ('Rockies', 'COL', 'Larry Walker', 'Ubaldo Jiménez'),
    ('Dodgers', 'LAD', 'Gil Hodges', 'Eric Gagne'),
    ('Padres', 'SD', 'Chase Headley', 'Yu Darvish'),
    ('Giants', 'SF', 'Chili Davis', 'Juan Marichal'),
))


def club_label(index):
    return 'Toronto Blue Jays' if index == BLUE_JAYS else CLUBS[index].name


def track(index):
    club = CLUBS[index]
    recorded = index == BLUE_JAYS
    name = club.name
    source = 'recorded' if recorded else TEMPLATE
    prefix = '' if recorded else f'{name} '
    item, card, pack = programs.item, programs.card, programs.pack
    live = programs.product(f'Live Series {name} Pack', 'Contains 4 Live Series players.',
                            f'PACK_TA_LIVE_{club.abbreviation}', club=index, series='Live', count=4, band=(0, 99))
    uniforms = programs.product(f'{name} Uniforms Choice', 'Local home and road uniforms.',
                                rounds=((1, (item(f'{name} Home Uniform', 5),
                                             item(f'{name} Road Uniform', 5))),))
    featured_hitter = card(club.hitter, 'Jolt', 99, club.abbreviation)
    featured_pitcher = card(club.pitcher, 'Jolt', 99, club.abbreviation)
    rewards = (
        item(f'{prefix}Fog Horn'), pack(live), item('Blue Jays 2004-2011 Icon' if recorded
                                                    else f'{name} Historic Icon'), item(f'{name} Banner'),
        card(f'{name} Future Stars (name unread)' if recorded else f'{name} Future Stars Player', 'Future Stars', 83),
        item(f'{name} Alternate Icon'), pack(uniforms),
        card('Carlos Delgado', 'Contributor', 83, club.abbreviation) if recorded
        else card(club.hitter, 'Jolt', 83, club.abbreviation),
        item(f'{name} Bat', 2), item(f'{name} Mascot Icon'), programs.xp(4500),
        item(f'{name} Nike City Connect Icon'), item(f'{name} City Connect Banner'),
        item(f'{name} City Connect Bat', 2), featured_hitter, pack(uniforms), programs.BALLIN,
        programs.stubs(500), pack(uniforms), featured_pitcher,
    )
    levels = tuple((points, (reward,)) for points, reward in zip(
        (2500, *range(5000, 95000, 5000), 100000), rewards))
    hitter_name = {0: 'Baltimore Roots', 2: 'Captain Clutch', 4: 'Flip the Script', 5: 'Line Drive Legend'}.get(
        index, f'{club.hitter} Jolt Moment')
    pitcher_name = 'Rocket Fuel' if recorded else f'{club.pitcher} Jolt Moment'
    tasks = (
        programs.moment(hitter_name, '1 PA', 'Tally 1 Hit.', 10000, 'Start Here!', source),
        programs.moment(pitcher_name, '' if recorded else '3 outs', '' if recorded else 'Pitch 1 Inning.',
                        0 if recorded else 10000, 'Start Here!', source),
        *(programs.mission(f'club-{stat}', f'{label} w/ {name}', count, points, 'Missions', stat,
                           selector=('club', index), repeatable=stat == 'pxp',
                           provenance=source if known else ('local (unread in recording)' if recorded else TEMPLATE))
          for label, stat, count, points, known in (
              ('REPEATABLE: XP', 'pxp', 2000, 5000, False),
              ('Hits', 'hits', 15, 5000, True), ('Win', 'wins', 1, 5000, True),
              ('Ks', 'strikeouts', 15, 5000, False), ('HR', 'home_runs', 5, 10000, True),
              ('IP', 'innings', 10, 5000, False), ('Runs', 'runs', 20, 10000, True),
              ('TB', 'total_bases', 100, 15000, True),
          )),
        programs.mission('captain', f'XP w/ Diamond {club.hitter}', 2000, 10000, 'Missions', 'pxp',
                         selector=('exact', (featured_hitter.value,)),
                         provenance='local (count and reward unread)' if recorded else TEMPLATE),
    )
    return programs.Program(TRACK_BASE + index, f'affinity-{index}', club_label(index), levels, tasks,
                            CLUB_GROUP + index, f'Earn {name} rewards!', source, club=index)


def fan(index):
    name = CLUBS[index].name
    provenance = 'local (Blue Jays #1 Fan track unread)' if index == BLUE_JAYS else TEMPLATE
    reward = programs.item(f'{name} #1 Fan Icon')
    task = programs.mission('team-build', f'Own 40 {name} Cards', 40, 10000, 'Team Build', 'owned',
                            modes=('Inventory',), provenance=provenance)
    return programs.Program(FAN_BASE + index, f'fan-{index}', f'{name} #1 Fan', ((10000, (reward,)),),
                            (task,), CLUB_GROUP + index, 'Earn #1 Fan Icon!', provenance, club=index)


TRACKS = tuple(track(index) for index in range(len(CLUBS)))
FANS = tuple(fan(index) for index in range(len(CLUBS)))
PROGRAMS = tuple(program for pair in zip(TRACKS, FANS) for program in pair)
INDEX = {program.id: program for program in PROGRAMS}
MOMENTS = tuple(
    programs.Moment(TRACKS[club], TRACKS[club].tasks[role], 28200 + club * 2 + role,
                    26800 + (club // 5) * 2 + role, 31200 + club * 2 + role,
                    f'Team Affinity: Jolt {"Hitters" if role == 0 else "Pitchers"} – {DIVISION_KEYS[club // 5]}',
                    actor, club)
    for club, metadata in enumerate(CLUBS)
    for role, actor in enumerate((metadata.hitter, metadata.pitcher))
)


def owned_count(dd, state, club):
    return sum(dd.cards[item].team == club for item in dd.owned(state))


def sync_owned(dd, club_indices):
    if not dd.has_team:
        return
    state = dict(dd.state)
    changed = False
    for index in club_indices:
        program = FANS[index]
        task = program.tasks[0]
        count = min(owned_count(dd, state, index), task.target)
        before = programs.saved_program(state, program).get('units', {}).get(task.key, 0)
        if count == task.target and count > before:
            changed |= programs.credit(dd, state, program, f'owned-{count}', {task.key: count - before})
    if changed:
        dd.save(state)


def club_indices(group, team_code=None):
    if team_code is not None and str(team_code).isdigit() and 0 <= int(team_code) < 30:
        return (int(team_code),)
    if group == AFFINITY:
        return range(30)
    if group in (AL_GROUP, NL_GROUP):
        start = 0 if group == AL_GROUP else 15
        return range(start, start + 15)
    if CLUB_GROUP <= group < CLUB_GROUP + 30:
        return (group - CLUB_GROUP,)
    return ()


def reply(dd, node, response, route, params):
    requested = int(params.get('program_id', 0) or 0)
    if requested in INDEX and route in ('program.view', 'program.overview', 'program.mission_details', 'mission.view_client'):
        sync_owned(dd, (INDEX[requested].club,))
        return programs.program_reply(dd, node, response, route, params, extra_programs=PROGRAMS)
    if route not in ('program.list', 'program.list_filtered', 'program.team_progress'):
        return False
    raw_group = params.get('program_group_id', params.get('filter_id', 0))
    group = int(raw_group) if str(raw_group).isdigit() else {'al': AL_GROUP, 'nl': NL_GROUP}.get(str(raw_group).lower(), 0)
    if route == 'program.team_progress':
        group = group or AFFINITY
    selected = club_indices(group, params.get('team_id') if group or route == 'program.team_progress' else None)
    if not selected:
        return False
    sync_owned(dd, selected)
    tabs = node(response, 'leagues')
    for league_id, name in ((AL_GROUP, 'American League'), (NL_GROUP, 'National League')):
        node(tabs, 'league', id=league_id, name=name, program_group_id=league_id)
    rows = node(response, 'programs', display_mode=0)
    teams = node(response, 'teams')
    for index in selected:
        club = CLUBS[index]
        team = node(teams, 'team', id=index, team_id=index, name=club_label(index), abbreviation=club.abbreviation,
                    division=DIVISIONS[index // 5], program_group_id=CLUB_GROUP + index,
                    texture_name=f'TEAM_LOGO_{club.abbreviation}', provenance=TRACKS[index].provenance)
        children = node(team, 'programs')
        for program in (TRACKS[index], FANS[index]):
            programs.emit_program(dd, node, rows, program)
            programs.emit_program(dd, node, children, program)
    node(response, 'active_program', id=TRACKS[selected[0]].id, name_short=TRACKS[selected[0]].name)
    return True
