"""The two recorded Home Run Derby Showdown nodes and their local draft rules."""

import json
import uuid
from copy import deepcopy
from dataclasses import replace

import dd_economy as economy
import dd_programs as programs
from dd_moments import options
from dd_programs_015 import DERBY_CARDS, DERBY_RAID


NAME = 'Home Run Derby 2026'
DESCRIPTION = 'Defeat Ramone Russell in the Final Showdown to earn progress in the 2026 Home Run Derby program!'
SUBTITLE = 'Face Off Against Final Boss Ramone'
ENTRY = 100
MOMENTS = (26505, 26506)
PAYOUTS = (100, 200)
BOSSES = ('Mini Boss', 'Final Boss')
CLUBS = (24, 2)
UPGRADES = (
    ('2026 Home Run Derby Hitter', 'CPACK_HRD2026', 4),
    ('Diamond Perk', 'PERK_4TIER_PURPLE', 4),
)
PROVENANCE = 'local draft, encounter details and perk; recorded fee and payouts'


def ready(run):
    return bool(run and run['paid'] and run['pick'] is not None)


def same_team(value, run):
    return bool(run and str(value).replace('-', '').lower() == run['id'].replace('-', ''))


def scope(route, params, state):
    run = state.get('showdown_derby', {}).get('run')
    stock_run = state.get('showdown', {}).get('run')
    if str(params.get('raid_id')) == str(DERBY_RAID):
        return True
    if route.endswith('.view_missions_by_ids'):
        raw = params.get('moment_ids', '')
        values = raw if isinstance(raw, list) else str(raw).split(',')
        return bool(set(map(str, values)) & set(map(str, MOMENTS)))
    if route.endswith('.view_situations'):
        raw = str(params.get('situation_ids', ''))
        return raw in set(map(str, MOMENTS)) or (not raw and ready(run) and run['pending'] is not None)
    identifier = params.get('raid_team_id', params.get('team_id'))
    if identifier:
        return same_team(identifier, run)
    return (state.get('showdown_active') == DERBY_RAID and not (stock_run or {}).get('pending')
            and route.startswith('raids.') and route not in ('raids.enter', 'raids.create_team'))


def progress(node, parent, run, account_id):
    if not run:
        status, states = 0, (4, 4)
    elif run['lost']:
        status, states = 4, tuple(1 if index < run['next'] else 0 if index == run['next'] else 4
                                  for index in range(2))
    elif run['next'] == 2:
        status, states = 3, (1, 1)
    elif ready(run):
        status, states = 2, (3, 4) if run['next'] == 0 else (1, 3)
    else:
        status, states = 1, (4, 4)
    section = node(parent, 'RaidProgress', State=status, TeamId=run['id'] if run else '',
                   PlayerIds=account_id if run else '', EquippedPerks='',
                   provenance=PROVENANCE)
    node(section, 'items')
    data = node(section, 'Data')
    for identifier, state in zip(MOMENTS, states):
        node(data, 'Node', MomentId=identifier, State=state)
    return section


def cover(node, response, state, account_id, *, first=False):
    run = state.get('run')
    parent = response.find('InProgressRaids' if ready(run) and not run['lost'] and run['next'] < 2
                           else 'AvailableRaids')
    raid = node(parent, 'Raid', Id=DERBY_RAID, Name=NAME, Subtitle=SUBTITLE,
                Description=DESCRIPTION, CoverTexture='SHOWDOWN_HRD', Timed='false',
                TimeText='', IsCoop='false', EntryPrice=ENTRY, DraftData='{}', provenance=PROVENANCE)
    if first:
        parent.remove(raid)
        parent.insert(0, raid)
    for index, payout in enumerate(PAYOUTS):
        battle = node(raid, 'Node', type=(3, 4)[index], fail='true', MomentId=MOMENTS[index],
                      Name=BOSSES[index], name=BOSSES[index])
        rewards = node(battle, 'Rewards', stubs=payout, xp=0, item_quantity=2 if index == 0 else 0)
        node(rewards, 'PlayerItems')
        perks = node(rewards, 'RaidItems')
        if index == 0:
            for name, texture, rarity in UPGRADES:
                node(perks, 'item', id=programs.local_id('raid-upgrade', name), quantity=1,
                     name=name, texture_name=texture, rarity_id=rarity, type_id=4)
    if ready(run) and not run['lost'] and run['next'] < 2:
        progress(node, raid, run, account_id)


def battle_options(team_id, index):
    data = json.loads(options(team_id, team_type='user_dd_team', situation_id=MOMENTS[index]))
    game = data['OptionsList'][0]
    club = CLUBS[index]
    game['OpponentTeamData']['TeamId'] = club
    game['GameplaySetupData'].update(Stadium=str(club), HittingDifficulty='1')
    game['DurationData']['Value'] = (6, 10)[index]
    return json.dumps(data)


