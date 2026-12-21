"""Saved local Mini Seasons leagues backed by the LE90 clubs."""

import uuid
from copy import deepcopy

import dd_progression
from dd_economy import DDRequestError
from dd_mini_catalog import CHALLENGES, CLASSIC, CLASSIC_GOAL, SEASONS
from dd_mini_progress import emit_missions, grant_goals, match_skill, record_goals, reward_totals, skill_label


SUB_MODES = (6, 7)
RUN_ID = CLASSIC.id
GOAL_ID = CLASSIC_GOAL
GAME_LENGTH = 3
SEASON_COVERS = {
    34200: 'MINISEASONS_MOONSHOT',
    34250: 'MINISEASONS_PIPELINE',
    34300: 'MINISEASONS_TRADEDEADLINE',
    34350: 'MINISEASONS_HOF',
    34400: 'MINISEASONS_ASG',
    34450: 'MINISEASONS_GAUNTLET',
    34500: 'MINISEASONS_SUMMER',
    34550: 'MINISEASONS_VINTAGE',
    34600: 'MINISEASONS_MURAL',
    34650: 'MINISEASONS_CITYSCAPES',
    34700: 'MINISEASONS_NEWTHREADS',
    34800: 'ICON_WBC26_LG',
}
CPU_OWNERS = tuple(range(21001, 21008))
# The title assigns these club names and logos by fixture slot.
CPU_CLUB_NAMES = (
    ('Cairo', 'Cats', 'CAI'),
    ('Liechtenstein', 'Whales', 'LIW'),
    ('Lima', 'Lemurs', 'LIM'),
    ('London', 'Lords', 'LON'),
    ('New Orleans', 'Pinheads', 'NOP'),
    ('Seoul', 'Singers', 'SS'),
    ('Tokyo', 'Kaiju', 'TOK'),
)
SQUAD_TYPES = frozenset(map(str, range(6, 14)))
PROVENANCE = 'Original local season, goals and rewards'


def season_days():
    ring = list(range(8))
    rounds = []
    for _ in range(7):
        rounds.append([(ring[i], ring[7 - i]) for i in range(4)])
        ring[1:] = ring[-1:] + ring[1:-1]
    return [[pair if (cycle + day) % 2 == 0 else pair[::-1] for pair in fixtures]
            for cycle in range(4) for day, fixtures in enumerate(rounds)]


DAYS = season_days()


def scoped(params):
    return ('mini_run_id' in params or 'mini_cpu_idx' in params
            or str(params.get('squad_type', '')) in SQUAD_TYPES)


def active_id(state):
    return state.get('mini_active', CLASSIC.id)


def get_run(state, identifier):
    if identifier == CLASSIC.id:
        return state.get('mini_season')
    return state.get('mini_seasons', {}).get(str(identifier))


def selected_season(state, params):
    identifiers = set()
    for field in ('run_id', 'mini_run_id', 'goal_id', 'theme_id'):
        if not (identifier := int(params.get(field, 0) or 0)):
            continue
        catalogue = CHALLENGES if field == 'goal_id' else SEASONS
        if identifier not in catalogue:
            raise DDRequestError('Unknown local Mini Seasons challenge.')
        identifiers.add(catalogue[identifier].id)
    if len(identifiers) > 1:
        raise DDRequestError('The requested Mini Seasons IDs differ.')
    return SEASONS[next(iter(identifiers), active_id(state))]


def require_run(state, season):
    run = get_run(state, season.id)
    if run is None:
        raise DDRequestError('Start the local Mini Season first.')
    return run


def with_run(state, season, run):
    if season.id == CLASSIC.id:
        return dict(state, mini_season=run)
    return dict(state, mini_seasons={**state.get('mini_seasons', {}), str(season.id): run})


def report_receipt(state, game_uuid):
    classic = state.get('mini_season', {})
    for run in (classic, *state.get('mini_seasons', {}).values()):
        if game_uuid in run.get('receipts', {}):
            return run['receipts'][game_uuid]
    return None


def game_options(dd, params):
    season = selected_season(dd.state, params)
    run = get_run(dd.state, season.id) or {}
    default_length = 9 if params.get('game_type') == 'ARENAMINIS9' else GAME_LENGTH
    requested = params.get('difficulty')
    skill = skill_label(requested) if requested is not None else run.get('skill', season.default_skill)
    if skill is None:
        raise DDRequestError('Unsupported Mini Seasons difficulty.')
    return skill, run.get('game_length', default_length)


def club_identity(slot):
    location, name, abbreviation = CPU_CLUB_NAMES[slot - 1]
    return dict(location=location, name=name, abbreviation=abbreviation)


