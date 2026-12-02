"""Wire replies and saved state for the local Diamond Quest."""

import json
from copy import deepcopy
from hashlib import sha256
from uuid import UUID

import dd_economy
import dd_moments
import dd_progression


QUEST_ID = 26601
NAME = 'Local Diamond Quest'
GAME_OPTIONS_TYPE = 'ARENACOACHS'
SUB_MODE = 8
ROOKIE_SKILL = 4
DIFFICULTIES = ('Rookie', 'Veteran', 'All-Star', 'Hall of Fame', 'Legend', 'G.O.A.T.')
# PS5 facts section 4.2, Pipeline base odds. The Spooky table came from a saved
# run and its starting modifiers are unknown.
STADIUM_ODDS = ((10, 2), (20, 6), (30, 10), (45, 20), (70, 35), (100, 70))
RARE_PACK = dd_economy.SILVER
EPIC_PACK = dd_economy.GOLD

# Native column masks and dense indexing from the board initializer at 0xe8b240.
COLUMN_MASKS = (0xc0, 0x1e0, 0x3f0, 0x7f8, 0xffc, 0x1ffe, 0x3fff,
                0x3fff, 0x1ffe, 0xffc, 0x7f8, 0x3f0, 0x1e0, 0xc0)
BOARD_COORDINATES = tuple(
    (column, row)
    for column, mask in enumerate(COLUMN_MASKS)
    for row in range(14)
    if mask & (1 << (13 - row))
)
START_SPACE = BOARD_COORDINATES.index((6, 6))
STADIUM_SPACE = BOARD_COORDINATES.index((6, 8))
SECOND_STADIUM_SPACE = BOARD_COORDINATES.index((9, 8))
STADIUMS = {
    STADIUM_SPACE: (0, 0, 'Orioles', 'Baltimore'),
    SECOND_STADIUM_SPACE: (1, 1, 'Red Sox', 'Boston'),
}
PLAYABLE_SPACES = frozenset(
    space for space, (column, row) in enumerate(BOARD_COORDINATES)
    if 3 <= column <= 10 and (4, 3, 2, 1, 1, 2, 3, 6)[column - 3] <= row <= 8
)
PEANUT_SPACE = BOARD_COORDINATES.index((6, 7))
MYSTERY_SPACE = BOARD_COORDINATES.index((7, 7))
CART_SPACE = BOARD_COORDINATES.index((8, 7))
TREASURE_SPACE = BOARD_COORDINATES.index((7, 8))
OPPONENT_SPACE = BOARD_COORDINATES.index((5, 6))
SWEEPER_PATH = tuple(BOARD_COORDINATES.index(point) for point in ((8, 8), (8, 7), (8, 6), (7, 6)))
SWEEPER_START = SWEEPER_PATH[0]
SPACE_ACTIVE = 1 << 27
SPACE_STARTING_POINT = 1 << 26
SPACE_STADIUM = 1 << 24
SPACE_VISITED = 1 << 6

# Guarded traces identify types 1 (cart), 2 (opponent), 4 (hazard) and 5 (mini boss).
# The chest and mystery type assignments still require a guarded trace.
TILE_TYPES = {CART_SPACE: 1, OPPONENT_SPACE: 2, TREASURE_SPACE: 3, MYSTERY_SPACE: 6}
ROLLS = (3, 6, 1, 4, 2, 5)
PEANUT_TILE_AMOUNT = 25
MYSTERY_PEANUT_AMOUNT = 50
CONCESSION_COST = 25
CONCESSION_ID = 26611
PERK_ID = 26612
YIP_ID = 26613
TREASURE_ID = 26614
MOMENT_ID = 26615
SITUATION_ID = 26616
MOMENT_TEAM_ID = 26617
OPPONENT_GOAL = 'Tally 4 total bases.'
TREASURE_STUBS = 50
SWEEPER_COOLDOWN = 2
SWEEPER_PENALTY = 25


def integer(params, key, default):
    value = params.get(key, default)
    if isinstance(value, bool) or isinstance(value, float) and not value.is_integer():
        raise ValueError(f'Invalid Diamond Quest {key}.')
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f'Invalid Diamond Quest {key}.') from exc


