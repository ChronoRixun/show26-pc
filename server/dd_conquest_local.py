"""Routes and persistent game settlement for the original local Conquest boards."""

from copy import deepcopy
from uuid import UUID

import dd_programs as programs
import dd_progression
from dd_conquest_catalog import BOARDS
from dd_conquest_field import GRID_SIZE, MINE, NEUTRAL, PHASES


PROVENANCE = 'Original local map, rules and rewards'
SKILLS = ('Rookie', 'Veteran', 'All-Star', 'Hall of Fame', 'Legend')
ROOKIE = 4


def fresh(board):
    return dict(turn=1, phase=0, revision=0, shown=-1, pool=0, cells={
        str(tile): [board.strongholds.get(tile, NEUTRAL),
                    board.fans if tile == board.start else 2 + (tile % 5) if tile in board.strongholds else 0]
        for tile in board.coords
    }, pending=None, receipts={}, paid=[], repeat_paid=False, notices=[], stolen=0, last_steal=0, early=0)


def get_run(state, identifier):
    return state.get('conquest_local', {}).get(str(identifier))


def active_battle(state):
    return (get_run(state, state.get('conquest_active')) or {}).get('pending')


def receipt_map(state, game_uuid):
    return next((int(identifier) for identifier, run in state.get('conquest_local', {}).items()
                 if game_uuid in run['receipts']), None)


def report_receipt(state, game_uuid):
    identifier = receipt_map(state, game_uuid)
    return get_run(state, identifier)['receipts'][game_uuid] if identifier is not None else None


def neighbors(board, tile):
    row, col = board.coords[tile]
    for other, (r, c) in board.coords.items():
        if (r == row and abs(c - col) == 1
                or abs(r - row) == 1 and c - col in (0, 1 if row % 2 else -1)):
            yield other


def connected(board, run, start):
    if run['cells'].get(str(start), (NEUTRAL,))[0] != MINE:
        return set()
    reached, queue = {start}, [start]
    for tile in queue:
        for other in neighbors(board, tile):
            if other not in reached and run['cells'][str(other)][0] == MINE:
                reached.add(other)
                queue.append(other)
    return reached


def counts(board, run):
    cells = run['cells']
    fans = [fans for owner, fans in cells.values() if owner == MINE]
    enemy = sum(tile != board.start and cells[str(tile)][0] == MINE for tile in board.strongholds)
    return dict(territories=len(fans), fans=sum(fans), enemy=enemy, stolen=run['stolen'], early=run['early'])


def paid(run, index, goal):
    return run['repeat_paid'] if goal.repeatable else index in run['paid']


def emit_goals(dd, node, parent, board, run, *, notices=False):
    tally = counts(board, run)
    for index, goal in enumerate(board.goals):
        if notices and index not in run['notices']:
            continue
        complete = paid(run, index, goal)
        item = next((reward for reward in goal.rewards if reward.kind == 'pack'), None)
        row = node(parent, 'goal', id=board.id + index + 1, number=index + 1, description=goal.description,
                   complete=int(complete), is_repeatable=int(goal.repeatable), display_index=index, has_progress=1,
                   progress_cur=goal.target if complete else min(tally[goal.key], goal.target),
                   progress_max=goal.target, stubs_amount=sum(r.value for r in goal.rewards if r.kind == 'stubs'),
                   xp_amount=sum(r.value for r in goal.rewards if r.kind == 'xp'),
                   item_id=item.value if item else 0, item_quantity=int(item is not None))
        if item:
            programs.reward_face(dd, node, row, item, preview=True)
        else:
            node(row, 'item', id=0, type_id=0, rarity_id=0, rank=0, name='', texture_name='')


def challenges(dd, node, parent, selected, clear_notice):
    for board in BOARDS.values():
        run = get_run(dd.state, board.id) or fresh(board)
        row = node(parent, 'challenge', id=board.id, name=board.name, preview_texture='CONQUEST_BATTERUPONE',
                   description='Capture territories and strongholds for local rewards.',
                   requires_szn=0, timed=0, time_text='', provenance=PROVENANCE)
        goals = node(row, 'goals', num_complete=sum(paid(run, index, goal)
                                                  for index, goal in enumerate(board.goals)))
        emit_goals(dd, node, goals, board, run)
        if clear_notice and board.id == selected and run['notices']:
            save(dd, board, dict(run, notices=[]))


