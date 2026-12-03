"""One local Showdown draft and one playable pitching node."""

import json
import uuid
from copy import deepcopy

from dd_showdown_derby import DERBY_RAID
import dd_showdown_derby as derby
import dd_showdown_local as local

from dd_moments import OPPONENT, criteria, options


RAID_ID = 26501
MOMENT_ID = 26502
FINAL_PANEL_ID = 26503
NAME = 'Local Showdown'
MOMENT_NAME = 'Close the Game'
DESCRIPTION = 'Draft a starter, then strike out the final batter.'
REWARD = 100


def same_team(value, run):
    return str(value).replace('-', '').lower() == run['id'].replace('-', '')


def cards_for(dd):
    cards = {item: card for _, pool, _ in dd.clubs.values() for item, card in pool.items()}
    cards.update(dd.cards)
    return cards


def ready(run):
    return run and run['paid'] and run['pick'] is not None


def requested_missions(params):
    value = params.get('moment_ids', '')
    return {str(item) for item in value} if isinstance(value, list) else set(str(value).split(','))


def scoped(route, params, run):
    if route == 'singles_mission.view_missions_by_ids':
        return bool(requested_missions(params) & {str(MOMENT_ID), str(FINAL_PANEL_ID)})
    if route in ('singles_mission.view_situations', 'arena_tutorial.singles_mission.view_situations'):
        active = bool(run and (run['pending'] or (route.startswith('arena_tutorial.')
                      and ready(run) and run['result'] is None)))
        return (str(params.get('situation_ids')) == str(MOMENT_ID)
                or active and 'situation_ids' not in params)
    return route == 'singles_mission.view_teams' and (
        'raid_team_id' in params or bool(run and run['pending']))


def handles(route, params, state, run):
    return (derby.scope(route, params, state) or scoped(route, params, run)
            or local.select_raid(state, route, params) is not None
            or (route == 'singles_mission.view_missions_by_ids'
                and bool(requested_missions(params) & local.BY_MOMENT.keys())))


def progress(node, parent, run, account_id):
    state = (3 if run['result'] else 4) if run and run['result'] is not None else 2 if ready(run) else int(bool(run))
    section = node(parent, 'RaidProgress', State=state, TeamId=run['id'] if run else '',
                   PlayerIds=account_id if run else '', EquippedPerks='')
    node(section, 'items')
    data = node(section, 'Data')
    node(data, 'Node', MomentId=MOMENT_ID,
         State=int(run['result']) if run and run['result'] is not None else 3 if ready(run) else 4)
    node(data, 'Node', MomentId=FINAL_PANEL_ID, State=4)
    return section


def contents(node, response, run, account_id):
    available = node(response, 'AvailableRaids')
    active = node(response, 'InProgressRaids')
    raid = node(active if ready(run) else available, 'Raid', Id=RAID_ID, Name=NAME,
                Description=DESCRIPTION, CoverTexture='SHOWDOWN_STARTER', Timed='false',
                TimeText='', IsCoop='false', EntryPrice=0, DraftData='{}')
    # The finish panel searches backward for a type-4 node before looking up its mission.
    for kind, stubs in ((1, REWARD), (4, 0)):
        battle = node(raid, 'Node', type=kind, fail='true')
        rewards = node(battle, 'Rewards', stubs=stubs, xp=0, item_quantity=0)
        node(rewards, 'PlayerItems')
        node(rewards, 'RaidItems')
    if ready(run):
        progress(node, raid, run, account_id)


