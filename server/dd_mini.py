"""A saved local Mini Seasons league backed by the LE90 clubs."""

import uuid
from copy import deepcopy

import dd_progression


RUN_ID = 1
GOAL_ID = 26401
SUB_MODES = (6, 7)
GAME_LENGTH = 3
REWARD = 100
CPU_CLUBS = (1, 2, 3, 4, 5, 6, 0)
CPU_OWNERS = tuple(range(21001, 21008))
SQUAD_TYPES = frozenset(map(str, range(6, 14)))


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


def require_run(dd, params):
    run = dd.state.get('mini_season')
    if run is None or any(int(params[field]) not in (0, RUN_ID)
                          for field in ('run_id', 'mini_run_id') if field in params):
        raise ValueError('Start the local Mini Season first.')
    return run


def table_team(dd, slot, team_id, account_id):
    if slot == 0:
        return dict(dd.state['team'], id=team_id, owner_id=account_id, stadium_index=0)
    club = CPU_CLUBS[slot - 1]
    return dict(dd.clubs[club][0], owner_id=CPU_OWNERS[slot - 1], stadium_index=club)


def rankings(run):
    records = [[0, 0] for _ in range(8)]
    for result in run.get('results', ()):
        records[result['winner']][0] += 1
        records[result['loser']][1] += 1
    order = sorted(range(8), key=lambda slot: (-records[slot][0], records[slot][1], slot))
    return records, order


def mission(parent, node, complete):
    missions = node(parent, 'missions', num_complete=int(complete), total_xp=0, total_items=0,
                    earned_xp=0, ms__aadabexac__p=1)
    row = node(missions, 'mission', id=GOAL_ID, name='First Game',
               description='Finish one Mini Seasons game.', is_complete=int(complete),
               current_progress=int(complete), max_progress=1, ms__aaaaasafi_78=1,
               stubs_amount=REWARD, xp_amount=0, item_id=0, is_repeatable=0)
    node(row, 'item', id=0, type_id=0, name='', texture_name='')


def roster(dd, run, slot):
    if slot == 0:
        return dd.cards, run['squad']
    _, cards, squad = dd.clubs[CPU_CLUBS[slot - 1]]
    return cards, squad


def preview(dd, run, slot, name, node, parent):
    cards, squad = roster(dd, run, slot)
    batters = [cards[row[0]] for row in squad['lineup']]
    pitchers = [cards[item] for item in squad['starters']]
    average = lambda players, index: sum(card.attributes[index] for card in players) // len(players)
    row = node(parent, 'squad', name=name, overall=average(batters + pitchers, 3),
               pitching=average(pitchers, 3), contact=average(batters, 5), power=average(batters, 7),
               speed=average(batters, 15), defense=average(batters, 20))
    for title, players in (('lineup', batters), ('rotation', pitchers)):
        group = node(row, title)
        for card in players:
            node(group, 'item', **card.fields())
    return row.get('overall')


def show_run(dd, run, new, response, node, team_id, account_id):
    day = len(run['results'])
    complete = day == len(DAYS)
    standings, order = rankings(run)
    teams = [table_team(dd, slot, team_id, account_id) for slot in range(8)]
    mini = node(response, 'mini_season', run_id=RUN_ID, guid=RUN_ID, state=5 if complete else 0,
                is_new=int(new), name='Local Classic', cur_game=day, time_played=0, cpu_sim_day=-1,
                cpu_sim_game=-1, pitcher_energy='', theme_id=0, game_length=run.get('game_length', GAME_LENGTH),
                season_length=len(DAYS),
                results=','.join(str(int(row['winner'] == 0)) for row in run['results']))
    previews = node(response, 'squads')
    overall = [preview(dd, run, slot, team['name'], node, previews) for slot, team in enumerate(teams)]
    next_slots = {side: other for home, away in ([] if complete else DAYS[day])
                  for side, other in ((home, away), (away, home))}
    leader_wins, leader_losses = standings[order[0]]
    for slot in order:
        team = teams[slot]
        wins, losses = standings[slot]
        row = node(mini, 'team', index=slot, name=team['name'], abbrev=team['abbreviation'],
                   overall=overall[slot], wins=wins, losses=losses, win_percent=f'{wins / max(1, wins + losses):.3f}',
                   games_back=f'{((leader_wins - wins) + (losses - leader_losses)) / 2:g}',
                   streak='-', next_opp='-' if complete else teams[next_slots[slot]]['abbreviation'], known=1,
                   eliminated=0, ms_rxm8cf=team['owner_id'], ms_aerqklm=team['stadium_index'])
        for other in range(8):
            head_wins = sum(row['winner'] == slot and row['loser'] == other for row in run['results'])
            head_losses = sum(row['loser'] == slot and row['winner'] == other for row in run['results'])
            row.set(f'team{other + 1}Record', f'{head_wins}-{head_losses}')
    schedule = node(mini, 'schedule')
    for fixtures in DAYS:
        schedule_day = node(schedule, 'day')
        for home, away in fixtures:
            node(schedule_day, 'game', home_team=home, away_team=away)
    node(mini, 'stats', avg_show=0, era_show=0, ops_show=0, hr_show=0, k_show=0, sv_show=0, mvp_show=0)
    mission(response, node, bool(day))


def show_team(dd, run, response, params):
    if 'mini_cpu_idx' in params:
        slot = int(params['mini_cpu_idx'])
    elif int(params.get('player_id', 0)) in CPU_OWNERS:
        slot = CPU_OWNERS.index(int(params['player_id'])) + 1
    else:
        slot = int(params.get('squad_type', 6)) - 6
    if not 0 <= slot <= 7:
        raise ValueError('Unknown Mini Seasons team.')
    wins, losses = rankings(run)[0][slot]
    club = None if slot == 0 else CPU_CLUBS[slot - 1]
    dd.view_team(response, club, squad_override=run['squad'] if slot == 0 else None,
                 team_overrides=dict(mini_cpu=int(slot > 0), wins=wins, losses=losses))