def save(dd, board, run, *, result=None):
    runs = dict(dd.state.get('conquest_local', {}), **{str(board.id): run})
    state = dict(dd.state, conquest_local=runs)
    if result is not None:
        from dd import ids
        dd_progression.record_game(state, result, 'away', mode='Conquest', dd=dd, card_ids=ids(dd.active_squad()))
    tally = counts(board, run)
    for index, goal in enumerate(board.goals):
        if paid(run, index, goal) or tally[goal.key] < goal.target:
            continue
        dd_progression.mutable_inventory(state)
        for reward in goal.rewards:
            programs.grant(dd, state, reward)
        if goal.repeatable:
            run['repeat_paid'] = True
        else:
            run['paid'].append(index)
        run['notices'].append(index)
    dd.save(state)


def board_view(dd, node, response, board, run, team_id):
    words = [NEUTRAL << 14] * GRID_SIZE
    for key, (owner, fans) in run['cells'].items():
        tile = int(key)
        stronghold = tile in board.strongholds
        words[tile] = (1 << 21) | (stronghold << 20) | (owner << 14) | (fans << 7) | int(stronghold and owner != MINE)
    tally = counts(board, run)
    outer = node(response, 'quests')
    node(outer, 'quest', chal_id=board.id, turn=run['turn'], phase=run['phase'], start_hex=board.start,
         cap_tally=tally['territories'], fan_tally=tally['fans'],
         goals_complete=sum(paid(run, index, goal) for index, goal in enumerate(board.goals)),
         num_goals=len(board.goals), skip=0, get_story=0, reinforce=run['pool'],
         reinforcements=run['pool'], team_lookup=','.join(map(str, range(31))),
         bits=','.join(map(str, words)), provenance=PROVENANCE)
    pending = run['pending']
    container = node(outer, 'container', empty=int(pending is None))
    if pending:
        skill = pending.get('skill', pending['minimum']) - ROOKIE
        node(container, 'hash', terr_id_them=pending['target'], terr_id_me=pending['source'],
             difficulty=skill, difficulty_name=SKILLS[skill])
    teams = node(outer, 'teams')
    for owner in range(31):
        node(teams, 'team', team_id=team_id if owner == MINE else owner)
    emit_goals(dd, node, node(outer, 'completed_goals'), board, run, notices=True)


def capture(run, source, target):
    first = run['cells'][str(source)]
    run['cells'][str(target)] = [MINE, first[1] - 1]
    first[1] = 1


def attack_target(board, run, source, target):
    cells = run['cells']
    first = cells.get(str(source), (NEUTRAL, 0))
    last = cells.get(str(target))
    if (run['phase'] != 0 or first[0] != MINE or first[1] < 2
            or not last or last[0] == MINE or target not in neighbors(board, source)):
        raise ValueError('Select an adjacent territory reachable in Attack.')
    return last


def can_steal(board, run, target):
    owner, fans = run['cells'].get(str(target), (NEUTRAL, 0))
    return (run['phase'] == 3 and run['last_steal'] != run['turn'] and target in board.strongholds
            and owner not in (MINE, NEUTRAL) and fans > 1 and run['cells'][str(board.start)][1] < 127)


def select_battle(board, run, source, target):
    steal = run['phase'] == 3
    if steal:
        if source != board.start or not can_steal(board, run, target):
            raise ValueError('Select an opposing stronghold to Steal Fans.')
        club, defenders = run['cells'][str(target)]
        minimum = ROOKIE
    else:
        club, defenders = attack_target(board, run, source, target)
        attackers = run['cells'][str(source)][1] - 1
        minimum = ROOKIE + sum(attackers < defenders * ratio for ratio in (4, 3, 2, 1))
    return dict(source=source, target=target, club=club, steal=steal, minimum=minimum,
                revision=run['revision'])


def settle(dd, board, run):
    pending = run['pending']
    result = pending.get('result')
    if result is None or not pending.get('uuid'):
        save(dd, board, run)
        return 'awaiting fight'
    if result['uuid'] != pending['uuid'] or pending['revision'] != run['revision']:
        raise ValueError('Conquest result does not match the selected fight.')
    source, target = pending['source'], pending['target']
    won = result['outcome'] == 'FINISHED' and result['totals']['away']['runs'] > result['totals']['home']['runs']
    stolen = 0
    if pending['steal']:
        run['last_steal'] = run['turn']
        if won:
            home, opponent = run['cells'][str(source)], run['cells'][str(target)]
            stolen = min(pending['skill'] - ROOKIE + 1, opponent[1] - 1, 127 - home[1])
            home[1] += stolen
            opponent[1] -= stolen
            run['stolen'] += stolen
    elif won:
        capture(run, source, target)
        if target in board.strongholds and run['turn'] <= 4:
            run['early'] = 1
    result.update(turn=run['turn'], won=won, stolen=stolen, skill_level=pending['skill'],
                  skill_name=SKILLS[pending['skill'] - ROOKIE])
    run['receipts'][result['uuid']] = result
    run.update(pending=None, revision=run['revision'] + 1)
    save(dd, board, run, result=result)
    return 'accepted'