def definition(node, response, team_id, requested):
    parent = node(response, 'SinglesMissionSet')
    for order, identifier in enumerate((MOMENT_ID, FINAL_PANEL_ID)):
        if str(identifier) not in requested:
            continue
        panel = identifier == FINAL_PANEL_ID
        node(parent, 'SinglesMission', Id=identifier, GroupId=RAID_ID, SetsId=RAID_ID,
             Name='Final Showdown' if panel else MOMENT_NAME,
             Description='Final panel for the local draft.' if panel else 'Strike out the batter with two outs and two strikes.',
             Large_Texture='BKG_SHOWDOWN_BOSS' if panel else 'BKG_SHOWDOWN',
             Order=order, StartDate=0, EndDate=0, Timed='false', Repeatable='false', RewardsXp=0,
             RewardsStubs=0 if panel else REWARD, RewardsItem=0, NumGames=1,
             UnlockCriteriaInitialState=4 if panel else 2, UnlockCriteriaType=0, UnlockCriteriaDesc='',
             UnlockCriteriaDetail='{}', WinningCriteriaType=0, WinningCriteriaDetail=criteria('K'),
             LosingCriteriaType=0, LosingCriteriaDetail=criteria('RUNS'),
             PerGameOptions=options(team_id, team_type='user_dd_team', situation_id=MOMENT_ID),
             UserJerseyTeamId=OPPONENT, OppJerseyTeamId=OPPONENT, UserAbbreviation='LOC', OppAbbreviation='BAL')


def save(dd, state, earned=0):
    dd.save(dict(dd.state, showdown=state, showdown_active=RAID_ID,
                 solo_stubs=dd.state.get('solo_stubs', 0) + earned))


def create(dd):
    squad = deepcopy(dd.state['squad'])
    occupied = set(squad['bench'] + squad['starters'] + squad['relief']) | {item for item, _ in squad['lineup']}
    cards = cards_for(dd)
    taken_players = {cards[item].player_id for item in occupied}
    offers = []
    available = (card for card in cards.values() if card.starter)
    for card in sorted(available, key=lambda card: (-card.rank, card.item)):
        if card.player_id not in taken_players:
            offers.append(card.item)
            taken_players.add(card.player_id)
        if len(offers) == 4:
            break
    if len(offers) != 4:
        raise ValueError('The local roster lacks four draft starters.')
    return dict(id=str(uuid.uuid4()), squad=squad, offers=offers, paid=False,
                pick=None, pending=False, result=None)


def draft_offers(dd, node, response, offers):
    node(response, 'draft_state', round=1, max_round=1, is_first_draft=int(bool(offers)))
    rows = node(response, 'arena_cards', count=len(offers), total=len(offers))
    rewards = node(response, 'rewards')
    cards = cards_for(dd)
    for item in offers:
        card = cards[item]
        face = dict(card.fields(), new_position=0, pick0=0, pick1=0, captained=0,
                    marketplace_best_buy=0, quick_sell_value=0, **card.lineup_text(0))
        node(rows, 'arena_card', **face)
        node(rewards, 'card', **face)


def settle(dd, state, run, params, report, account_id):
    if (int(params.get('raid_id', -1)) != RAID_ID or int(params.get('node_index', -1)) != 0
            or int(params.get('player_id', -1)) != account_id):
        raise ValueError('Result does not match this local Showdown node.')
    identifier = str(params.get('team_id', '')).replace('-', '').lower()
    receipts = state.get('receipts', {})
    if identifier in receipts:
        return
    if not ready(run) or not run['pending'] or not same_team(params.get('team_id'), run):
        raise ValueError('Start the drafted Showdown node before posting its result.')
    flag = params.get('raid_success')
    if type(flag) not in (bool, int, str) or flag not in (0, 1, '0', '1', 'true', 'false'):
        raise ValueError('Invalid Showdown node result.')
    won = flag in (1, '1', 'true')
    if report is False:
        raise ValueError('Unreadable Showdown game report.')
    if report is not None and (report['outcome'] not in ('FINISHED', 'QUIT', 'QUIT_ON')
                               or won and report['outcome'] != 'FINISHED'):
        raise ValueError('Showdown report outcome disagrees with the posted result.')
    award = won and not state.get('claimed')
    run.update(pending=False, result=won)
    receipt = dict(won=won, awarded=award)
    if report is not None:
        receipt['game_uuid'] = report['game_uuid']
    state['receipts'] = {**receipts, identifier: receipt}
    state['claimed'] = bool(state.get('claimed') or award)
    save(dd, state, REWARD if award else 0)


