"""Local Team Affinity tracks and division Moments index."""

from dataclasses import dataclass, replace

import dd_programs as programs


AFFINITY = 10015
CLUB_GROUP = 10030
AL_GROUP, NL_GROUP = 10007, 10008
TRACK_BASE = 26500
FAN_BASE = 26530
BLUE_JAYS, BRAVES = 4, 15
TEMPLATE = 'local (Blue Jays and Braves template)'
FAN_TEMPLATE = 'local (Braves #1 Fan template)'
INFERRED = 'local (inferred from Braves)'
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
    return {BLUE_JAYS: 'Toronto Blue Jays', BRAVES: 'Atlanta Braves'}.get(index, CLUBS[index].name)


ART_CLUB = {'ARI': 'AZ', 'OAK': 'ATH', 'WAS': 'WSH'}
CLUB_IDS = {club.abbreviation: index for index, club in enumerate(CLUBS)}
CLUB_IDS.update({alias: CLUB_IDS[club] for club, alias in ART_CLUB.items()})
CLUB_IDS['FA'] = 511
# Stock wide panels pair with the colors of the club grid.
CLUB_TILE_COLORS = {
    'BAL': 'ORANGE', 'BOS': 'RED', 'NYY': 'NAVY', 'TB': 'BLUE', 'TOR': 'BLUE',
    'CWS': 'BLACK', 'CLE': 'RED', 'DET': 'NAVY', 'KC': 'BLUE', 'MIN': 'NAVY',
    'HOU': 'NAVY', 'LAA': 'RED', 'OAK': 'GREEN', 'SEA': 'TEAL', 'TEX': 'BLUE',
    'ATL': 'NAVY', 'MIA': 'TEAL', 'NYM': 'BLUE', 'PHI': 'RED', 'WAS': 'RED',
    'CHC': 'BLUE', 'CIN': 'RED', 'MIL': 'NAVY', 'PIT': 'BLACK', 'STL': 'RED',
    'ARI': 'BLACK', 'COL': 'PURPLE', 'LAD': 'BLUE', 'SD': 'BROWN', 'SF': 'BLACK',
}
CITY_CONNECT_26 = {'ATL', 'BAL', 'CIN', 'KC', 'MIL', 'PIT', 'SD', 'TEX'}
NO_CITY_CONNECT = {'ATH', 'NYY'}
CLUB_BATS = {
    'BAL': 'BALTIMOREORIOLES', 'BOS': 'BOSTONREDSOX', 'NYY': 'NEWYORKYANKEES',
    'TB': 'TAMPABAYRAYS', 'TOR': 'TORONTOBLUEJAYS', 'CWS': 'CHICAGOWHITESOX',
    'DET': 'DETROITTIGERS', 'KC': 'KANSASCITYROYALS', 'MIN': 'MINNESOTATWINS',
    'HOU': 'HOUSTONASTROS', 'LAA': 'LOSANGELESANGELS', 'ATH': 'ATHLETICS',
    'SEA': 'SEATTLEMARINERS', 'TEX': 'TEXASRANGERS', 'ATL': 'ATLANTABRAVES',
    'MIA': 'MIAMIMARLINS', 'NYM': 'NEWYORKMETS', 'PHI': 'PHILADELPHIAPHILLIES',
    'WSH': 'WASHINGTONNATIONALS', 'CHC': 'CHICAGOCUBS', 'CIN': 'CINCINNATIREDS',
    'MIL': 'MILWAUKEEBREWERS', 'PIT': 'PITTSBURGHPIRATES', 'STL': 'STLOUISCARDINALS',
    'AZ': 'ARIZONADIAMONDBACKS', 'COL': 'COLORADOROCKIES', 'LAD': 'LOSANGELESDODGERS',
    'SD': 'SANDIEGOPADRES', 'SF': 'SANFRANCISCOGIANTS',
}


def icon(name, stem, **presentation):
    return programs.item(name, sub_category_id=10005, texture_name_lg=stem, **presentation)


def banner(name, stem, **presentation):
    return programs.item(name, sub_category_id=10006, texture_name_sm=stem, **presentation)


