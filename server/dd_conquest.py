"""One local Conquest map and the saved state for its regular battles."""

import uuid
from copy import deepcopy

import dd_progression
import dd_conquest_field as field
import dd_conquest_local as local


MAP_ID = 26301
SUB_MODE = 9
GOAL_ID = 26302
NAME = 'Local Conquest'
REWARD = 100
GRID_SIZE = 387
MINE, NEUTRAL = 30, 63
START, TARGET, RESERVE, OPPONENT = 107, 108, 106, 0
ROOKIE_FIGHT_SKILL = 4
PHASES = {0: 3, 3: 4, 4: 5, 5: 0}


def fresh():
    return dict(turn=1, phase=0, revision=0, shown=-1, pool=0, claimed=False,
                cells={str(START): [MINE, 20], str(RESERVE): [MINE, 1], str(TARGET): [OPPONENT, 2]},
                pending=None, receipts={})


def goal(node, parent, claimed):
    row = node(parent, 'goal', id=GOAL_ID, number=1, description='Finish a Conquest game.',
               complete=int(claimed), is_repeatable=0, display_index=0, has_progress=1,
               progress_cur=int(claimed), progress_max=1, stubs_amount=REWARD, xp_amount=0, item_id=0)
    node(row, 'item', id=0, type_id=0, rarity_id=0, rank=0, name='', texture_name='')


def board(node, response, run, team_id):
    words = [NEUTRAL << 14] * GRID_SIZE
    owned = []
    for key, (owner, fans) in run['cells'].items():
        tile = int(key)
        stronghold = tile in (START, TARGET)
        garrison = 1 if tile == TARGET and owner == OPPONENT else 0
        words[tile] = (1 << 21) | (stronghold << 20) | (owner << 14) | (fans << 7) | garrison
        if owner == MINE:
            owned.append(fans)
    root = node(response, 'quests')
    node(root, 'quest', chal_id=MAP_ID, turn=run['turn'], phase=run['phase'], start_hex=START,
         cap_tally=len(owned), fan_tally=sum(owned), goals_complete=int(run['claimed']), num_goals=1,
         skip=0, get_story=0, reinforce=run['pool'],
         reinforcements=run['pool'], team_lookup=','.join(map(str, range(31))),
         bits=','.join(map(str, words)))
    node(node(root, 'container', empty=1), 'hash', terr_id_them=TARGET, terr_id_me=START,
         difficulty=0, difficulty_name='Rookie')
    teams = node(root, 'teams')
    for owner in range(31):
        node(teams, 'team', team_id=team_id if owner == MINE else owner)
    notices = node(root, 'completed_goals')
    if run.get('reward_notice'):
        goal(node, notices, True)


def save(dd, run, stubs=0, result=None):
    state = dict(dd.state, conquest=run, solo_stubs=dd.state.get('solo_stubs', 0) + stubs)
    if result is not None:
        from dd import ids
        dd_progression.record_game(state, result, 'away', mode='Conquest', dd=dd,
                                   card_ids=ids(dd.active_squad()))
    dd.save(state)


def ack(node, response, run):
    node(response, 'quest_ack', revision=run['revision'])


def verify_battle(run, source, target):
    if (run['phase'] != 0 or (source, target) != (START, TARGET)
            or run['cells'][str(START)][1] < 2 or run['cells'][str(TARGET)][0] != OPPONENT):
        raise ValueError('Select the adjacent enemy stronghold in Attack.')


def settle(dd, run):
    pending = run['pending']
    result = pending.get('result')
    if result is None or pending.get('uuid') is None:
        save(dd, run)
        return 'awaiting fight'
    if result['uuid'] != pending['uuid'] or pending['revision'] != run['revision']:
        raise ValueError('Conquest result does not match the pending fight.')
    verify_battle(run, pending['source'], pending['target'])
    finished = result['outcome'] == 'FINISHED'
    totals = result['totals']
    won = finished and totals['away']['runs'] > totals['home']['runs']
    if won:
        held = run['cells'][str(START)][1]
        run['cells'][str(START)][1] = 1
        run['cells'][str(TARGET)] = [MINE, held - 1]
    award = finished and not run['claimed']
    if award:
        run.update(claimed=True, reward_notice=True)
    result.update(turn=run['turn'], won=won, awarded=award)
    run['receipts'][result['uuid']] = result
    run.update(pending=None, revision=run['revision'] + 1)
    save(dd, run, REWARD if award else 0, result)
    return 'accepted'