def fresh_run(sequence=0):
    return dict(space=START_SPACE, sweeper_space=SWEEPER_START, remaining_moves=0,
                peanuts=0, visited=[START_SPACE], stadiums_defeated=[], roll_count=0,
                last_move=None, space_grants=[], perk=False, yip=False, yip_expired=False,
                purchased=False, sweeper_cooldown=0, sweeper_defeated=False,
                sweeper_encounter=None, sequence=sequence, status='active', pending=None,
                treasure=False, extraction=None, drop_rate_delta=0, stadium_packs={},
                stadium_skill=ROOKIE_SKILL, opponent_status=None, move_count=0,
                sweeper_moved_at=0)


def start_run(dd):
    sequence = dd.state.get('diamond_quest_sequence', 0) + 1
    dd.save(dict(dd.state, diamond_quest_sequence=sequence, diamond_quest=fresh_run(sequence)))


def perk_or_yip(node, parent, tag):
    is_perk = tag != 'yip'
    return node(parent, tag, id=PERK_ID if is_perk else YIP_ID, type_id=0,
                series_id=0, rarity_id=0, quick_sell_value=0, is_discovered=1,
                name='Local Scout' if is_perk else 'Local Nerves',
                description='A local quest effect.', texture_name='',
                behavior=0, behavior2=0, strength=0, strength2=0, active_counts=0,
                active_runner_situation=0, active_score=0, active_score_parameter=0,
                active_outs=0, active_game_type=0, active_situation=0,
                active_comparison=0, active_comparison_parameter=0)


def quest_definition(node, parent, run, *, active_effects=False):
    challenge = node(parent, 'challenge', id=QUEST_ID, map_id=QUEST_ID, name=NAME,
                     description='Win a stadium game and escape, or keep going for another pack.',
                     squad_type='No Restrictions', started=int(run is not None and run['status'] == 'active'),
                     coachs_run_id=run['sequence'] if run else 0, num_stadiums=len(STADIUMS),
                     perks_purchased=int(run is not None and run['purchased']))
    rewards = node(challenge, 'rewards')
    render_pack_reward(node, rewards, 'guaranteed_reward', dd_economy.SHOW_PACK, dd_economy.SHOW_PACK)
    render_pack_reward(node, rewards, 'base_card', RARE_PACK, RARE_PACK)
    render_pack_reward(node, rewards, 'rare_card', EPIC_PACK, EPIC_PACK)
    stadium_odds(node, challenge, run)
    teams = node(node(challenge, 'stadiums'), 'teams')
    for space, (club, stadium_id, name, location) in STADIUMS.items():
        stadium = node(teams, 'team', space_index=space, id=club, stadium_id=stadium_id,
                       name=name, location=location)
        render_pack_reward(node, node(stadium, 'base_cards'), 'item', RARE_PACK, RARE_PACK)
        render_pack_reward(node, node(stadium, 'rare_cards'), 'item', EPIC_PACK, EPIC_PACK)
    opponents = node(challenge, 'opponents')
    node(node(opponents, 'moments'), 'moment', id=MOMENT_ID, space_index=OPPONENT_SPACE)
    node(node(opponents, 'teams'), 'team', id=0, stadium_id=0, name='Orioles')
    perks = node(challenge, 'perks')
    yips = node(challenge, 'yips')
    if not active_effects or run['perk']:
        perk_or_yip(node, perks, 'perk')
    if not active_effects or run['yip']:
        perk_or_yip(node, yips, 'yip')
    sweeper = node(challenge, 'zone_sweepers')
    node(sweeper, 'rewards')
    perk_or_yip(node, node(sweeper, 'zone_sweeper_yips'), 'yip')
    perk_or_yip(node, node(sweeper, 'zone_sweeper_perks'), 'perk')
    return challenge