def city_connect_art(club):
    if club in NO_CITY_CONNECT:
        return '', '', ''
    if club in CITY_CONNECT_26:
        return (f'ICON_{club}_CITYCONNECT26_LG', f'PROFILEBANNER_{club}_CITYCONNECT26_SM',
                f'BATSKIN_CITYCONNECT{club}2026')
    icon = 'ICON_CITYCONNECT_SEA_LG' if club == 'SEA' else f'ICON_{club}_CITYCONNECT_LG'
    return icon, f'PROFILEBANNER_{club}_CITYCONNECT_SM', f'BATSKIN_CITYCONNECT{club}'


TRACK_THRESHOLDS = (2500, *range(5000, 95000, 5000), 100000)
BRAVES_UNIFORMS = (
    ('Alternate', 'ALTR', 560), ('Home 1937', 'TB3H', 463), ('Home 1946', 'TB4H', 440),
    ('Home 1953', 'TB2H', 656), ('Home 1972', 'TB0H', 144), ('Home 1983', 'TB1H', 143),
    ('Alternate Road', 'ALTA', 147), ('Alternate Road 2008', 'TB3ALTA1', 738),
    ('Road 1937', 'TB3A', 464), ('Road 1946', 'TB4A', 441), ('Road 1953', 'TB2A', 657),
    ('Road 1972', 'TB0A', 149), ('Road 1983', 'TB1A', 148),
)
# Standard club kit IDs from MLBUNIS, in the club order above. Road IDs are home + 5.
HOME_KITS = (1, 11, 21, 31, 41, 51, 61, 71, 81, 91, 211, 101, 111, 121, 131,
             141, 151, 171, 181, 161, 191, 201, 221, 231, 241, 251, 261, 271, 281, 291)
TRACK_MISSIONS = (
    ('REPEATABLE: (PXP)', 'pxp', 2026, 15000, 'Tally 2,026 Parallel XP with {name} players.'),
    ('Hits', 'hits', 15, 5000, 'Tally 15 hits with {name} players.'),
    ('Win', 'wins', 1, 5000, 'Win one game with a {name} pitcher.'),
    ('Ks', 'strikeouts', 10, 10000, 'Tally 10 strikeouts with {name} players.'),
    ('HR', 'home_runs', 5, 10000, 'Tally 5 home runs with {name} players.'),
    ('IP', 'innings', 9, 10000, 'Tally 9 innings pitched with {name} players.'),
    ('Runs', 'runs', 20, 10000, 'Score 20 runs with {name} players.'),
    ('TB', 'total_bases', 100, 15000, 'Tally 100 total bases with {name} players.'),
)
LEGACY_TARGETS = {'club-pxp': 2000, 'club-strikeouts': 15, 'club-innings': 10, 'captain': 2000}
SELLABLE_SHOW = replace(programs.SHOW, no_sell=False)
SELLABLE_BALLIN = replace(programs.BALLIN, no_sell=False)


def track_moments(index, source):
    club = CLUBS[index]
    if index == BRAVES:
        pendleton = programs.moment('TP on a Roll', '1 PA',
                                    "Terry Pendleton's 1991 season was a masterclass in clutch hitting and leadership. "
                                    "His focus turned every at bat into a battle. Channel that determination and "
                                    "deliver at the plate. Tally 1 Hit. Tally 1 Run Batted In (RBI).",
                                    10000, 'Start Here!')
        maddux = programs.moment('Mad Dog Mentality', '1 inning',
                                 'Greg Maddux in 2001 was still a strike-painting machine who could beat you with '
                                 'his mind. Hit the corners and finish the frame untouched. '
                                 'Pitch 1 Inning. Strike Out 1 Batter (K). Do Not Give Up 1 Hit.',
                                 10000, 'Start Here!')
        return (replace(pendleton, key='moment-terrypendletonjoltmoment'),
                replace(maddux, key='moment-gregmadduxjoltmoment'))
    hitter = {0: 'Baltimore Roots', 2: 'Captain Clutch', 4: 'Flip the Script', 5: 'Line Drive Legend'}.get(
        index, f'{club.hitter} Jolt Moment')
    if index == BLUE_JAYS:
        pitcher = programs.moment('Rocket Fuel', '', '', 10000, 'Start Here!', INFERRED)
    else:
        pitcher = programs.moment(f'{club.pitcher} Jolt Moment', '3 outs', 'Pitch 1 Inning.',
                                  10000, 'Start Here!', source)
    return programs.moment(hitter, '1 PA', 'Tally 1 Hit.', 10000, 'Start Here!', source), pitcher