def record_result(dd, report, digest, account_id, account_name, created_at, team_id):
    active = dd.state.get('conquest_active', MAP_ID)
    field_run = dd.state.get('conquest_field') or {}
    run = deepcopy(dd.state.get('conquest'))
    game_uuid = report['game_uuid']
    original = local.receipt_map(dd.state, game_uuid)
    if (original is None and active in local.BOARDS and game_uuid not in field_run.get('receipts', {})
            and game_uuid not in (run or {}).get('receipts', {})):
        original = active
    if original is not None:
        return local.record_result(dd, original, report, digest, account_id, account_name, created_at, team_id)
    if (game_uuid in field_run.get('receipts', {})
            or active == field.FIELD_MAP and game_uuid not in (run or {}).get('receipts', {})):
        return field.record_result(dd, report, digest, account_id, account_name, created_at, team_id)
    if run is None:
        raise ValueError('No local Conquest map is active.')
    if str(uuid.UUID(game_uuid)) != game_uuid:
        raise ValueError('Invalid Conquest UUID.')
    if game_uuid in run['receipts']:
        if run['receipts'][game_uuid]['digest'] != digest:
            raise ValueError('Conflicting Conquest report.')
        return 'duplicate'
    pending = run['pending']
    if (not pending or not (pending.get('options') or pending.get('uuid'))
            or report['teams'] != {'home': OPPONENT, 'away': team_id}
            or report['players'] != {'home': 0, 'away': account_id}
            or report['scheduled'] not in (1, 3) or report['outcome'] not in ('FINISHED', 'QUIT', 'QUIT_ON')):
        raise ValueError('The report does not match the local Conquest matchup.')
    if 'result' in pending:
        if pending['result']['digest'] != digest:
            raise ValueError('Conquest result already submitted.')
        return 'duplicate'
    home = dd.clubs[OPPONENT][0] if OPPONENT in dd.clubs else dict(name='Orioles', location='Baltimore')
    away = dd.state['team']
    teams = dict(home=dict(id=OPPONENT, name=home['name'], location=home['location'], owner_id=0, owner_name='CPU'),
                 away=dict(id=team_id, name=away['name'], location=away['location'],
                           owner_id=account_id, owner_name=account_name))
    pending['result'] = dict(uuid=game_uuid, digest=digest, created_at=created_at, teams=teams, mode='Conquest',
                             sub_mode=SUB_MODE, progress_stats=report.get('progress_stats', {}),
                             card_stats=report.get('card_stats', {}),
                             **{key: report[key] for key in ('outcome', 'line_score', 'totals')})
    return settle(dd, run)


