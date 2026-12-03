"""Field of Dreams Conquest with independent board, battle and goal receipts."""

from copy import deepcopy
from uuid import UUID

import dd_economy as economy
import dd_programs as programs
import dd_progression
from dd_programs_015 import FIELD_MAP


NAME = 'Field of Dreams'
DESCRIPTION = 'Conquer the Field of Dreams Map to earn Exclusive Player Item, Packs, Stubs, and more!'
PROVENANCE = 'local layout and turn rules; recorded goals'
MINE, NEUTRAL, GRID_SIZE = 30, 63, 387
START = 194
PHASES = {0: 3, 3: 4, 4: 5, 5: 0}
BASE = 26311
CLUBS = (9, 5, 6, 22, 20, 7, 24, 21, 2, 23, 18, 8)
# Consecutive native hex IDs on each usable staggered row. The local outline
# uses 186 connected cells within the stock 387-slot canvas.
ROW_BASES = (36, 65, 94, 125, 153, 181, 207, 235, 261, 286, 308)
SHAPE = ((10, 11), (5, 20), (3, 23), (4, 21), (5, 18), (5, 18),
         (3, 22), (2, 23), (4, 18), (8, 8), (11, 4))
COORDS = {base + column: (row, column)
          for row, (base, (left, count)) in enumerate(zip(ROW_BASES, SHAPE, strict=True))
          for column in range(left, left + count)}
TILES = tuple(COORDS)
STRONGHOLDS = {START: MINE, **dict(zip(
    (49, 73, 85, 99, 117, 143, 161, 174, 214, 228, 251, 320), CLUBS, strict=True))}
GOALS = (
    ('Capture 75 territories.', 'territories', 75, (programs.pack(economy.HEADLINERS),)),
    ('Own 70m fans.', 'fans', 70, (programs.BALLIN,)),
    ('Capture two enemy Strongholds.', 'enemy', 2, (programs.SHOW,) * 5),
    ('Capture four enemy Strongholds.', 'enemy', 4, (programs.pack(programs.RANDOM_DELUXE),)),
    ('Capture six enemy Strongholds.', 'enemy', 6, (programs.pack(programs.RANDOM_DELUXE),)),
    ('Capture eight enemy Strongholds.', 'enemy', 8, (programs.pack(programs.DELUXE),)),
    ('Capture 10 enemy Strongholds.', 'enemy', 10, (programs.pack(programs.PREMIER_RANDOM),)),
    ('Capture all enemy Strongholds on the map to earn five Ballin is a Habit Packs!',
     'strongholds', 13, (programs.BALLIN,) * 5),
    ('Capture all territories and complete the Field of Dreams Map!', 'territories', 186,
     (programs.pack(programs.PREMIER), programs.xp(5000))),
)


def fresh():
    return dict(turn=1, phase=0, revision=0, shown=-1, pool=0,
                cells={str(tile): [STRONGHOLDS.get(tile, NEUTRAL),
                                   20 if tile == START else 2 if tile in STRONGHOLDS else 0] for tile in TILES},
                pending=None, receipts={}, goals=[], notices=[])


def counts(run):
    cells = run['cells']
    owned = [fans for owner, fans in cells.values() if owner == MINE]
    strongholds = sum(cells[str(tile)][0] == MINE for tile in STRONGHOLDS)
    return dict(territories=len(owned), fans=sum(owned), enemy=strongholds - 1, strongholds=strongholds)


def emit_goals(dd, node, parent, run, *, notices=False):
    tally = counts(run)
    for index, (description, key, target, rewards) in enumerate(GOALS):
        if notices and index not in run['notices']:
            continue
        paid = index in run['goals']
        row = node(parent, 'goal', id=BASE + index, number=index + 1, description=description,
                   complete=int(paid), is_repeatable=0, display_index=index, has_progress=1,
                   progress_cur=target if paid else min(tally[key], target), progress_max=target,
                   stubs_amount=0, xp_amount=sum(reward.value for reward in rewards if reward.kind == 'xp'),
                   item_id=rewards[0].value, item_quantity=rewards.count(rewards[0]))
        programs.reward_face(dd, node, row, rewards[0], quantity=rewards.count(rewards[0]), preview=True)