def track(index):
    club = CLUBS[index]
    toronto, atlanta = index == BLUE_JAYS, index == BRAVES
    source = 'recorded' if toronto or atlanta else TEMPLATE
    name = club.name
    label = club_label(index)
    item, card, pack = programs.item, programs.card, programs.pack
    abbreviation = ART_CLUB.get(club.abbreviation, club.abbreviation)
    city_icon, city_banner, city_bat = city_connect_art(abbreviation)
    club_bat = f'BATSKIN_{CLUB_BATS[abbreviation]}' if abbreviation in CLUB_BATS else ''
    live = programs.product(f'Live Series {name} Pack', 'Contains 4 Live Series players.',
                            f'PACK_TA_LIVE_{abbreviation}', club=index, series='Live', count=4, band=(0, 99))
    uniform_art = f'CPACK_UNIFORMS_{abbreviation}'
    uniform_club = 'ATHLETICS' if abbreviation == 'ATH' else abbreviation
    if atlanta:
        options = tuple(programs.uniform(f'Atlanta Braves {label}', f'UNI_ATL-{stem}', index, kit)
                        for label, stem, kit in BRAVES_UNIFORMS)
        three_uniforms = programs.product(
            'Atlanta Braves Uniforms Choice (3)',
            'Choose 3 Diamond Atlanta Braves Throwback or Alternate Uniform items.',
            uniform_art, rounds=((3, options),))
    else:
        options = (
            programs.uniform(f'{name} Home Uniform', f'UNI_{uniform_club}-HOME', index, HOME_KITS[index]),
            programs.uniform(f'{name} Road Uniform', f'UNI_{uniform_club}-AWAY', index, HOME_KITS[index] + 5),
        )
    uniforms = programs.product(f'{name} Uniforms Choice', 'Choose 1 uniform item (local pick count).',
                                uniform_art, rounds=((1, options),))
    featured_hitter = card(club.hitter, 'Jolt', 99, club.abbreviation)
    featured_pitcher = card(club.pitcher, 'Jolt', 99, club.abbreviation)
    city_rewards = (
        (icon(f'{name} Nike City Connect Icon', city_icon),),
        (banner(f'{name} City Connect Banner', city_banner),),
        (item(f'{name} City Connect Bat', 2, city_bat, slot_type_id=0),),
    )
    middle = city_rewards if city_icon and not atlanta else (
        (pack(uniforms),), (SELLABLE_SHOW,), (SELLABLE_BALLIN,))
    old_sound = item('Fog Horn' if toronto else f'{name} Fog Horn', texture='UNLOCKABLE_STADIUMSOUNDS',
                     sub_category_id=10001)
    old_83 = card(f'{name} Future Stars (name unread)' if toronto else f'{name} Future Stars Player',
                  'Future Stars', 83, recorded_club=club.abbreviation)
    second_83 = (card('Carlos Delgado', 'Contributor', 83, club.abbreviation) if toronto
                 else card(club.hitter, 'Jolt', 83, club.abbreviation))
    historic = '2004-2011' if toronto else '1972-1980' if atlanta else 'Historic'
    rewards = (
        (item('Sizzle', texture='UNLOCKABLE_STADIUMSOUNDS', sub_category_id=10001) if atlanta else old_sound,),
        (pack(live),),
        (icon(f'{label if atlanta else name} {historic} Icon', f'ICON_{abbreviation}_RETRO_LG',
              legacy_name='Braves Historic Icon' if atlanta else ''),),
        (banner(f'{label if atlanta else name} Banner', f'PROFILEBANNER_{abbreviation}_SM',
                legacy_name='Braves Banner' if atlanta else ''),),
        (card('Tom Glavine', '2nd Half Heroes', 83, 'ATL') if atlanta else old_83,),
        (icon(f'{label if atlanta else name} Alternate Icon', f'ICON_{abbreviation}_ABSTRACT_LG',
              legacy_name='Braves Alternate Icon' if atlanta else ''),),
        (pack(uniforms),),
        (card('Hank Aaron', 'All-Star', 83, 'ATL') if atlanta else second_83,),
        (item(f'{label if atlanta else name} Bat', 2, club_bat, slot_type_id=0,
              legacy_name='Braves Bat' if atlanta else ''),),
        (icon(f'{label if atlanta else name} Mascot Icon', f'ICON_{abbreviation}_MASCOT_LG',
              legacy_name='Braves Mascot Icon' if atlanta else ''),),
        (programs.xp(4500),),
        *middle,
        (featured_pitcher if atlanta else featured_hitter,),
        (pack(uniforms),), (SELLABLE_BALLIN,),
        (programs.stubs(500 if toronto else 1500),),
        (pack(three_uniforms if atlanta else uniforms),) * (1 if toronto else 2),
        (featured_hitter if atlanta else featured_pitcher,),
    )
    missions = [programs.mission(
        f'club-{stat}', f'{title} w/ {name}', target, points, 'Missions', stat,
        description=description.format(name=name), selector=('club', index), repeatable=stat == 'pxp',
        provenance=INFERRED if toronto and stat in ('pxp', 'strikeouts', 'innings') else source,
    ) for title, stat, target, points, description in TRACK_MISSIONS]
    jolt = featured_pitcher.value if atlanta else featured_hitter.value
    missions.insert(-1, programs.mission(
        'maddux-pxp' if atlanta else 'captain', f'(PXP) w/ Diamond {jolt.name.split()[-1]}', 500, 15000,
        'Missions', 'pxp', description=f'Tally 500 Parallel XP with Jolt {jolt.name}.',
        selector=('exact', (jolt,)), provenance=INFERRED if toronto else source))
    subtitle = f'Earn {name} rewards!' if toronto or atlanta else f'Earn {name} rewards! (Local template)'
    return programs.Program(
        TRACK_BASE + index, f'affinity-{index}', label, tuple(zip(TRACK_THRESHOLDS, rewards)),
        (*track_moments(index, source), *missions), CLUB_GROUP + index, subtitle, source, club=index,
        group_descriptions=(('Start Here!', f'Play two Moments featuring the {name} Jolt Bosses '
                                             'to start earning program progress!'),
                            ('Missions', 'Complete a series of Missions to complete this Program!')),
        local_levels=(5, 7, 16, 18, 19) if toronto else (7, 12, 16) if atlanta else (),
    )