def record_result(dd, identifier, report, digest, account_id, account_name, created_at, team_id):
    board = BOARDS[identifier]
    run = deepcopy(get_run(dd.state, board.id))
    game_uuid = report['game_uuid']
    if str(UUID(game_uuid)) != game_uuid:
        raise ValueError('Invalid Conquest game UUID.')
    if run is None:
        raise ValueError('Open the local Conquest board first.')
    if game_uuid in run['receipts']:
        if run['receipts'][game_uuid]['digest'] != digest:
            raise ValueError('Conflicting Conquest report.')
        return 'duplicate'
    pending = run['pending']
    club = pending['club'] if pending else None
    if (not pending or not (pending.get('options') or pending.get('uuid'))
            or pending.get('uuid', game_uuid) != game_uuid
            or report['teams'] != {'home': club, 'away': team_id}
            or report['players'] != {'home': 0, 'away': account_id}
            or report['scheduled'] != 3 or report['outcome'] not in ('FINISHED', 'QUIT', 'QUIT_ON')):
        raise ValueError('The report does not match the selected Conquest game.')
    if 'result' in pending:
        existing = pending['result']
        if existing['uuid'] != game_uuid or existing['digest'] != digest:
            raise ValueError('A Conquest result is already awaiting this fight.')
        return 'duplicate'
    home = dd.clubs[club][0]
    away = dd.state['team']
    teams = dict(home=dict(id=club, name=home['name'], location=home['location'], owner_id=0, owner_name='CPU'),
                 away=dict(id=team_id, name=away['name'], location=away['location'],
                           owner_id=account_id, owner_name=account_name))
    pending['result'] = dict(uuid=game_uuid, digest=digest, created_at=created_at, teams=teams, mode='Conquest',
                             sub_mode=9, scheduled=3, progress_stats=report.get('progress_stats', {}),
                             card_stats=report.get('card_stats', {}),
                             **{key: report[key] for key in ('outcome', 'line_score', 'totals')})
    return settle(dd, board, run)


def pair(params, source_key, target_key, default_source=-1):
    return int(params.get(source_key, default_source)), int(params.get(target_key, -1))