def table_team(dd, season, slot, team_id, account_id):
    if slot == 0:
        return dict(dd.state['team'], id=team_id, owner_id=account_id, stadium_index=0)
    club = season.clubs[slot - 1]
    return dict(dd.clubs[club][0], owner_id=CPU_OWNERS[slot - 1], stadium_index=club, **club_identity(slot))


def summary_team(team):
    owner = team.get('owner_id')
    if owner not in CPU_OWNERS:
        return team
    return dict(team, **club_identity(CPU_OWNERS.index(owner) + 1))


def regular_results(run, season):
    for day, result in enumerate(run.get('results', ())[:len(DAYS)]):
        yield result
        for home, away in DAYS[day][1:]:
            # Deterministic results give CPU clubs records without changing any played fixture.
            winner, loser = ((home, away) if (day * 7 + home * 3 + away + season.id) % 5 < 3 else (away, home))
            yield dict(winner=winner, loser=loser)


def rankings(run, season):
    records = [[0, 0] for _ in range(8)]
    for result in regular_results(run, season):
        records[result['winner']][0] += 1
        records[result['loser']][1] += 1
    order = sorted(range(8), key=lambda slot: (-records[slot][0], records[slot][1], slot))
    return records, order


def postseason(run, order, season=CLASSIC):
    """Return the displayed phase, next matchup and postseason milestones."""
    results = run.get('results', ())
    if len(results) < len(DAYS):
        return 'regular', DAYS[len(results)][0], frozenset()
    seeds = order[:season.qualifiers]
    if 0 not in seeds:
        return 'eliminated', None, frozenset()
    remaining = results[len(DAYS):]
    reached = {'qualify'}
    while len(seeds) > 1:
        phase = {8: 'quarterfinal', 4: 'semifinal', 2: 'final'}[len(seeds)]
        reached.add(phase)
        slot = seeds.index(0)
        opposite = len(seeds) - 1 - slot
        rival = seeds[opposite]
        wins = losses = 0
        while remaining:
            result, *remaining = remaining
            wins += result['winner'] == 0
            losses += result['loser'] == 0
            if losses == 2:
                return 'eliminated', None, reached
            if wins == 2:
                break
        if wins < 2:
            return phase, (0, rival) if (wins + losses) % 2 == 0 else (rival, 0), reached
        # The higher seed wins each CPU series. An upset inherits the bracket slot.
        seeds = seeds[:len(seeds) // 2]
        seeds[min(slot, opposite)] = 0
    reached.add('champion')
    return 'champion', None, reached


def roster(dd, season, run, slot):
    if slot == 0:
        return dd.cards, run['squad']
    _, cards, squad = dd.clubs[season.clubs[slot - 1]]
    return cards, squad


def preview(dd, season, run, slot, name, node, parent):
    cards, squad = roster(dd, season, run, slot)
    batters = [cards[row[0]] for row in squad['lineup']]
    pitchers = [cards[item] for item in squad['starters']]

    def average(players, index):
        return sum(card.attributes[index] for card in players) // len(players)

    row = node(parent, 'squad', name=name, overall=average(batters + pitchers, 3),
               pitching=average(pitchers, 3), contact=average(batters, 5), power=average(batters, 7),
               speed=average(batters, 15), defense=average(batters, 20))
    for title, players in (('lineup', batters), ('rotation', pitchers)):
        group = node(row, title)
        for card in players:
            node(group, 'item', **card.fields())
    return row.get('overall')


def show_run(dd, season, run, new, response, node, team_id, account_id):
    day = len(run['results'])
    standings, order = rankings(run, season)
    phase, matchup, _ = postseason(run, order, season)
    teams = [table_team(dd, season, slot, team_id, account_id) for slot in range(8)]
    mini = node(response, 'mini_season', run_id=season.id, guid=season.id, state=5 if matchup is None else 0,
                is_new=int(new), name=season.name, cur_game=day, time_played=0, cpu_sim_day=-1,
                cpu_sim_game=-1, pitcher_energy='', theme_id=season.theme_id, round=phase,
                game_length=run.get('game_length', GAME_LENGTH), season_length=len(DAYS),
                roster_rules=season.rules, postseason_games=season.qualifiers.bit_length() - 1,
                results=','.join(str(int(row['winner'] == 0)) for row in run['results']))
    previews = node(response, 'squads')
    overall = [preview(dd, season, run, slot, team['name'], node, previews) for slot, team in enumerate(teams)]
    upcoming = DAYS[day] if day < len(DAYS) else [] if matchup is None else [matchup]
    next_slots = {side: other for home, away in upcoming for side, other in ((home, away), (away, home))}
    results = tuple(regular_results(run, season))
    leader_wins, leader_losses = standings[order[0]]
    for slot in order:
        team = teams[slot]
        wins, losses = standings[slot]
        streak = recent_streak(results, slot)
        row = node(mini, 'team', index=slot, name=team['name'], abbrev=team['abbreviation'],
                   overall=overall[slot], wins=wins, losses=losses, win_percent=f'{wins / max(1, wins + losses):.3f}',
                   games_back=f'{((leader_wins - wins) + (losses - leader_losses)) / 2:g}',
                   streak=streak, next_opp=teams[next_slots[slot]]['abbreviation'] if slot in next_slots else '-',
                   playoff_position=int(slot in order[:season.qualifiers]), known=1,
                   eliminated=int(day >= len(DAYS) and (slot not in order[:season.qualifiers] or slot == 0 and phase == 'eliminated')),
                   ms_rxm8cf=team['owner_id'], ms_aerqklm=team['stadium_index'])
        for other in range(8):
            head_wins = sum(result['winner'] == slot and result['loser'] == other for result in results)
            head_losses = sum(result['loser'] == slot and result['winner'] == other for result in results)
            row.set(f'team{other + 1}Record', f'{head_wins}-{head_losses}')
    schedule = node(mini, 'schedule')
    played_playoffs = [[(row['home'], row['away'])] for row in run['results'][len(DAYS):]]
    next_playoff = [[matchup]] if day >= len(DAYS) and matchup else []
    for fixtures in (*DAYS, *played_playoffs, *next_playoff):
        schedule_day = node(schedule, 'day')
        for home, away in fixtures:
            node(schedule_day, 'game', home_team=home, away_team=away)
    stats = run.get('stats', {})
    node(mini, 'stats', avg_show=0, era_show=0, ops_show=0, hr_show=int(bool(stats)),
         k_show=int(bool(stats)), sv_show=0, mvp_show=0)
    node(mini, 'local_stats', **stats)
    emit_missions(dd, response, node, season, run)


def recent_streak(results, slot):
    outcome = ''
    length = 0
    for result in reversed(results):
        current = 'W' if result['winner'] == slot else 'L' if result['loser'] == slot else ''
        if not current:
            continue
        if outcome and current != outcome:
            break
        outcome = current
        length += 1
    return f'{outcome}{length}' if length else '-'


def show_team(dd, season, run, response, params):
    if 'mini_cpu_idx' in params:
        slot = int(params['mini_cpu_idx'])
    elif int(params.get('player_id', 0)) in CPU_OWNERS:
        slot = CPU_OWNERS.index(int(params['player_id'])) + 1
    else:
        slot = int(params.get('squad_type', 6)) - 6
    if not 0 <= slot <= 7:
        raise DDRequestError('Unknown Mini Seasons team.')
    wins, losses = rankings(run, season)[0][slot]
    club = None if slot == 0 else season.clubs[slot - 1]
    identity = club_identity(slot) if slot else {}
    dd.view_team(response, club, squad_override=run['squad'] if slot == 0 else None,
                 team_overrides=dict(mini_cpu=int(slot > 0), wins=wins, losses=losses, **identity))


def keep_legacy_first_game(run, season):
    if season.id == CLASSIC.id and run.get('results') and 'goal_units' not in run:
        run.setdefault('once_goals', {})[str(CLASSIC_GOAL)] = 1


def record_result(dd, report, digest, account_id, account_name, created_at, team_id):
    state = dd.state
    game_uuid = report['game_uuid']
    if str(uuid.UUID(game_uuid)) != game_uuid:
        raise DDRequestError('Invalid Mini Seasons UUID.')
    receipt = report_receipt(state, game_uuid)
    if receipt:
        if receipt['digest'] != digest:
            raise DDRequestError('Conflicting Mini Seasons report.')
        return 'duplicate'
    season = SEASONS[active_id(state)]
    run = deepcopy(require_run(state, season))
    day = len(run['results'])
    _, matchup, _ = postseason(run, rankings(run, season)[1], season)
    if run['pending'] != day or matchup is None:
        raise DDRequestError('No matching Mini Seasons fixture.')
    slots = dict(zip(('home', 'away'), matchup, strict=True))
    teams = {side: table_team(dd, season, slot, team_id, account_id) for side, slot in slots.items()}
    player_ids_match = all(report['players'][side] in ((account_id,) if slot == 0 else (0, teams[side]['owner_id']))
                           for side, slot in slots.items())
    lengths = {run.get('game_length', GAME_LENGTH)}
    if season.id == CLASSIC.id:
        # Preview reports used one live inning regardless of the saved setting.
        lengths.add(1)
    if (report['teams'] != {side: team['id'] for side, team in teams.items()}
            or not player_ids_match or report['scheduled'] not in lengths
            or report['outcome'] not in ('FINISHED', 'QUIT', 'QUIT_ON')):
        raise DDRequestError('The report does not match the scheduled Mini Seasons game.')
    totals = report['totals']
    finished = report['outcome'] == 'FINISHED'
    if finished and totals['home']['runs'] == totals['away']['runs']:
        raise DDRequestError('A finished Mini Seasons game needs a winner.')
    state = with_run(state, season, run)
    before = dd_progression.current(state)['xp']
    awards = []
    if finished:
        keep_legacy_first_game(run, season)
        won = 'home' if totals['home']['runs'] > totals['away']['runs'] else 'away'
        lost = 'away' if won == 'home' else 'home'
        run['results'].append(dict(winner=slots[won], loser=slots[lost], home=slots['home'], away=slots['away']))
        _, _, reached = postseason(run, rankings(run, season)[1], season)
        side = 'home' if slots['home'] == 0 else 'away'
        aggregate = record_goals(dd, run, season, report, side, reached, match_skill(report))
        stats = run.setdefault('stats', {})
        for key in ('hits', 'runs', 'home_runs', 'strikeouts', 'total_bases', 'stolen_bases', 'pitching_outs'):
            stats[key] = stats.get(key, 0) + aggregate.get(key, 0)
        from dd import ids
        dd_progression.record_game(state, report, side, mode='Mini Seasons', dd=dd, card_ids=ids(run['squad']))
        awards = grant_goals(dd, state, run, season)
    for side, team in teams.items():
        team['owner_name'] = account_name if slots[side] == 0 else 'CPU'
    progress = dd_progression.current(state)
    run['receipts'][game_uuid] = dict(digest=digest, teams=teams, created_at=created_at, mode='Mini Seasons',
                                    awarded=CLASSIC_GOAL in awards, goal_awards=awards, run_id=season.id,
                                    xp=progress['xp'] - before, aligned_progress=progress,
                                    postgame_grants=dd_progression.game_grants(dd.state, state),
                                    **{key: report[key] for key in
                                       ('sub_mode', 'outcome', 'totals', 'line_score', 'scheduled')})
    run['pending'] = None
    dd.save(state)
    return 'accepted'


def cap_allows(season, card):
    return season.max_rank is None or card.rank <= season.max_rank


def build_squad(dd, season):
    from dd import ids

    squad = dd.state['squad']
    if all(cap_allows(season, dd.cards[item]) for item in ids(squad)):
        return deepcopy(squad)
    candidates = sorted((dd.cards[item] for item in dd.owned(dd.state) if cap_allows(season, dd.cards[item])),
                        key=lambda card: (-card.rank, card.item))
    selected = set()

    def choose(predicate):
        card = next((card for card in candidates if card.player_id not in selected and predicate(card)), None)
        if card is None:
            raise DDRequestError('Collect enough eligible players to fill this Mini Seasons squad.')
        selected.add(card.player_id)
        return card.item

    lineup = [[choose(lambda card: card.position == pos), pos] for pos in range(1, 9)]
    batter = lambda card: card.position > 0
    lineup.append([choose(batter), 9])
    return dict(lineup=lineup, bench=[choose(batter) for _ in range(4)],
                starters=[choose(lambda card: card.starter) for _ in range(5)],
                relief=[choose(lambda card: card.position == 0 and not card.starter) for _ in range(8)])


def view_challenges(dd, response, node):
    from dd import ids

    for season in SEASONS.values():
        run = get_run(dd.state, season.id) or {}
        records, order = rankings(run, season)
        wins, losses = records[0]
        totals = reward_totals(dd, season.goals)
        squad = ids(run['squad']) if run else ()
        overall = sum(dd.cards[item].rank for item in squad) // max(1, len(squad))
        row = node(response, 'challenge', mission_id=season.challenge_id, run_id=season.id if run else 0,
                   start=int(bool(run)), classic=int(season.id == CLASSIC.id), cur_game=wins + losses, max_games=len(DAYS),
                   wins=wins, losses=losses, rank=order.index(0) + 1, seconds_played=0,
                   name=season.name, description=f'{season.description} {season.rules}',
                   texture=SEASON_COVERS.get(season.id, 'MINISEASONS_CLASSIC'),
                   time_left='', time_colour=0, theme_id=season.theme_id,
                   game_length=run.get('game_length', GAME_LENGTH), season_length=len(DAYS),
                   overall=overall, roster_rules=season.rules, provenance=PROVENANCE,
                   **{f'reward_{kind}': value for kind, value in totals.items()})
        emit_missions(dd, row, node, season, run)


def enter(dd, season, response, params, node, team_id, account_id):
    state = dd.state
    prior = active_id(state)
    if prior != season.id and (get_run(state, prior) or {}).get('pending') is not None:
        raise DDRequestError('Finish the pending Mini Seasons fixture before switching seasons.')
    run = get_run(state, season.id)
    requested = int(params.get('game_length', 0) or 0)
    if requested not in (0, 1, 3, 9):
        raise DDRequestError('Unsupported Mini Seasons game length.')
    length = requested if requested in (3, 9) else (run or {}).get('game_length', GAME_LENGTH)
    restart = bool(run and int(params.get('start_new', 0)) == 1
                   and postseason(run, rankings(run, season)[1], season)[1] is None)
    new = run is None or restart
    if new:
        previous = deepcopy(run or {})
        keep_legacy_first_game(previous, season)
        run = dict(squad=build_squad(dd, season), results=[], pending=None, receipts=previous.get('receipts', {}),
                   once_goals=previous.get('once_goals', {}), game_length=length)
    elif not run['results'] and run['pending'] is None and run.get('game_length', GAME_LENGTH) != length:
        run = dict(run, game_length=length)
    if prior != season.id or run != get_run(state, season.id):
        dd.save(with_run(dict(state, mini_active=season.id), season, run))
    show_run(dd, season, run, new, response, node, team_id, account_id)


def squad_route(dd, season, run, response, route, params, node):
    method = route.rsplit('.', 1)[-1]
    if method in ('view_lineup', 'generate_lineup', 'view_inventory'):
        dd.lineup(response, squad_override=run['squad'])
        response.find('arena_lineups').set('is_season_squad', '1')
    elif method == 'filter_inventory':
        dd.inventory(response, params, squad_override=run['squad'])
        cards = response.find('arena_cards')
        for entry in list(cards):
            if not cap_allows(season, dd.cards[int(entry.get('item_id'))]):
                cards.remove(entry)
        cards.attrib.update(count=str(len(cards)), total=str(len(cards)))
        response.find('page_stats').set('total', str(len(cards)))
    elif method in ('assign_player', 'swap_position', 'swap_player'):
        if run['pending'] is not None:
            raise DDRequestError('Finish the pending Mini Seasons fixture before editing the squad.')
        from dd import ids
        squad = dd.edit(route, params, squad_override=run['squad'])
        if not all(cap_allows(season, dd.cards[item]) for item in ids(squad)):
            raise DDRequestError(season.rules)
        dd.save(with_run(dd.state, season, dict(run, squad=squad)))
        dd.lineup(response, squad_override=squad)
    elif method == 'content_season_check':
        node(response, 'info', current_szn=season.theme_id, is_squad_eligible=1)
    elif method != 'get_loading_screen':
        return False
    return True


def reply(dd, response, route, params, node, team_id, account_id):
    method = route.rsplit('.', 1)[-1]
    if method == 'view_challenges':
        view_challenges(dd, response, node)
        return True
    season = selected_season(dd.state, params)
    if method == 'enter':
        enter(dd, season, response, params, node, team_id, account_id)
        return True
    if method == 'start_game' and season.id != active_id(dd.state):
        raise DDRequestError('Open the selected season before starting its game. A different season may be pending.')
    run = require_run(dd.state, season)
    if route == 'arena_team.view':
        show_team(dd, season, run, response, params)
    elif route.startswith('arena_squad.'):
        return squad_route(dd, season, run, response, route, params, node)
    elif method == 'start_game':
        day = len(run['results'])
        phase, matchup, _ = postseason(run, rankings(run, season)[1], season)
        if matchup is None:
            raise DDRequestError('This local Mini Season is complete.')
        if run['pending'] != day:
            dd.save(with_run(dd.state, season, dict(run, pending=day)))
        node(response, 'mini_season', run_id=season.id, cur_game=day, round=phase)
    elif method == 'score_cpu_game':
        node(response, 'cpu_stat', cpu_sim_day=-1, cpu_sim_game=-1)
    elif method == 'view_stats':
        for side in ('home', 'away'):
            node(response, f'{side}_stats')
    elif method == 'awards':
        emit_missions(dd, response, node, season, run)
    elif method != 'load':
        return False
    return True