def record_result(dd, report, digest, account_id, account_name, created_at, team_id):
    run = deepcopy(require_run(dd, {}))
    game_uuid = report['game_uuid']
    if str(uuid.UUID(game_uuid)) != game_uuid:
        raise ValueError('Invalid Mini Seasons UUID.')
    if game_uuid in run['receipts']:
        if run['receipts'][game_uuid]['digest'] != digest:
            raise ValueError('Conflicting Mini Seasons report.')
        return 'duplicate'
    day = len(run['results'])
    if run['pending'] != day or day >= len(DAYS):
        raise ValueError('No matching Mini Seasons fixture.')
    slots = dict(zip(('home', 'away'), DAYS[day][0], strict=True))
    teams = {side: table_team(dd, slot, team_id, account_id) for side, slot in slots.items()}
    player_ids_match = all(report['players'][side] in ((account_id,) if slot == 0 else (0, teams[side]['owner_id']))
                           for side, slot in slots.items())
    if (report['teams'] != {side: team['id'] for side, team in teams.items()}
            or not player_ids_match
            or report['scheduled'] not in (1, run.get('game_length', GAME_LENGTH))
            or report['outcome'] not in ('FINISHED', 'QUIT', 'QUIT_ON')):
        raise ValueError('The report does not match the scheduled Mini Seasons game.')
    totals = report['totals']
    finished = report['outcome'] == 'FINISHED'
    if finished and totals['home']['runs'] == totals['away']['runs']:
        raise ValueError('A finished Mini Seasons game needs a winner.')
    won = 'home' if totals['home']['runs'] > totals['away']['runs'] else 'away'
    if finished:
        run['results'].append(dict(winner=slots[won], loser=slots['away' if won == 'home' else 'home']))
    for side, team in teams.items():
        team['owner_name'] = account_name if slots[side] == 0 else 'CPU'
    award = finished and day == 0
    run['receipts'][game_uuid] = dict(digest=digest, teams=teams, created_at=created_at, mode='Mini Seasons',
                                    awarded=award, **{key: report[key] for key in
                                                      ('sub_mode', 'outcome', 'totals', 'line_score', 'scheduled')})
    run['pending'] = None
    state = dict(dd.state, mini_season=run, solo_stubs=dd.state.get('solo_stubs', 0) + (REWARD if award else 0))
    from dd import ids
    dd_progression.record_game(state, report, 'home' if slots['home'] == 0 else 'away',
                               mode='Mini Seasons', dd=dd, card_ids=ids(run['squad']))
    dd.save(state)
    return 'accepted'


def reply(dd, response, route, params, node, team_id, account_id):
    method = route.rsplit('.', 1)[-1]
    if method == 'view_challenges':
        run = dd.state.get('mini_season', {})
        records, order = rankings(run)
        wins, losses = records[0]
        row = node(response, 'challenge', mission_id=GOAL_ID, run_id=RUN_ID if run else 0,
                   start=int(bool(run)), classic=1, cur_game=wins + losses, wins=wins, losses=losses,
                   rank=order.index(0) + 1, seconds_played=0, name='Local Classic',
                   description='Play a local season with your Diamond Dynasty squad.',
                   texture='MINISEASONS_CLASSIC', time_left='', time_colour=0, theme_id=0,
                   game_length=run.get('game_length', GAME_LENGTH), season_length=len(DAYS))
        mission(row, node, bool(wins + losses))
        return True
    if method == 'enter':
        new = 'mini_season' not in dd.state
        requested_length = int(params.get('game_length', 0))
        if requested_length not in (0, 1, 3, 9):
            raise ValueError('Unsupported Mini Seasons game length.')
        if new:
            if int(params.get('run_id', 0)) != 0 or int(params.get('goal_id', 0)) not in (0, GOAL_ID):
                raise ValueError('Unknown local Mini Seasons challenge.')
            run = dict(squad=deepcopy(dd.state['squad']), results=[], pending=None, receipts={},
                       game_length=requested_length if requested_length in (3, 9) else GAME_LENGTH)
            dd.save(dict(dd.state, mini_season=run))
        else:
            run = require_run(dd, params)
            if (int(params.get('start_new', 0)) == 1 and requested_length in (3, 9)
                    and not run['results'] and run['pending'] is None
                    and run.get('game_length', GAME_LENGTH) != requested_length):
                run = dict(run, game_length=requested_length)
                dd.save(dict(dd.state, mini_season=run))
        show_run(dd, run, new, response, node, team_id, account_id)
        return True
    run = require_run(dd, params)
    if route == 'arena_team.view':
        show_team(dd, run, response, params)
    elif method == 'start_game':
        day = len(run['results'])
        if day >= len(DAYS):
            raise ValueError('The local regular season is complete.')
        if run['pending'] != day:
            run = dict(run, pending=day)
            dd.save(dict(dd.state, mini_season=run))
        node(response, 'mini_season', run_id=RUN_ID, cur_game=day)
    elif method == 'score_cpu_game':
        node(response, 'cpu_stat', cpu_sim_day=-1, cpu_sim_game=-1)
    elif method == 'view_stats':
        for side in ('home', 'away'):
            node(response, f'{side}_stats')
    elif method not in ('load', 'generate_lineup', 'view_inventory', 'get_loading_screen'):
        return False
    return True