def challenge(dd, node, root, run):
    row = node(root, 'challenge', id=FIELD_MAP, name=NAME, preview_texture='CONQUEST_CORN',
               description=DESCRIPTION, requires_szn=0, timed=0, time_text='', provenance=PROVENANCE)
    emit_goals(dd, node, node(row, 'goals', num_complete=len(run['goals'])), run)


def board(dd, node, response, run, team_id):
    words = [NEUTRAL << 14] * GRID_SIZE
    for key, (owner, fans) in run['cells'].items():
        tile = int(key)
        stronghold = tile in STRONGHOLDS
        words[tile] = (1 << 21) | (stronghold << 20) | (owner << 14) | (fans << 7) | int(stronghold and owner != MINE)
    tally = counts(run)
    outer = node(response, 'quests')
    node(outer, 'quest', chal_id=FIELD_MAP, turn=run['turn'], phase=run['phase'], start_hex=START,
         cap_tally=tally['territories'], fan_tally=tally['fans'], goals_complete=len(run['goals']), num_goals=len(GOALS),
         skip=0, get_story=0, reinforce=run['pool'],
         reinforcements=run['pool'], team_lookup=','.join(map(str, range(31))),
         bits=','.join(map(str, words)), provenance=PROVENANCE)
    pending = run['pending']
    container = node(outer, 'container', empty=int(pending is None))
    if pending:
        node(container, 'hash', terr_id_them=pending['target'], terr_id_me=pending['source'],
             difficulty=0, difficulty_name='Rookie')
    teams = node(outer, 'teams')
    for owner in range(31):
        node(teams, 'team', team_id=team_id if owner == MINE else owner)
    emit_goals(dd, node, node(outer, 'completed_goals'), run, notices=True)


def save(dd, run, result=None):
    state = dict(dd.state, conquest_field=run)
    if result is not None:
        from dd import ids
        dd_progression.record_game(state, result, 'away', mode='Conquest', dd=dd, card_ids=ids(dd.active_squad()))
    tally = counts(run)
    for index, (_, key, target, rewards) in enumerate(GOALS):
        if index in run['goals'] or tally[key] < target:
            continue
        dd_progression.mutable_inventory(state)
        for reward in rewards:
            programs.grant(dd, state, reward)
        run['goals'].append(index)
        run['notices'].append(index)
    if len(run['goals']) == len(GOALS):
        programs.credit(dd, state, programs.PROGRAMS[programs.FIELD_DREAMS],
                        'field-of-dreams-conquest', {'field-goals': 1})
    dd.save(state)


def adjacent(first, second):
    row, col = COORDS[first]
    row2, col2 = COORDS[second]
    return (row == row2 and abs(col - col2) == 1 or
            abs(row - row2) == 1 and col2 - col in (0, 1 if row % 2 else -1))


def source_target(run, source, target):
    cells = run['cells']
    first = cells.get(str(source), (NEUTRAL, 0))
    last = cells.get(str(target))
    if run['phase'] != 0 or first[0] != MINE or first[1] < 2 or not last or last[0] == MINE:
        raise ValueError('Select a reachable territory in Attack.')
    if not adjacent(source, target):
        raise ValueError('Select an adjacent territory in Attack.')
    return last[0]


def capture(run, source, target):
    first = run['cells'][str(source)]
    run['cells'][str(target)] = [MINE, first[1] - 1]
    first[1] = 1
    run['revision'] += 1