def definition(node, response, team_id, params):
    raw = params.get('moment_ids', '')
    requested = set(map(str, raw)) if isinstance(raw, list) else set(str(raw).split(','))
    parent = node(response, 'SinglesMissionSet')
    criteria = json.dumps(dict(stat_binder=0, stat_conditions=[
        dict(mode='batting', field='RUNS', condition='>=', value=2, id=-1,
             pre='Score ', post=' runs', post_singular=' run'),
    ]))
    for index, identifier in enumerate(MOMENTS):
        if str(identifier) not in requested:
            continue
        node(parent, 'SinglesMission', Id=identifier, GroupId=DERBY_RAID, SetsId=DERBY_RAID,
             Name=BOSSES[index], Description=DESCRIPTION if index else 'Defeat the Mini Boss.',
             Large_Texture='BKG_SHOWDOWN_BOSS', Order=index, StartDate=0, EndDate=0,
             Timed='false', Repeatable='false', RewardsXp=0, RewardsStubs=PAYOUTS[index], RewardsItem=0,
             NumGames=1, UnlockCriteriaInitialState=2 if index == 0 else 4, UnlockCriteriaType=0,
             UnlockCriteriaDesc='', UnlockCriteriaDetail='{}', WinningCriteriaType=0,
             WinningCriteriaDetail=criteria, LosingCriteriaType=0, LosingCriteriaDetail='{}',
             PerGameOptions=battle_options(team_id, index), UserJerseyTeamId=0,
             OppJerseyTeamId=CLUBS[index], UserAbbreviation='LOC', OppAbbreviation='CPU', provenance=PROVENANCE)


def cards_for(dd):
    from dd_showdown import cards_for as roster
    return roster(dd)


def create(dd):
    from dd_showdown import create as draft
    run = draft(dd)
    run.update(next=0, pending=None, lost=False)
    del run['result']
    return run


def save(dd, state, *, stubs=0, complete=False, receipt=''):
    updated = dict(dd.state, showdown_derby=state, showdown_active=DERBY_RAID,
                   solo_stubs=dd.state.get('solo_stubs', 0) + stubs)
    if complete:
        programs.backfill_program_aggregates(dd, updated)
        programs.credit(dd, updated, programs.PROGRAMS[programs.HOME_RUN_DERBY], receipt, {'derby-final': 1})
    dd.save(updated)


def apply_hitter(dd, run):
    cards = cards_for(dd)
    lineup = run['squad']['lineup']
    lineup_ids = {identifier for identifier, _ in lineup}
    squad = run['squad']
    occupied = {cards[item].player_id for item in (*lineup_ids, *squad['bench'], *squad['starters'], *squad['relief'])}
    for name, ovr, club in DERBY_CARDS:
        reward = programs.card(name, '2026 Home Run Derby', ovr, recorded_club=club)
        identifier = programs.resolve(dd, reward.value)
        card = cards.get(identifier)
        if card is None or card.player_id in occupied:
            continue
        slot = next((index for index, (_, position) in enumerate(lineup) if position == card.position), None)
        if slot is not None:
            lineup[slot] = (identifier, card.position)
            return


def settle(dd, state, run, params, report, account_id):
    index = int(params.get('node_index', -1))
    team = str(params.get('team_id', '')).replace('-', '').lower()
    identifier = f'{team}:{index}'
    if (index not in (0, 1) or int(params.get('raid_id', -1)) != DERBY_RAID
            or int(params.get('player_id', -1)) != account_id):
        raise ValueError('Result does not match the Home Run Derby Showdown node.')
    flag = params.get('raid_success')
    if type(flag) not in (bool, int, str) or flag not in (0, 1, '0', '1', 'true', 'false'):
        raise ValueError('Invalid Showdown node result.')
    won = flag in (1, '1', 'true')
    if report is False or (report is not None and (report['outcome'] not in ('FINISHED', 'QUIT', 'QUIT_ON')
                                                  or won and report['outcome'] != 'FINISHED')):
        raise ValueError('Showdown report outcome disagrees with the posted result.')
    receipts = state.setdefault('receipts', {})
    if identifier in receipts:
        if receipts[identifier] != won:
            raise ValueError('Conflicting Showdown node result.')
        return
    if not same_team(team, run) or not ready(run) or run['pending'] != index:
        raise ValueError('Start the drafted Showdown node before posting its result.')
    receipts[identifier] = won
    run.update(pending=None, lost=not won, next=index + int(won))
    tiers = state.setdefault('paid_nodes', [])
    award = won and index not in tiers
    if award:
        tiers.append(index)
    if won and index == 0:
        apply_hitter(dd, run)
    save(dd, state, stubs=PAYOUTS[index] if award else 0,
         complete=won and index == 1, receipt=f'derby-{identifier}')