def board(node, response, run):
    state = run if run is not None else fresh_run()
    visited = set(state['visited'])
    words = [
        (SPACE_ACTIVE if space in PLAYABLE_SPACES else 0)
        | (SPACE_VISITED if space in visited else 0)
        | (SPACE_STARTING_POINT if space == START_SPACE else 0)
        | (SPACE_STADIUM if space in STADIUMS else 0)
        | ((SWEEPER_PATH.index(space) + 1) << 12 if space in SWEEPER_PATH else 0)
        | TILE_TYPES.get(space, 0)
        for space in range(len(BOARD_COORDINATES))
    ]
    defeated = state['stadiums_defeated']
    row = node(node(response, 'coachs_runs'), 'coachs_run', id=state['sequence'], challenge_id=QUEST_ID,
               coachs_run_id=state['sequence'],
               map_id=QUEST_ID, max_spaces=len(words), bits=','.join(map(str, words)),
               STARTING_SPACE_ID=START_SPACE, SWEEPER_STARTING_SPACE=SWEEPER_START,
               current_space=state['space'], current_sweeper_space=state['sweeper_space'],
               remaining_moves=state['remaining_moves'], peanuts=state['peanuts'],
               zone_sweeper_state=int(state['sweeper_cooldown'] > 0),
               sweeper_cooldown=state['sweeper_cooldown'], sweeper_defeated=int(state['sweeper_defeated']),
               sweeper_peanut_penalty=SWEEPER_PENALTY, uncover_progress=100 * len(visited) // len(PLAYABLE_SPACES),
               num_stadiums=len(STADIUMS),
               num_stadiums_defeated=len(defeated), in_stadium_flow=int(state['pending'] is not None),
               treasure_count=int(state['treasure']), drop_rate_delta=state['drop_rate_delta'],
               is_current_stadium_defeated=int(state['space'] in defeated),
               stadiums_defeated=','.join(map(str, defeated)))
    quest_definition(node, row, run)
    inventories = (('perk_inventory', 'perk', state['perk']),
                   ('yip_inventory', 'yip', state['yip']),
                   ('expired_yips', 'yip', state['yip_expired']))
    for name, tag, active in inventories:
        container = node(row, name)
        if active:
            perk_or_yip(node, container, tag)


def adjacent(source, target):
    if source not in PLAYABLE_SPACES or target not in PLAYABLE_SPACES:
        return False
    col1, row1 = BOARD_COORDINATES[source]
    col2, row2 = BOARD_COORDINATES[target]
    return abs(col1 - col2) + abs(row1 - row2) == 1


def check_sweeper_encounter(run):
    if (run['space'] == run['sweeper_space'] and not run['sweeper_cooldown']
            and not run['sweeper_defeated'] and run['sweeper_encounter'] is None):
        run['sweeper_encounter'] = dict(penalty=False, cooldown=False)


def roll(run):
    if run['remaining_moves']:
        return
    value = ROLLS[run['roll_count'] % len(ROLLS)]
    run.update(remaining_moves=value, roll_count=run['roll_count'] + 1,
               yip_expired=run['yip'], yip=value == 1, perk=run['perk'] or value == 6)
    if run['sweeper_cooldown']:
        run['sweeper_cooldown'] -= 1
        if not run['sweeper_cooldown']:
            run.update(sweeper_space=SWEEPER_START, sweeper_encounter=None)


def move(run, params):
    source = integer(params, 'current_space_id', -1)
    target = integer(params, 'selected_space_id', -1)
    if run['space'] == target and run['last_move'] == [source, target]:
        return
    if source != run['space'] or not adjacent(source, target) or not run['remaining_moves']:
        raise ValueError('Roll and select an adjacent Diamond Quest space.')
    if source == OPPONENT_SPACE and run['opponent_status'] in ('offered', 'forfeit_pending'):
        forfeit_opponent(run)
    run.update(space=target, last_move=[source, target], remaining_moves=run['remaining_moves'] - 1,
               move_count=run['move_count'] + 1)
    if target not in run['visited']:
        run['visited'].append(target)
    if target == TREASURE_SPACE:
        run['treasure'] = True
    if target == PEANUT_SPACE:
        grant_peanuts(run, PEANUT_TILE_AMOUNT)
    if target in STADIUMS:
        run['stadium_skill'] = ROOKIE_SKILL
    check_sweeper_encounter(run)


def move_sweeper(run, params):
    target = integer(params, 'selected_space_id', -1)
    source = run['sweeper_space']
    if source == target:
        return
    if (target not in SWEEPER_PATH or abs(SWEEPER_PATH.index(source) - SWEEPER_PATH.index(target)) != 1
            or run['sweeper_cooldown'] or run['sweeper_defeated'] or run['move_count'] <= run['sweeper_moved_at']):
        raise ValueError('Invalid Diamond Quest sweeper movement.')
    run.update(sweeper_space=target, sweeper_moved_at=run['move_count'])
    check_sweeper_encounter(run)