def settle(dd, run):
    pending = run['pending']
    result = pending.get('result')
    if result is None or not pending.get('uuid'):
        save(dd, run)
        return 'awaiting fight'
    if result['uuid'] != pending['uuid'] or pending['revision'] != run['revision']:
        raise ValueError('Conquest result does not match the pending fight.')
    source, target = pending['source'], pending['target']
    source_target(run, source, target)
    won = result['outcome'] == 'FINISHED' and result['totals']['away']['runs'] > result['totals']['home']['runs']
    if won:
        capture(run, source, target)
    else:
        run['revision'] += 1
    result.update(turn=run['turn'], won=won)
    run['receipts'][result['uuid']] = result
    run['pending'] = None
    save(dd, run, result)
    return 'accepted'


def record_result(dd, report, digest, account_id, account_name, created_at, team_id):
    run = deepcopy(dd.state['conquest_field'])
    game_uuid = report['game_uuid']
    if str(UUID(game_uuid)) != game_uuid:
        raise ValueError('Invalid Conquest UUID.')
    if game_uuid in run['receipts']:
        if run['receipts'][game_uuid]['digest'] != digest:
            raise ValueError('Conflicting Conquest report.')
        return 'duplicate'
    pending = run['pending']
    club = pending['club'] if pending else None
    if (not pending or not (pending.get('options') or pending.get('uuid'))
            or report['teams'] != {'home': club, 'away': team_id}
            or report['players'] != {'home': 0, 'away': account_id}
            or report['scheduled'] != 3 or report['outcome'] not in ('FINISHED', 'QUIT', 'QUIT_ON')):
        raise ValueError('The report does not match the Field of Dreams matchup.')
    if 'result' in pending:
        if pending['result']['digest'] != digest:
            raise ValueError('Conquest result already submitted.')
        return 'duplicate'
    home = dd.clubs[club][0]
    away = dd.state['team']
    teams = dict(home=dict(id=club, name=home['name'], location=home['location'], owner_id=0, owner_name='CPU'),
                 away=dict(id=team_id, name=away['name'], location=away['location'],
                           owner_id=account_id, owner_name=account_name))
    pending['result'] = dict(uuid=game_uuid, digest=digest, created_at=created_at, teams=teams, mode='Conquest',
                             sub_mode=9, progress_stats=report.get('progress_stats', {}),
                             card_stats=report.get('card_stats', {}),
                             **{key: report[key] for key in ('outcome', 'line_score', 'totals')})
    return settle(dd, run)