def show_bundle(count):
    texture = 'BOX_MINISEASONS_BUNDLE' if count == 20 else f'BOX_MINISEASONS_BUNDLE_{count}'
    product = programs.product(f'{count} The Show Packs', f'Contains {count} The Show Packs (local bundle).',
                               texture, contents=(SELLABLE_SHOW,) * count)
    return replace(programs.pack(product), no_sell=False)


SHOW_BUNDLES = tuple(show_bundle(count) for count in (5, 10, 20))


def fan(index):
    club = CLUBS[index]
    name = club.name
    recorded = index == BRAVES
    provenance = 'recorded' if recorded else FAN_TEMPLATE
    abbreviation = ART_CLUB.get(club.abbreviation, club.abbreviation)
    title = club_label(index)
    icon_reward = icon(f'{title} #1 Fan Icon', f'ICON_FANCHOICE_{abbreviation}_LG',
                       legacy_name=f'{name} #1 Fan Icon')
    show, ballin = SELLABLE_SHOW, SELLABLE_BALLIN
    box5, box10, box20 = SHOW_BUNDLES
    levels = programs.evenly(10000, ((show,), (show,) * 3, (ballin,), (box5,), (ballin,), (box10,),
                                    (ballin,) * 2, (show,) * 15, (ballin,) * 3, (box20,), (icon_reward,)))
    hitter = programs.card(club.hitter, 'Jolt', 99, club.abbreviation).value
    if recorded:
        second = programs.card('Andruw Jones', 'Postseason', 88, 'ATL').value
    elif club.abbreviation == 'CWS':
        second = programs.card('Chris Sale', 'All-Star', 83, 'CWS').value
    else:
        second = programs.card(club.pitcher, 'Jolt', 99, club.abbreviation).value
    player_missions = tuple(
        programs.mission(
            f'player-{role}', f'(PXP) w/ Diamond {player.name.split()[-1]}', 500, 10000, 'Missions', 'pxp',
            description=f'Tally 500 Parallel XP with {player.series} {player.name}.' + (
                ' Complete the Braves Live Series Collection to unlock Andruw Jones!' if recorded and role == 2 else ''),
            selector=('exact', (player,)), provenance=provenance,
        ) for role, player in enumerate((hitter, second), 1)
    )
    club_missions = tuple(
        programs.mission(
            f'club-pxp-{part}', f'w/ {name}: Part {part}', target, 10000, 'Missions', 'pxp',
            description=f'Tally {target:,} Parallel XP with {name} players.', selector=('club', index),
            provenance=provenance,
        ) for part, target in zip(programs.NUMERALS, (7500, 25000, 50000, 75000, 100000))
    )
    stat_missions = tuple(
        programs.mission(
            f'record-{key}', f'{label} w/ {name}', target, 10000, 'Stat Missions', stat,
            description=f'Tally {target:,} {noun} with {name} players' + (
                detail if recorded else '. Local target.'),
            selector=('club', index), provenance=provenance,
        ) for key, label, target, stat, noun, detail in (
            ('season-hits', 'Season Standouts Hits', 237, 'hits', 'hits', '.'),
            ('season-hr', 'Season Standouts HR', 54, 'home_runs', 'home runs', " to match Matt Olson's 2023 season."),
            ('season-ks', 'Season Standouts Ks', 417, 'strikeouts', 'strikeouts', '.'),
            ('club-hr', 'Clubhouse Leaders HR', 733, 'home_runs', 'home runs',
             " to match Hank Aaron's all-time Braves record."),
        )
    )
    return programs.Program(
        FAN_BASE + index, f'fan-{index}', f'{title} #1 Fan', levels,
        (*player_missions, *club_missions, *stat_missions), CLUB_GROUP + index,
        'Earn #1 Fan Icon!' if recorded else 'Earn #1 Fan Icon! (Local template)', provenance, club=index,
        group_descriptions=(('Missions', f'Reach Parallel XP milestones with {name} players to earn program '
                                          f"progress and prove you're the {name} #1 Fan!"),
                            ('Stat Missions', f'Match {name} records to earn program progress and prove '
                                              f"you're the {name} #1 Fan!" if recorded else
                                              f'Complete local stat targets with {name} players.')),
        local_levels=(4, 6, 10) if recorded else (),
    )