def reply(dd, response, route, params, node, team_id, identifier):
    board = BOARDS[identifier]
    stored = get_run(dd.state, identifier)
    run = deepcopy(stored) if stored else fresh(board)
    method = route.rsplit('.', 1)[-1]
    pending = run['pending']
    busy = pending and (pending.get('options') or pending.get('uuid'))
    cells = run['cells']
    if route == 'arena_quests.view':
        if run['shown'] != run['revision']:
            run['shown'] = run['revision']
            save(dd, board, run)
        board_view(dd, node, response, board, run, team_id)
    elif method == 'update_active':
        if stored is None:
            save(dd, board, run)
        node(response, 'quest_ack', revision=run['revision'])
    elif method == 'skip_phase':
        if busy:
            raise ValueError('Finish the pending Conquest game first.')
        if run['shown'] == run['revision']:
            phase = run['phase']
            run.update(phase=PHASES[phase], pool=max(3, counts(board, run)['territories'] // 3) if phase == 3 else 0,
                       pending=None, turn=run['turn'] + int(phase == 5), revision=run['revision'] + 1)
            save(dd, board, run)
        node(response, 'stories')
    elif method == 'restart':
        if busy:
            raise ValueError('Finish the pending Conquest game first.')
        if run['revision'] != run.get('restarted_at', 0):
            revision = run['revision'] + 1
            run = dict(fresh(board), paid=run['paid'], receipts=run['receipts'],
                       revision=revision, restarted_at=revision)
            save(dd, board, run)
        node(response, 'quest_ack', revision=run['revision'])
    elif method in ('get_connected_capital', 'get_connected_terr', 'move_fans_sources'):
        parent = node(response, 'connected')
        origin = int(params.get('terr_id', params.get('terr_from_id', board.start)))
        sources = method == 'move_fans_sources'
        allowed = (int(tile) for tile, (owner, fans) in cells.items() if owner == MINE and fans > 1) if sources else (
            sorted(connected(board, run, board.start if method == 'get_connected_capital' else origin)))
        for tile in allowed:
            node(parent, 'owned' if sources else 'con', id=tile)
    elif method == 'steal_fans_view':
        teams = node(node(response, 'steal_fans'), 'teams')
        for tile in board.strongholds:
            if can_steal(board, run, tile):
                owner, fans = cells[str(tile)]
                entry = node(teams, 'team', id=owner, team_id=owner, terr_id=tile, fans=fans)
                for skill in SKILLS:
                    node(entry, 'skill_level', name=skill, locked=0)
    elif method == 'reinforce':
        tile, amount = str(params.get('terr_id')), int(params.get('amount', 0))
        if (run['phase'] != 4 or cells.get(tile, (NEUTRAL,))[0] != MINE
                or not 1 <= amount <= min(run['pool'], 127 - cells[tile][1])):
            raise ValueError('Select a valid reinforcement.')
        cells[tile][1] += amount
        run.update(pool=run['pool'] - amount, revision=run['revision'] + 1)
        save(dd, board, run)
        node(response, 'quest_ack', revision=run['revision'])
    elif method in ('move_fans', 'move'):
        source = int(params.get('terr_id_from', params.get('terr_from_id', -1)))
        target = int(params.get('terr_id_to', params.get('terr_to_id', -1)))
        amount = int(params.get('amount', 0))
        if (run['phase'] != 5 or source == target or target not in connected(board, run, source)
                or not 1 <= amount <= min(cells[str(source)][1] - 1, 127 - cells[str(target)][1])):
            raise ValueError('Select a valid fan transfer.')
        cells[str(source)][1] -= amount
        cells[str(target)][1] += amount
        run['revision'] += 1
        save(dd, board, run)
        node(response, 'quest_ack', revision=run['revision'])
    elif method == 'challenge_team_view':
        source, target = pair(params, 'terr_id_from', 'terr_id_to', board.start)
        battle = select_battle(board, run, source, target)
        if busy and (source, target) != (pending['source'], pending['target']):
            raise ValueError('Finish the pending Conquest game first.')
        if battle['club'] != NEUTRAL and not busy:
            run['pending'] = battle
            save(dd, board, run)
        minimum = battle['minimum']
        row = node(response, 'challenge', bar_pos=minimum, cq________a_6cvl='Local matchup')
        for index, skill in enumerate(SKILLS, ROOKIE):
            node(row, 'skill_level', name=skill, locked=int(index < minimum))
    elif method in ('attack_empty', 'fight', 'capture'):
        game_uuid = str(params.get('uuid', ''))
        if game_uuid in run['receipts']:
            node(response, 'quest_ack', revision=run['revision'])
            return True
        if method == 'attack_empty':
            source, target = pair(params, 'hex_id_from', 'hex_id_to')
        else:
            source = int(params.get('terr_from', params.get('terr_id_from', board.start)))
            target = int(params.get('terr_id', params.get('terr_id_to', -1)))
        if not busy and cells.get(str(target), (NEUTRAL,))[0] == MINE:
            node(response, 'quest_ack', revision=run['revision'])
            return True
        if not busy and run['phase'] == 0 and attack_target(board, run, source, target)[0] == NEUTRAL:
            capture(run, source, target)
            run.update(pending=None, revision=run['revision'] + 1)
            save(dd, board, run)
        else:
            action = int(params.get('action', -1))
            skill = int(params.get('skill_level', -1))
            if (method == 'attack_empty' or not pending
                    or str(UUID(game_uuid)) != game_uuid or (source, target) != (pending['source'], pending['target'])
                    or action not in ((1, 2) if pending['steal'] else (1,))
                    or not pending['minimum'] <= skill < ROOKIE + len(SKILLS)
                    or pending.get('explicit_skill', skill) != skill or pending.get('uuid', game_uuid) != game_uuid
                    or pending.get('result', {}).get('uuid', game_uuid) != game_uuid):
                raise ValueError('Conquest fight does not match the selected battle.')
            pending.update(uuid=game_uuid, skill=skill)
            settle(dd, board, run)
        node(response, 'quest_ack', revision=run['revision'])
    elif route == 'game_option.view':
        if not pending:
            raise ValueError('Select a Conquest battle first.')
        if not pending.get('options'):
            if 'skill_level' in params:
                skill = int(params['skill_level'])
                if not pending['minimum'] <= skill < ROOKIE + len(SKILLS):
                    raise ValueError('Select an unlocked difficulty.')
                pending.update(explicit_skill=skill, skill=skill)
            pending['options'] = True
            save(dd, board, run)
        name = SKILLS[pending.get('skill', pending['minimum']) - ROOKIE]
        node(response, 'game_options', innings=3, hitting_difficulty=name, pitching_difficulty=name,
             guess_pitch='Off', quick_counts='Off', strike_zone='On', hot_zones='Off', balks='Off',
             umpire_accuracy='Perfect', umpire_close_plays='Perfect', ejections='Off', injuries='Off',
             presentation_mode='Fast Play', extra_innings_runner='On')
    else:
        return False
    return True