def grant_peanuts(run, amount):
    space = run['space']
    expected = {PEANUT_SPACE: PEANUT_TILE_AMOUNT, MYSTERY_SPACE: MYSTERY_PEANUT_AMOUNT}.get(space)
    if amount != expected:
        raise ValueError('No matching Diamond Quest peanut grant.')
    if space not in run['space_grants']:
        run['space_grants'].append(space)
        run['peanuts'] += amount


def sweeper_action(run, method, params):
    encounter = run['sweeper_encounter']
    if encounter is None:
        raise ValueError('No Diamond Quest sweeper encounter.')
    if method == 'deduct_peanuts':
        if integer(params, 'peanut_percentage', -1) != SWEEPER_PENALTY:
            raise ValueError('Invalid Diamond Quest sweeper penalty.')
        if not encounter['penalty']:
            run['peanuts'] -= run['peanuts'] * SWEEPER_PENALTY // 100
            encounter['penalty'] = True
    elif not encounter['cooldown']:
        run['sweeper_cooldown'] = SWEEPER_COOLDOWN
        encounter['cooldown'] = True


def concessions(node, response, run):
    cart = node(response, 'coachs_cart', peanuts=run['peanuts'])
    offer = node(cart, 'concession', id=CONCESSION_ID, cost=CONCESSION_COST,
                 purchased=int(run['purchased']), name='Local Scout', description='A local quest perk.')
    perk_or_yip(node, offer, 'item')


def purchase(run, params):
    if integer(params, 'concession_id', -1) != CONCESSION_ID or integer(params, 'cost', -1) != CONCESSION_COST:
        raise ValueError('Unknown Diamond Quest concession or price.')
    if run['purchased']:
        return
    if run['space'] != CART_SPACE or run['peanuts'] < CONCESSION_COST:
        raise ValueError('Visit the cart with enough peanuts.')
    run.update(peanuts=run['peanuts'] - CONCESSION_COST, purchased=True, perk=True)


def stadium_ready(run):
    return (run['status'] == 'active' and run['space'] in STADIUMS
            and run['space'] not in run['stadiums_defeated'])


def odds(skill, delta):
    return tuple(max(0, min(100, rate + delta)) for rate in STADIUM_ODDS[skill - ROOKIE_SKILL])


def stadium_odds(node, challenge, run):
    levels = node(challenge, 'difficulties')
    delta = run['drop_rate_delta'] if run is not None else 0
    for skill, name in enumerate(DIFFICULTIES, ROOKIE_SKILL):
        rare, epic = odds(skill, delta)
        node(levels, 'difficulty', id=skill, skill_level=skill, name=name, rare_drop_rate=rare,
             epic_drop_rate=epic)


def pack_awards(game_uuid, skill, delta):
    awards = [dd_economy.SHOW_PACK]
    rolls = sha256(UUID(game_uuid).bytes).digest()
    for product, rate, offset in zip((RARE_PACK, EPIC_PACK), odds(skill, delta), (0, 8), strict=True):
        if int.from_bytes(rolls[offset:offset + 8], 'little') % 100 < rate:
            awards.append(product)
    return awards


def stadium_difficulty(dd, params):
    saved = dd.state.get('diamond_quest')
    skill = saved['stadium_skill'] if saved is not None else ROOKIE_SKILL
    chosen = params.get('skill_level')
    if chosen is not None:
        skill = integer(params, 'skill_level', ROOKIE_SKILL)
        if (not ROOKIE_SKILL <= skill < ROOKIE_SKILL + len(DIFFICULTIES)
                or saved is None or not stadium_ready(saved)):
            raise ValueError('Select a valid Diamond Quest stadium difficulty.')
        if saved['stadium_skill'] != skill:
            if saved['pending'] is not None:
                raise ValueError('The Diamond Quest stadium game has already started.')
            dd.save(dict(dd.state, diamond_quest=dict(saved, stadium_skill=skill)))
    return DIFFICULTIES[skill - ROOKIE_SKILL]