def reply(dd, response, route, params, node, team_id):
    method = route.rsplit('.', 1)[-1]
    active = dd.state.get('conquest_active', MAP_ID)
    selected = int(params.get('challenge_id', 0))
    if selected and selected not in (MAP_ID, field.FIELD_MAP) and selected not in local.BOARDS:
        raise ValueError('Unknown local Conquest map.')
    if method == 'update_active' or (method == 'view' and selected):
        destination = selected or active
        if active != destination:
            previous = (local.get_run(dd.state, active) if active in local.BOARDS
                        else dd.state.get('conquest_field' if active == field.FIELD_MAP else 'conquest')) or {}
            pending = previous.get('pending')
            if pending and (pending.get('options') or pending.get('uuid')):
                raise ValueError('Finish the pending Conquest game first.')
            dd.save(dict(dd.state, conquest_active=destination))
        if destination in local.BOARDS:
            return local.reply(dd, response, route, params, node, team_id, destination)
        if destination == field.FIELD_MAP:
            run = dd.state.get('conquest_field') or field.fresh()
            if 'conquest_field' not in dd.state:
                field.save(dd, run)
            if method == 'view':
                return field.reply(dd, response, route, params, node, team_id)
            ack(node, response, run)
            return True
    elif method != 'view_challenges' and active in local.BOARDS:
        return local.reply(dd, response, route, params, node, team_id, active)
    elif method != 'view_challenges' and active == field.FIELD_MAP:
        return field.reply(dd, response, route, params, node, team_id)
    source = dd.state.get('conquest')
    run = deepcopy(source) if source else fresh()
    if route == 'game_option.view':
        if not run['pending']:
            raise ValueError('Select a Conquest battle first.')
        if not run['pending'].get('options'):
            run['pending']['options'] = True
            save(dd, run)
        node(response, 'game_options', innings=1, hitting_difficulty='Rookie', pitching_difficulty='Rookie',
             guess_pitch='Off', quick_counts='Off', strike_zone='On', hot_zones='Off', balks='Off',
             umpire_accuracy='Perfect', umpire_close_plays='Perfect', ejections='Off', injuries='Off',
             presentation_mode='Fast Play', extra_innings_runner='On')
    elif method == 'view_challenges':
        auto_load = selected if selected == field.FIELD_MAP or selected in local.BOARDS else -1
        challenges = node(response, 'challenges', auto_load=auto_load)
        row = node(challenges, 'challenge', id=MAP_ID, name=NAME, preview_texture='CONQUEST_BATTERUPONE',
                   description='Play one local game on a small map.', requires_szn=0, timed=0, time_text='')
        goal(node, node(row, 'goals', num_complete=int(run['claimed'])), run['claimed'])
        field.challenge(dd, node, challenges, dd.state.get('conquest_field') or field.fresh())
        local.challenges(dd, node, challenges, selected, 'challenge_id' in params)
        if selected == field.FIELD_MAP and (field_run := dd.state.get('conquest_field')) and field_run['notices']:
            field.save(dd, dict(field_run, notices=[]))
        if run.get('reward_notice') and 'challenge_id' in params:
            run['reward_notice'] = False
            save(dd, run)
    elif method == 'update_active':
        if int(params.get('challenge_id', 0)) not in (0, MAP_ID):
            raise ValueError('Unknown local Conquest map.')
        if source is None:
            save(dd, run)
        ack(node, response, run)
    elif method == 'view':
        if source is None or run['shown'] != run['revision']:
            run['shown'] = run['revision']
            save(dd, run)
        board(node, response, run, team_id)
    elif method == 'skip_phase':
        if run['pending'] and (run['pending'].get('options') or run['pending'].get('uuid')):
            raise ValueError('Finish the pending Conquest game first.')
        if run['shown'] == run['revision']:
            phase = run['phase']
            run.update(phase=PHASES[phase], pool=2 if phase == 3 else 0, pending=None,
                       turn=run['turn'] + int(phase == 5), revision=run['revision'] + 1)
            save(dd, run)
        node(response, 'stories')
    elif method in ('get_connected_capital', 'get_connected_terr', 'move_fans_sources'):
        connected = node(response, 'connected')
        tag = 'owned' if method == 'move_fans_sources' else 'con'
        for tile, (owner, fans) in run['cells'].items():
            if owner == MINE and (method != 'move_fans_sources' or fans > 1):
                node(connected, tag, id=int(tile))
    elif method == 'steal_fans_view':
        node(node(response, 'steal_fans'), 'teams')
    elif method == 'reinforce':
        tile, amount = str(params.get('terr_id')), int(params.get('amount', 0))
        if run['phase'] != 4 or run['cells'].get(tile, [NEUTRAL])[0] != MINE or not 1 <= amount <= run['pool']:
            raise ValueError('Select a valid reinforcement.')
        run['cells'][tile][1] += amount
        run.update(pool=run['pool'] - amount, revision=run['revision'] + 1)
        save(dd, run)
        ack(node, response, run)
    elif method == 'challenge_team_view':
        start, target = int(params.get('terr_id_from', -1)), int(params.get('terr_id_to', -1))
        verify_battle(run, start, target)
        if not run['pending']:
            run['pending'] = dict(source=start, target=target, revision=run['revision'])
            save(dd, run)
        challenge = node(response, 'challenge', bar_pos=4, cq________a_6cvl='Local matchup')
        for name in ('Rookie', 'Veteran', 'All-Star', 'Hall of Fame', 'Legend'):
            node(challenge, 'skill_level', name=name, locked=int(name != 'Rookie'))
    elif method == 'fight':
        game_uuid = str(params.get('uuid', ''))
        if str(uuid.UUID(game_uuid)) != game_uuid:
            raise ValueError('Invalid Conquest battle UUID.')
        if game_uuid not in run['receipts']:
            start, target = int(params.get('terr_from', -1)), int(params.get('terr_id', -1))
            verify_battle(run, start, target)
            pending = run['pending']
            if (not pending or pending.get('uuid', game_uuid) != game_uuid
                    or int(params.get('action', -1)) != 1
                    or int(params.get('skill_level', -1)) != ROOKIE_FIGHT_SKILL):
                raise ValueError('Conquest fight does not match the selected battle.')
            pending['uuid'] = game_uuid
            settle(dd, run)
        ack(node, response, run)
    else:
        return False
    return True