def boss_roster(dd, response, club):
    run = dd.state.get('showdown_derby', {}).get('run')
    if not run or run['pending'] != 1 or club != CLUBS[1]:
        return False
    _, cards, squad = dd.clubs[club]
    starter = squad['starters'][0]
    boss = replace(cards[starter], first='Ramone', last='Russell')
    profile = bytearray(boss.profile)
    # Stock opponent appearance and pitching attributes are the local proxy.
    profile[34:38] = b'\x00' * 4
    boss = replace(boss, profile=bytes(profile))
    dd.view_team(response, club, cards_override={**cards, starter: boss})
    return True


def reply(dd, response, route, params, node, team_id, account_id, report=None):
    state = deepcopy(dd.state.get('showdown_derby', {}))
    run = state.get('run')
    if route.endswith('.view_missions_by_ids'):
        definition(node, response, team_id, params)
    elif route.endswith('.view_situations'):
        if not ready(run):
            return False
        index = min(run['next'], 1)
        requested = params.get('situation_ids')
        if requested and str(requested) not in set(map(str, MOMENTS)):
            return False
        if requested:
            index = MOMENTS.index(int(requested))
        situation = dict(version=1, name=BOSSES[index], inning=1, inningIsTop=False,
                         scoreCPU=1, scoreUser=0, userIsHome=True, balls=0, strikes=0, outs=0,
                         runnerOnFirst=False, runnerOnSecond=False, runnerOnThird=False)
        node(response, 'Situation', id=MOMENTS[index], data=json.dumps(situation))
    elif route == 'raids.create_team':
        if not run or run['lost'] or run['next'] == 2:
            run = state['run'] = create(dd)
            save(dd, state)
        node(response, 'TeamId').text = run['id']
    elif route == 'raids.get_progress':
        progress(node, response, run, account_id)
    elif route == 'raids.update_progress':
        settle(dd, state, run, params, report, account_id)
        rewards = node(response, 'NodeRewards')
        node(rewards, 'PlayerItems')
        node(rewards, 'RaidItems')
        progress(node, response, run, account_id)
    elif route == 'raids.check_for_draft':
        node(response, 'raid', needs_draft=int(bool(run and run['paid'] and not ready(run))))
    else:
        if run is None:
            return False
        identifier = params.get('raid_team_id', params.get('team_id', run['id']))
        if not same_team(identifier, run):
            return False
        if route == 'raids.join_team':
            node(response, 'TeamId').text = run['id']
            progress(node, response, run, account_id)
        elif route == 'raids.pay_entry_fees':
            if not run['paid']:
                if economy.wallet(dd.state) < ENTRY:
                    raise ValueError('Not enough Stubs for the Home Run Derby Showdown.')
                run['paid'] = True
                save(dd, state, stubs=-ENTRY)
            node(response, 'StateId').text = '1'
        elif route == 'raids.get_picks':
            offers = run['offers'] if run['paid'] and not ready(run) else ()
            node(response, 'draft_state', round=1, max_round=1, is_first_draft=int(bool(offers)))
            rows = node(response, 'arena_cards', count=len(offers), total=len(offers))
            rewards = node(response, 'rewards')
            roster = cards_for(dd)
            for item in offers:
                card = roster[item]
                face = dict(card.fields(), new_position=0, pick0=0, pick1=0, captained=0,
                            marketplace_best_buy=0, **card.lineup_text(0))
                node(rows, 'arena_card', **face)
                node(rewards, 'card', **face)
        elif route == 'raids.pick_card':
            item = int(params.get('item_mlb_player_id', 0))
            accepted = run['paid'] and item in run['offers'] and run['pick'] in (None, item)
            if accepted and run['pick'] is None:
                run['pick'] = item
                run['squad']['starters'][0] = item
                save(dd, state)
            node(response, 'raid', pick_accepted=int(accepted))
        elif route in ('raids.view_team', 'singles_mission.view_teams'):
            if not ready(run):
                return False
            dd.view_team(response, squad_override=run['squad'], cards_override=cards_for(dd),
                         team_overrides=dict(use_dh='true', jersey_team_id=0))
        elif route == 'raids.view_lineup':
            dd.lineup(response, squad_override=run['squad'], cards_override=cards_for(dd))
        elif route == 'raids.start_node':
            index = int(params.get('node_index', -1))
            if not ready(run) or run['lost'] or index != run['next'] or index not in (0, 1):
                raise ValueError('Select the next drafted Home Run Derby Showdown node.')
            if run['pending'] is None:
                run['pending'] = index
                save(dd, state)
            node(response, 'raid', started=1)
        elif route == 'raids.abandon':
            state['run'] = None
            save(dd, state)
            node(response, 'raid', abandoned=1)
        elif route == 'raids.captain_info':
            node(response, 'captain', active=0, enabled=0)
        elif route not in ('raids.generate_lineup', 'raids.rarity_counts'):
            return False
    return True