def difficulties(node, response, run, params):
    enemy = integer(params, 'type', 0)
    if enemy == 0 and stadium_ready(run):
        club, stadium, name, _ = STADIUMS[run['space']]
        title, criterion = name, 'Win the stadium game.'
    elif (enemy == 1 and run['status'] == 'active' and run['pending'] is None
          and run['space'] == OPPONENT_SPACE and run['opponent_status'] in (None, 'offered')
          and integer(params, 'moment_id', MOMENT_ID) == MOMENT_ID):
        run['opponent_status'] = 'offered'
        club, stadium, title, criterion = 0, 0, 'Opponent Challenge', OPPONENT_GOAL
    else:
        raise ValueError('Select the local Diamond Quest stadium.')
    challenge = quest_definition(node, response, run, active_effects=True)
    challenge.set('type', str(enemy))
    node(challenge, 'team', id=club, stadium_id=stadium, name=title)
    node(challenge, 'drop_rate_mods', quit_mod=-5)
    node(challenge, 'rewards_earned')
    node(node(response, 'goals'), 'criteria', desc=criterion)


def forfeit_opponent(run, *, tentative=False):
    if run['opponent_status'] != 'forfeit_pending':
        run['drop_rate_delta'] -= 5
    run['opponent_status'] = 'forfeit_pending' if tentative else 'forfeited'


def moment_scoped(route, params):
    if route == 'singles_mission.view_missions_by_ids':
        return str(MOMENT_ID) in str(params.get('moment_ids', '')).split(',')
    if route == 'singles_mission.view_situations':
        return str(SITUATION_ID) in str(params.get('situation_ids', '')).split(',')
    if route == 'singles_mission.view_teams':
        return str(MOMENT_TEAM_ID) in str(params.get('team_ids', '')).split(',')
    return route == 'singles_mission.score_post' and str(params.get('mission_id', '')) == str(MOMENT_ID)


def moment_reply(dd, response, route, params, node):
    if route == 'singles_mission.view_missions_by_ids':
        options = json.loads(dd_moments.options(MOMENT_TEAM_ID, situation_id=SITUATION_ID))
        entry = options['OptionsList'][0]
        entry['GameplaySetupData']['NumInnings'] = 1
        entry['DurationData']['Value'] = 3
        result = json.dumps(dict(stat_binder=0, stat_conditions=[
            dict(mode='batting', field='TB', condition='>=', value=4, id=-1,
                 pre='Tally ', post=' total bases', post_singular=' total base'),
        ]))
        group = node(response, 'SinglesMissionSet', set_id=QUEST_ID)
        node(group, 'SinglesMission', Id=MOMENT_ID, GroupId=QUEST_ID, SetsId=QUEST_ID,
             Name='Opponent Challenge', Description=OPPONENT_GOAL, NumGames=1, Repeatable='false',
             StartDate=0, EndDate=0, Order=0, Large_Texture=dd_moments.TEXTURE,
             UnlockCriteriaInitialState=dd_moments.AVAILABLE, UnlockCriteriaType=0,
             UnlockCriteriaDesc='', UnlockCriteriaDetail='{}', BuyInCostStubs=0, BuyInCostTix=0,
             WinningCriteriaType=0, WinningCriteriaDetail=result, LosingCriteriaType=0,
             LosingCriteriaDetail='{}', PerGameOptions=json.dumps(options), RewardsXp=0,
             RewardsStubs=0, RewardsItem=0, RewardsItemQty=0, RewardsTix=0, RewardsItemNoSell='false',
             NumRepeats=0, Timed='false', TimeText='', ShowBeforeStart='false',
             UserJerseyTeamId=0, OppJerseyTeamId=0, UserAbbreviation='LOC', OppAbbreviation='BAL')
    elif route == 'singles_mission.view_situations':
        data = dict(version=1, name='Opponent Challenge', inning=1, inningIsTop=True,
                    scoreCPU=0, scoreUser=0, userIsHome=False, balls=0, strikes=0, outs=0,
                    runnerOnFirst=False, runnerOnSecond=False, runnerOnThird=False)
        node(response, 'Situation', id=SITUATION_ID, data=json.dumps(data))
    elif route == 'singles_mission.view_teams':
        dd.view_team(response, team_overrides={'id': MOMENT_TEAM_ID, 'use_dh': 'true', 'jersey_team_id': 0})
    else:
        won, data = record_moment(dd, params)
        return_state = dd_moments.COMPLETE if won else 0
        node(response, 'SinglesMissionProgress', state=return_state, games_completed=int(won),
             data=json.dumps(data), result_bzyyv77=0)