def reply(dd, response, route, params, node, team_id, account_id, report=None):
    if route == 'singles_mission.view_missions_by_ids':
        requested = requested_missions(params)
        if requested & local.BY_MOMENT.keys():
            if requested & {str(MOMENT_ID), str(FINAL_PANEL_ID)}:
                definition(node, response, team_id, requested)
            if requested & set(map(str, derby.MOMENTS)):
                derby.definition(node, response, team_id, params)
            sections = response.findall('SinglesMissionSet')
            parent = sections[0] if sections else node(response, 'SinglesMissionSet')
            for extra in sections[1:]:
                parent.extend(extra)
                response.remove(extra)
            local.definitions(node, parent, team_id, requested)
            return True
    local_raid = local.select_raid(dd.state, route, params)
    if local_raid is not None:
        return local.reply(dd, response, route, params, node, account_id, report, local_raid)
    if route != 'raids.enter' and derby.scope(route, params, dd.state):
        return derby.reply(dd, response, route, params, node, team_id, account_id, report)
    state = deepcopy(dd.state.get('showdown', {}))
    run = state.get('run')
    if route == 'singles_mission.view_missions_by_ids':
        requested = requested_missions(params)
        if not requested & {str(MOMENT_ID), str(FINAL_PANEL_ID)}:
            return False
        definition(node, response, team_id, requested)
        return True
    if route.endswith('.view_situations'):
        if not ready(run) or str(params.get('situation_ids', MOMENT_ID)) != str(MOMENT_ID):
            return False
        situation = dict(version=1, name=MOMENT_NAME, inning=9, inningIsTop=True, scoreCPU=0,
                         scoreUser=1, userIsHome=True, balls=0, strikes=2, outs=2, runnerOnFirst=False,
                         runnerOnSecond=False, runnerOnThird=False)
        node(response, 'Situation', id=MOMENT_ID, data=json.dumps(situation))
        return True
    if route == 'raids.enter':
        contents(node, response, run, account_id)
        derby.cover(node, response, dd.state.get('showdown_derby', {}), account_id,
                    first=str(params.get('raid_id')) == str(DERBY_RAID))
        local.covers(dd, node, response, dd.state, account_id, dd.showdown_cover_names)
    elif route == 'raids.create_team':
        if int(params.get('raid_id', -1)) != RAID_ID:
            raise ValueError('Unknown local Showdown.')
        if run is None or run['result'] is False:
            run = state['run'] = create(dd)
            save(dd, state)
        node(response, 'TeamId').text = run['id']
    elif route == 'raids.update_progress':
        settle(dd, state, run, params, report, account_id)
        node(node(response, 'NodeRewards'), 'PlayerItems')
        progress(node, response, run, account_id)
    elif route == 'raids.start_node' and (not params or 'team_id' not in params):
        return False
    elif route == 'raids.get_progress':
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
            if int(params.get('raid_id', RAID_ID)) != RAID_ID:
                raise ValueError('Entry fee does not match the local Showdown.')
            if not run['paid']:
                run['paid'] = True
                save(dd, state)
            node(response, 'StateId').text = '1'
        elif route == 'raids.get_picks':
            offers = run['offers'] if run['paid'] and not ready(run) else ()
            draft_offers(dd, node, response, offers)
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
                         team_overrides=dict(use_dh='true', jersey_team_id=OPPONENT))
        elif route == 'raids.view_lineup':
            dd.lineup(response, squad_override=run['squad'], cards_override=cards_for(dd))
        elif route == 'raids.start_node':
            if not ready(run) or int(params.get('node_index', -1)) != 0 or run['result'] is not None:
                raise ValueError('Select the first drafted Showdown node.')
            if not run['pending']:
                run['pending'] = True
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