def reply(dd, response, route, params, node, team_id):
    run = deepcopy(dd.state.get('conquest_field') or fresh())
    method = route.rsplit('.', 1)[-1]
    pending = run['pending']
    busy = pending and (pending.get('options') or pending.get('uuid'))
    cells = run['cells']
    if method == 'view':
        if run['shown'] != run['revision']:
            run['shown'] = run['revision']
            save(dd, run)
        board(dd, node, response, run, team_id)
    elif method == 'skip_phase':
        if busy:
            raise ValueError('Finish the pending Conquest game first.')
        if run['shown'] == run['revision']:
            phase = run['phase']
            run.update(phase=PHASES[phase], pool=max(3, counts(run)['territories'] // 3) if phase == 3 else 0,
                       pending=None, turn=run['turn'] + int(phase == 5), revision=run['revision'] + 1)
            save(dd, run)
        node(response, 'stories')
    elif method in ('get_connected_capital', 'get_connected_terr', 'move_fans_sources'):
        connected = node(response, 'connected')
        for tile, (owner, fans) in cells.items():
            if owner == MINE and (method != 'move_fans_sources' or fans > 1):
                node(connected, 'owned' if method == 'move_fans_sources' else 'con', id=int(tile))
    elif method == 'steal_fans_view':
        node(node(response, 'steal_fans'), 'teams')
    elif method == 'reinforce':
        tile, amount = str(params.get('terr_id')), int(params.get('amount', 0))
        if (run['phase'] != 4 or cells.get(tile, (NEUTRAL,))[0] != MINE
                or not 1 <= amount <= min(run['pool'], 127 - cells[tile][1])):
            raise ValueError('Select a valid reinforcement.')
        cells[tile][1] += amount
        run.update(pool=run['pool'] - amount, revision=run['revision'] + 1)
        save(dd, run)
    elif method in ('move_fans', 'move'):
        source, target = (str(params.get(key, -1)) for key in ('terr_id_from', 'terr_id_to'))
        amount = int(params.get('amount', 0))
        if (run['phase'] != 5 or source == target or cells.get(source, (NEUTRAL,))[0] != MINE
                or cells.get(target, (NEUTRAL,))[0] != MINE
                or not 1 <= amount <= min(cells[source][1] - 1, 127 - cells[target][1])):
            raise ValueError('Select a valid fan transfer.')
        cells[source][1] -= amount
        cells[target][1] += amount
        run['revision'] += 1
        save(dd, run)
    elif method == 'challenge_team_view':
        source, target = (int(params.get(key, -1)) for key in ('terr_id_from', 'terr_id_to'))
        club = source_target(run, source, target)
        if busy and (source, target) != (pending['source'], pending['target']):
            raise ValueError('Finish the pending Conquest game first.')
        if club != NEUTRAL and not busy:
            run['pending'] = dict(source=source, target=target, club=club, revision=run['revision'])
            save(dd, run)
        row = node(response, 'challenge', bar_pos=4, cq________a_6cvl='Local matchup')
        for skill in ('Rookie', 'Veteran', 'All-Star', 'Hall of Fame', 'Legend'):
            node(row, 'skill_level', name=skill, locked=int(skill != 'Rookie'))
    elif method == 'attack_empty':
        source, target = (int(params.get(key, -1)) for key in ('hex_id_from', 'hex_id_to'))
        if not busy and cells.get(str(target), (NEUTRAL,))[0] == MINE:
            node(response, 'quest_ack', revision=run['revision'])
            return True
        if busy or source_target(run, source, target) != NEUTRAL:
            raise ValueError('Select a neutral territory in Attack.')
        capture(run, source, target)
        run['pending'] = None
        save(dd, run)
    elif method in ('fight', 'capture'):
        identifier = str(params.get('uuid', ''))
        if identifier in run['receipts']:
            node(response, 'quest_ack', revision=run['revision'])
            return True
        source = int(params.get('terr_from', params.get('terr_id_from', -1)))
        target = int(params.get('terr_id', params.get('terr_id_to', -1)))
        if cells.get(str(target), (NEUTRAL,))[0] == MINE and not busy:
            node(response, 'quest_ack', revision=run['revision'])
            return True
        club = source_target(run, source, target)
        if club == NEUTRAL:
            if busy:
                raise ValueError('Finish the pending Conquest game first.')
            capture(run, source, target)
            run['pending'] = None
            save(dd, run)
        else:
            if (str(UUID(identifier)) != identifier or not pending
                    or (source, target) != (pending['source'], pending['target'])
                    or int(params.get('action', -1)) != 1 or int(params.get('skill_level', -1)) != 4
                    or pending.get('uuid', identifier) != identifier):
                raise ValueError('Conquest fight does not match the selected battle.')
            pending['uuid'] = identifier
            settle(dd, run)
    elif route == 'game_option.view':
        if not pending:
            raise ValueError('Select a Conquest battle first.')
        if not pending.get('options'):
            pending['options'] = True
            save(dd, run)
        node(response, 'game_options', innings=3, hitting_difficulty='Rookie', pitching_difficulty='Rookie',
             guess_pitch='Off', quick_counts='Off', strike_zone='On', hot_zones='Off', balks='Off',
             umpire_accuracy='Perfect', umpire_close_plays='Perfect', ejections='Off', injuries='Off',
             presentation_mode='Fast Play', extra_innings_runner='On')
    else:
        return False
    if method in ('reinforce', 'move', 'move_fans', 'attack_empty', 'fight', 'capture'):
        node(response, 'quest_ack', revision=run['revision'])
    return True