def record_moment(dd, params):
    game_uuid = str(params.get('game_uuid', ''))
    outcome = params.get('game_state')
    if (str(UUID(game_uuid)) != game_uuid or outcome not in ('FINISHED', 'QUIT', 'QUIT_ON')
            or str(params.get('is_coachs_run_moment', '')).lower() not in ('1', 'true')
            or integer(params, 'game_id', -2) not in (-1, 0)):
        raise ValueError('Invalid Diamond Quest Moment result.')
    data = dd_moments.totals(params)
    win = params.get('winning_criteria_achieved')
    loss = params.get('losing_criteria_achieved')
    digest = sha256(json.dumps((outcome, data, win, loss), sort_keys=True).encode()).hexdigest()
    existing = dd.state.get('diamond_quest_moment_receipts', {}).get(game_uuid)
    if existing is not None:
        if existing['digest'] != digest:
            raise ValueError('Conflicting Diamond Quest Moment result.')
        return existing['won'], data
    saved = dd.state.get('diamond_quest')
    if (saved is None or saved['status'] != 'active' or saved['space'] != OPPONENT_SPACE
            or saved['opponent_status'] not in ('offered', 'forfeit_pending')):
        raise ValueError('Open the local Diamond Quest encounter first.')
    won = (outcome == 'FINISHED' and win == '-1' and loss == ''
           and any(row['id'] == -1 and row['value'] >= 4 and row['success'] for row in data['winning_totals'])
           and not any(row['success'] for row in data['losing_totals']))
    run = deepcopy(saved)
    if run['opponent_status'] == 'forfeit_pending':
        run.update(drop_rate_delta=run['drop_rate_delta'] + 5, opponent_status='offered')
    if won:
        run['opponent_status'] = 'won'
        run['drop_rate_delta'] += 5 if UUID(game_uuid).int % 4 == 0 else 3
    elif outcome == 'FINISHED':
        run['opponent_status'] = 'lost'
    else:
        forfeit_opponent(run)
    receipts = dict(dd.state.get('diamond_quest_moment_receipts', {}))
    receipts[game_uuid] = dict(won=won, digest=digest)
    dd.save(dict(dd.state, diamond_quest=run, diamond_quest_moment_receipts=receipts))
    return won, data


def report_receipt(state, game_uuid):
    return state.get('diamond_quest_receipts', {}).get(game_uuid)


def record_result(dd, report, digest, account_id, account_name, created_at, team_id):
    game_uuid = report['game_uuid']
    if str(UUID(game_uuid)) != game_uuid:
        raise ValueError('Invalid Diamond Quest game UUID.')
    existing = report_receipt(dd.state, game_uuid)
    if existing is not None:
        if existing['digest'] != digest:
            raise ValueError('Conflicting Diamond Quest game report.')
        return 'duplicate'
    run = deepcopy(dd.state.get('diamond_quest'))
    if run is None or not stadium_ready(run) or run['pending'] != run['space']:
        raise ValueError('Report does not match the pending Diamond Quest stadium game.')
    space = run['space']
    opponent, _, name, location = STADIUMS[space]
    teams = report['teams']
    local_side = 'home' if teams['home'] == team_id else 'away'
    cpu_side = 'away' if local_side == 'home' else 'home'
    if (teams != {local_side: team_id, cpu_side: opponent}
            or report['players'] != {local_side: account_id, cpu_side: 0}
            or report['outcome'] not in ('FINISHED', 'QUIT', 'QUIT_ON')
            or report['scheduled'] not in (1, 3)):
        raise ValueError('Report does not match the pending Diamond Quest stadium game.')
    totals = report['totals']
    won = report['outcome'] == 'FINISHED' and totals[local_side]['runs'] > totals[cpu_side]['runs']
    profile = dd.team_attrs()
    if opponent in dd.clubs:
        club = dd.clubs[opponent][0]
        name, location = club['name'], club['location']
    teams = {
        local_side: dict(id=team_id, name=profile['name'], location=profile['location'],
                         owner_id=account_id, owner_name=account_name),
        cpu_side: dict(id=opponent, name=name, location=location, owner_id=0, owner_name='CPU'),
    }
    run['pending'] = None
    if won:
        run['stadiums_defeated'].append(space)
        run['stadium_packs'][str(space)] = pack_awards(game_uuid, run['stadium_skill'], run['drop_rate_delta'])
    else:
        run.update(status='lost', treasure=False, stadium_packs={})
    receipt = dict(digest=digest, created_at=created_at, teams=teams, mode='Diamond Quest',
                   sub_mode=SUB_MODE, run_id=run['sequence'], space=space, won=won,
                   skill_level=run['stadium_skill'], skill_name=DIFFICULTIES[run['stadium_skill'] - ROOKIE_SKILL],
                   **{key: report[key] for key in ('outcome', 'scheduled', 'totals', 'line_score')})
    state = deepcopy(dd.state)
    state['diamond_quest'] = run
    state.setdefault('diamond_quest_receipts', {})[game_uuid] = receipt
    state['last_cpu_game'] = game_uuid
    receipt['xp'] = dd_progression.record_game(state, report, local_side, mode='Diamond Quest', dd=dd)
    receipt['aligned_progress'] = dd_progression.current(state)
    dd.save(state)
    return 'accepted'