def upgrade_progress(program, saved):
    units = dict(saved.get('units', {}))
    if program.id >= FAN_BASE:
        # A previously earned icon remains owned and the first tier now pays a pack.
        if units.get('team-build'):
            return {**saved, 'points': 0, 'tiers': [110000] if 10000 in saved.get('tiers', ()) else [], 'units': {}}
        return saved
    for task in program.tasks:
        if task.key not in LEGACY_TARGETS or task.key not in units:
            continue
        old_target = LEGACY_TARGETS[task.key] * task.scale
        target = task.target * task.scale
        paid, remaining = divmod(units[task.key], old_target)
        units[task.key] = paid * target + min(remaining, target - 1)
    return {**saved, 'units': units}


TRACKS = tuple(track(index) for index in range(len(CLUBS)))
FANS = tuple(fan(index) for index in range(len(CLUBS)))
PROGRAMS = tuple(program for pair in zip(TRACKS, FANS) for program in pair)
INDEX = {program.id: program for program in PROGRAMS}
MOMENTS = tuple(
    programs.Moment(TRACKS[club], TRACKS[club].tasks[role], 28200 + club * 2 + role,
                    26800 + (club // 5) * 2 + role, 31200 + club * 2 + role,
                    f'Team Affinity: Jolt {"Hitters" if role == 0 else "Pitchers"} - {DIVISION_KEYS[club // 5]}',
                    actor, club)
    for club, metadata in enumerate(CLUBS)
    for role, actor in enumerate((metadata.hitter, metadata.pitcher))
)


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
        background = f'ANN_WIDEHALF_{CLUB_TILE_COLORS[club.abbreviation]}'
        for program in (TRACKS[index], FANS[index]):
            programs.emit_program(dd, node, rows, program, background=background)
            programs.emit_program(dd, node, children, program, background=background)
    node(response, 'active_program', id=TRACKS[selected[0]].id, name_short=TRACKS[selected[0]].name)
    return True