def render_pack_reward(node, parent, tag, item_id, product, **attrs):
    pack = dd_economy.PACKS[product]
    row = node(parent, tag, item_id=item_id, name=pack.name, type_id=4, texture_name=pack.texture,
               stubs=0, xp=0, quantity=1, item_quantity=1, no_sell=0, **attrs)
    if tag != 'item':
        dd_economy.pack_row(node, row, item_id, {'product': product, 'no_sell': False})
    else:
        row.set('id', str(item_id))


def reward_breakdown(node, response, run):
    challenge = quest_definition(node, response, run)
    challenge.set('win_rule', 'A win lets you leave with your treasure or play on.')
    challenge.set('loss_rule', 'A loss ends the quest and forfeits your treasure.')
    goals = node(challenge, 'goals')
    keeps_rewards = run is not None and run['status'] in ('active', 'finished')
    for space in STADIUMS:
        won = keeps_rewards and space in run['stadiums_defeated']
        render_pack_reward(node, goals, 'goal', dd_economy.SHOW_PACK, dd_economy.SHOW_PACK,
                           id=space, complete=int(won))
    node(goals, 'goal', id=TREASURE_ID, name='Extract the local treasure',
         complete=int(keeps_rewards and run['treasure']),
         stubs=TREASURE_STUBS, xp=0, item_id=0)
    earned = node(challenge, 'rewards_earned')
    if run is not None and run['extraction'] is not None:
        for item, product in run['extraction']['packs']:
            render_pack_reward(node, earned, 'reward', item, product, amount=1)
        stubs = run['extraction']['stubs']
        if stubs:
            node(earned, 'reward', id=TREASURE_ID, name='Local treasure', stubs=stubs, amount=stubs,
                 xp=0, item_id=0)


def extract(dd, run):
    if run['extraction'] is not None:
        return
    if run['status'] != 'active' or run['space'] not in run['stadiums_defeated'] or run['pending'] is not None:
        raise ValueError('Win a local stadium before extracting.')
    stubs = TREASURE_STUBS if run['treasure'] else 0
    state = dict(dd.state, diamond_quest=run, packs=dict(dd.state.get('packs', {})),
                 solo_stubs=dd.state.get('solo_stubs', 0) + stubs)
    packs = []
    for space in run['stadiums_defeated']:
        for product in run['stadium_packs'][str(space)]:
            item = int(dd_economy.give_packs(state, product))
            packs.append([item, product])
    run.update(status='finished', extraction=dict(packs=packs, stubs=stubs))
    dd.save(state)


def retire(dd, saved, params):
    if integer(params, 'selected_challenge_id', QUEST_ID) != QUEST_ID:
        raise ValueError('Unknown local Diamond Quest.')
    if saved is not None and saved['status'] == 'active':
        if integer(params, 'coachs_run_id', saved['sequence']) != saved['sequence']:
            return
        end_reason = integer(params, 'end_reason', 0)
        dd.save(dict(dd.state, diamond_quest=dict(saved, status='abandoned', pending=None,
                                                 end_reason=end_reason, treasure=False, stadium_packs={})))


def reply(dd, response, route, params, node):
    method = route.split('.', 1)[1]
    saved = dd.state.get('diamond_quest')
    if method == 'view_challenges':
        challenges = node(response, 'challenges', intro_complete=1)
        clubs = {club: name for club, _, name, _ in STADIUMS.values()}
        if integer(params, 'filter_team_id', -1) in (-1, *clubs):
            quest_definition(node, challenges, saved)
        filters = node(response, 'team_filters')
        for club, name in clubs.items():
            node(filters, 'team', id=club, name=name)
        return True
    if method == 'view':
        board(node, response, saved)
        return True
    if method == 'view_rewards':
        reward_breakdown(node, response, saved)
        return True
    if method == 'restart':
        retire(dd, saved, params)
        return True
    if method == 'update_active':
        if integer(params, 'challenge_id', QUEST_ID) != QUEST_ID:
            raise ValueError('Unknown local Diamond Quest.')
        if saved is None or saved['status'] != 'active':
            start_run(dd)
        run = dd.state['diamond_quest']
        node(response, 'coachs_run', in_game_state=int(run['pending'] is not None),
             sweeper_next_space_type=TILE_TYPES.get(run['sweeper_space'], 0))
        return True
    if saved is None:
        raise ValueError('Start a local Diamond Quest first.')
    run = deepcopy(saved)
    if method == 'extract_treasure':
        extract(dd, run)
        return True
    if method == 'view_difficulties':
        difficulties(node, response, run, params)
    elif method == 'enter_stadium_game':
        if stadium_ready(run):
            run['pending'] = run['space']
        elif run['space'] not in run['stadiums_defeated']:
            raise ValueError('Select the local Diamond Quest stadium.')
    elif method == 'score_post':
        if (run['space'] == OPPONENT_SPACE and run['opponent_status'] == 'offered'
                and run['status'] == 'active' and not params.get('enable_debug')):
            forfeit_opponent(run, tentative=True)
    elif method == 'stadium_defeated':
        if run['space'] not in run['stadiums_defeated']:
            raise ValueError('A verified stadium win is required.')
    elif method == 'sweeper_defeated':
        if not run['sweeper_defeated']:
            raise ValueError('A verified sweeper win is required.')
    elif run['status'] != 'active' or run['pending'] is not None:
        raise ValueError('This Diamond Quest board is waiting for a game or has ended.')
    elif method == 'roll_dice':
        roll(run)
        node(response, 'coachs_run', remaining_moves=run['remaining_moves'])
    elif method == 'move':
        move(run, params)
    elif method == 'move_sweeper':
        move_sweeper(run, params)
    elif method in ('restart_sweeper_cooldown', 'deduct_peanuts'):
        sweeper_action(run, method, params)
    elif method == 'grant_peanuts':
        grant_peanuts(run, integer(params, 'peanut_amount', -1))
    elif method == 'grant_mystery':
        if run['space'] != MYSTERY_SPACE:
            raise ValueError('No local mystery on this space.')
        grant_peanuts(run, MYSTERY_PEANUT_AMOUNT)
        node(node(response, 'coachs_run'), 'mystery', type=2, peanut_gain=MYSTERY_PEANUT_AMOUNT)
    elif method == 'grant_treasure':
        if integer(params, 'treasure_id', -1) != TREASURE_ID or not run['treasure']:
            raise ValueError('No matching local Diamond Quest treasure.')
    elif method == 'grant_perk':
        if integer(params, 'perk_id', -1) != PERK_ID or not run['perk']:
            raise ValueError('No matching local Diamond Quest perk.')
    elif method == 'give_yip':
        if integer(params, 'yip_id', -1) != YIP_ID or not (run['yip'] or run['yip_expired']):
            raise ValueError('No matching local Diamond Quest yip.')
    elif method == 'view_concessions':
        concessions(node, response, run)
    elif method == 'purchase':
        purchase(run, params)
    else:
        return False
    if run != saved:
        dd.save(dict(dd.state, diamond_quest=run))
    return True
