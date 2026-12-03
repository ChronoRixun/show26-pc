"""Original local Showdown boards using the existing roster and raid protocol."""

import json
from io import BytesIO
from textwrap import wrap
from copy import deepcopy
from dataclasses import dataclass

import dd_economy as economy
import dd_progression as progression
from dd_moments import options
from dd_showdown_derby import ready, same_team


PROVENANCE = 'Original local scenarios and rewards'
HITTER_LOAN = dict(id=1, type_id=4, rarity_id=4, quantity=1,
                   name='Diamond Live Series Hitter Loan', short_description='Diamond Live Series Hitter Loan')
FIELDS = {
    'H': ('Collect', 'hit', 'hits'),
    'HR': ('Hit', 'home run', 'home runs'),
    'K': ('Strike out', 'batter', 'batters'),
    'RBI': ('Drive in', 'run', 'runs'),
    'RUNS': ('Score', 'run', 'runs'),
    'TB': ('Collect', 'total base', 'total bases'),
    'XBH': ('Collect', 'extra-base hit', 'extra-base hits'),
}


@dataclass(frozen=True)
class Battle:
    name: str
    club: int
    field: str
    goal: int
    outs: int
    runners: tuple[int, ...]
    inning: int
    start_outs: int = 0
    gap: int = 1

    @property
    def pitching(self):
        return self.field == 'K'

    @property
    def description(self):
        verb, singular, plural = FIELDS[self.field]
        goal = f'{verb} {self.goal} {singular if self.goal == 1 else plural}'
        outs = f'{self.outs} {"out" if self.outs == 1 else "outs"}'
        limit = ' without allowing a run' if self.pitching else ''
        return f'{goal} before {outs}{limit}.'


@dataclass(frozen=True)
class Raid:
    id: int
    name: str
    theme: str
    battles: tuple[Battle, ...]
    fee: int = 100
    final_pack: int = economy.BALLIN
    optional_minis: bool = False

    def moment(self, index):
        return self.id + 1 + index

    def final(self, index):
        return index == len(self.battles) - 1

    def stops_on_loss(self, index):
        return self.final(index) or not self.optional_minis

    def reward(self, index):
        if self.final(index):
            return 200, 500, self.final_pack
        return 50 + 25 * min(index, 4), 100 + 50 * index, economy.SHOW_PACK


RAIDS = (
    Raid(29500, 'Harbor Lights', 'Hold a lead at the harbor, then bring the tying runner home.', (
        Battle('Mooring Line', 13, 'K', 1, 1, (3,), 8, 2),
        Battle('Last Light at the Pier', 13, 'RUNS', 2, 6, (2,), 9),
    ), fee=0, final_pack=economy.SHOW_PACK),
    Raid(29520, 'Warning Track Relay', 'Keep the relay moving with extra-base contact and a late scoring push.', (
        Battle('Down the Chalk', 14, 'TB', 3, 5, (), 5),
        Battle('Carom off the Wall', 10, 'XBH', 1, 3, (), 7),
        Battle('Bring the Relay Home', 28, 'RUNS', 3, 8, (1,), 8, gap=2),
    )),
    Raid(29540, 'Switchyard Series', 'Change jobs at every stop, from run production to protecting a lead.', (
        Battle('First Track', 6, 'RBI', 1, 3, (3,), 4),
        Battle('Red Signal', 8, 'K', 2, 3, (), 6),
        Battle('Railcar Rattle', 5, 'H', 2, 4, (), 7),
        Battle('Last Train Through', 7, 'TB', 6, 7, (), 8),
    )),
    Raid(29560, 'High Desert Circuit', 'Work through four desert stops before one last power test.', (
        Battle('Canyon Road', 25, 'H', 2, 5, (), 3),
        Battle('Long Shadows', 26, 'TB', 4, 5, (), 5),
        Battle('Dust at Third', 14, 'RBI', 2, 5, (1, 3), 6),
        Battle('Mesa Wind', 25, 'K', 2, 3, (2,), 8),
        Battle('The Rim', 26, 'HR', 2, 10, (), 8),
    ), final_pack=economy.HEADLINERS),
    Raid(29580, 'Crosswind Classic', 'Alternate between contact, power and tense innings on the mound.', (
        Battle('First Gust', 20, 'H', 1, 2, (), 4),
        Battle('Caught in the Breeze', 22, 'K', 1, 2, (1,), 7, 1),
        Battle('Over the Pennant', 9, 'XBH', 2, 6, (), 5),
        Battle('A Flag at Half Staff', 7, 'RBI', 2, 4, (2, 3), 7),
        Battle('Into the Wind', 6, 'K', 2, 3, (3,), 8),
        Battle('The Wind Turns', 20, 'RUNS', 4, 9, (2,), 7, gap=3),
    )),
    Raid(29600, 'Night Shift', 'Finish the late shift with two strikeouts in a one-run game.', (
        Battle('Clock In', 16, 'H', 2, 4, (), 3),
        Battle('Switch on the Lights', 19, 'RBI', 2, 5, (1, 2), 5),
        Battle('After the Crowd', 23, 'K', 1, 2, (2,), 7, 1),
        Battle('Midnight Double', 17, 'XBH', 1, 3, (1,), 7),
        Battle('The Empty Stands', 18, 'TB', 5, 6, (), 8),
        Battle('One More Ticket', 15, 'RUNS', 3, 7, (1,), 7, gap=2),
        Battle('Lock the Gates', 17, 'K', 2, 3, (2, 3), 9),
    ), final_pack=economy.HEADLINERS),
    Raid(29620, 'County Line Marathon', 'Make seven short stops before a longer comeback at the county line.', (
        Battle('County Marker', 21, 'H', 2, 4, (), 2),
        Battle('Old Water Tower', 15, 'RBI', 1, 2, (3,), 3),
        Battle('Under the Bridge', 24, 'K', 1, 2, (2,), 6, 1),
        Battle('County Fair', 19, 'TB', 4, 5, (), 4),
        Battle('Past the Orchard', 18, 'XBH', 2, 6, (), 5),
        Battle('Field on the Hill', 23, 'HR', 1, 6, (), 6),
        Battle('One-Lane Road', 22, 'K', 2, 3, (1, 2), 8),
        Battle('Across the County Line', 21, 'RUNS', 5, 12, (1, 2), 6, gap=4),
    ), final_pack=economy.HEADLINERS),
    Raid(29640, 'Rally Workshop', 'Keep playing after a failed mini boss. Only wins pay, and the final decides the run.', (
        Battle('Dry Swing', 12, 'H', 1, 2, (), 4),
        Battle('Two-Rung Ladder', 11, 'RBI', 2, 5, (2, 3), 6),
        Battle('The Contact Drill', 13, 'TB', 4, 5, (), 7),
        Battle('Put It Together', 12, 'RUNS', 3, 8, (2,), 8, gap=2),
    ), optional_minis=True),
    Raid(29660, 'Late Ferry', 'Protect an early departure and finish the last leg with a power swing.', (
        Battle('Boarding Call', 16, 'K', 1, 2, (1,), 5, 1),
        Battle('Across the Channel', 3, 'H', 3, 6, (), 6),
        Battle('Trailing Wake', 4, 'TB', 5, 6, (), 7),
        Battle('Waiting at the Slip', 1, 'RBI', 3, 6, (1, 2), 7),
        Battle('The Last Crossing', 0, 'HR', 1, 4, (), 9),
    )),
    Raid(29680, 'Sunday Split', 'Break open the first game, then keep a narrow lead in the nightcap.', (
        Battle('First Game Traffic', 2, 'RBI', 2, 4, (2, 3), 6),
        Battle('Between Games', 4, 'XBH', 1, 4, (), 7),
        Battle('Nightcap Lockdown', 1, 'K', 2, 3, (1, 3), 9),
    )),
)
BY_ID = {str(raid.id): raid for raid in RAIDS}
BY_MOMENT = {str(raid.moment(index)): (raid, index)
             for raid in RAIDS for index in range(len(raid.battles))}


def cover_textures():
    """Create original title tiles for the picker, which draws names from the cover image."""
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        return ()
    title = ImageFont.load_default(size=43)
    label = ImageFont.load_default(size=26)
    textures = []
    accents = ('#60e4ce', '#f8bc70', '#a7b8ff', '#f49791', '#bedf86')
    for index, raid in enumerate(RAIDS):
        name = f'local_showdown_{raid.id}'
        picture = Image.new('RGB', (512, 512), '#121c2d')
        draw = ImageDraw.Draw(picture)
        accent = accents[index % len(accents)]
        draw.rectangle((24, 24, 488, 488), outline=accent, width=4)
        draw.text((256, 72), 'LOCAL SHOWDOWN', font=label, fill=accent, anchor='mm')
        draw.multiline_text((256, 260), '\n'.join(wrap(raid.name.upper(), width=15)), font=title,
                            fill='white', anchor='mm', align='center', spacing=12)
        buffer = BytesIO()
        picture.save(buffer, format='WEBP', lossless=True)
        # Card-art download IDs occupy the lower 30 bits.
        textures.append((name, 0x40000000 + raid.id, buffer.getvalue()))
    return textures


def run_for(state, raid):
    return state.get('showdown_local', {}).get(str(raid.id), {}).get('run')


def active_raid(state):
    return BY_ID.get(str(state.get('showdown_active')))


def active_battle(state):
    raid = active_raid(state)
    run = run_for(state, raid) if raid else None
    return raid.battles[run['pending']] if run and run['pending'] is not None else None


def values(params, field):
    raw = params.get(field, '')
    return set(map(str, raw if isinstance(raw, list) else str(raw).split(',')))


def select_raid(state, route, params):
    if route in ('raids.enter', 'singles_mission.view_missions_by_ids'):
        return None
    if route.endswith('.view_situations'):
        if params.get('situation_ids'):
            requested = values(params, 'situation_ids')
            return next((raid for identifier, (raid, _) in BY_MOMENT.items()
                         if identifier in requested), None)
        raid = active_raid(state)
        run = run_for(state, raid) if raid else None
        if ready(run) and (run['pending'] is not None
                           or route.startswith('arena_tutorial.') and status(raid, run) == 2):
            return raid
        return None
    if not (route.startswith('raids.') or route == 'singles_mission.view_teams'):
        return None
    if 'raid_id' in params:
        return BY_ID.get(str(params['raid_id']))
    team = params.get('raid_team_id', params.get('team_id'))
    if team:
        return next((raid for raid in RAIDS if same_team(team, run_for(state, raid))), None)
    if (route == 'singles_mission.view_teams' and not active_battle(state)
            or route in ('raids.start_node', 'raids.create_team')):
        return None
    return active_raid(state)


def status(raid, run):
    if run is None:
        return 0
    results = run['results']
    if results and not results[-1] and raid.stops_on_loss(len(results) - 1):
        return 4
    if len(results) == len(raid.battles):
        return 3
    return 2 if ready(run) else 1


def progress(node, response, raid, run, account_id):
    state = status(raid, run)
    section = node(response, 'RaidProgress', State=state, TeamId=run['id'] if run else '',
                   PlayerIds=account_id if run else '', EquippedPerks='', provenance=PROVENANCE)
    node(section, 'items')
    data = node(section, 'Data')
    results = run['results'] if run else ()
    for index in range(len(raid.battles)):
        node_status = int(results[index]) if index < len(results) else 3 if index == len(results) and state == 2 else 4
        node(data, 'Node', MomentId=raid.moment(index), State=node_status)


def rewards(node, row, pay, hitter_loan=False):
    stubs, xp, pack = pay if pay else (0, 0, None)
    row.attrib.update(stubs=str(stubs), xp=str(xp), item_quantity=str(int(pack is not None) + int(hitter_loan)))
    items = node(row, 'PlayerItems')
    if pack is not None:
        economy.pack_row(node, items, pack, dict(product=pack, no_sell=False))
    upgrades = node(row, 'RaidItems')
    if hitter_loan:
        node(upgrades, 'item', **HITTER_LOAN)


def covers(dd, node, response, state, account_id, available_textures):
    starting_loan = hitter_choice(dd, state['squad']) is not None
    for raid in RAIDS:
        run = run_for(state, raid)
        in_progress = run and run['paid'] and status(raid, run) < 3
        offers_loan = (hitter_choice(dd, run['squad'], run.get('hitter_loans', ())) is not None
                       if in_progress else starting_loan)
        parent = response.find('InProgressRaids' if in_progress else 'AvailableRaids')
        cover = f'local_showdown_{raid.id}'
        row = node(parent, 'Raid', Id=raid.id, Name=f'Local: {raid.name}', Subtitle='Original Local Showdown',
                   Description=f'{raid.name}. {raid.theme} Local draft and rewards.',
                   CoverTexture=cover if cover in available_textures else 'BKG_SHOWDOWN',
                   Timed='false', TimeText='', IsCoop='false', EntryPrice=raid.fee,
                   DraftData='{}', provenance=PROVENANCE)
        for index, battle in enumerate(raid.battles):
            entry = node(row, 'Node', type=4 if raid.final(index) else 3, MomentId=raid.moment(index),
                         Name=battle.name, name=battle.name, fail=str(raid.stops_on_loss(index)).lower())
            rewards(node, node(entry, 'Rewards'), raid.reward(index),
                    hitter_loan=offers_loan and not raid.final(index))
        if in_progress:
            progress(node, row, raid, run, account_id)


def criteria(mode, field, goal, verb, singular, plural):
    return json.dumps(dict(stat_binder=0, stat_conditions=[
        dict(mode=mode, field='R' if mode == 'batting' and field == 'RUNS' else field,
             condition='>=', value=goal, id=-1,
             pre=f'{verb} ', post=f' {plural}', post_singular=f' {singular}'),
    ]))


def battle_options(team_id, moment, battle, final):
    data = json.loads(options(team_id, team_type='user_dd_team', situation_id=moment))
    game = data['OptionsList'][0]
    skill = '1' if final else '0'
    game['OpponentTeamData']['TeamId'] = battle.club
    game['GameplaySetupData'].update(Stadium=str(battle.club), HittingDifficulty=skill, PitchingDifficulty=skill)
    game['DurationData']['Value'] = battle.outs
    for base, player in zip(('firstBase', 'secondBase', 'thirdBase'), (1, 2, 3)):
        if player in battle.runners:
            game['StartingSituationData'][base] = player
    return json.dumps(data)


def definitions(node, parent, team_id, requested):
    for identifier, (raid, index) in BY_MOMENT.items():
        if identifier not in requested:
            continue
        battle = raid.battles[index]
        stubs, xp, pack = raid.reward(index)
        winning = criteria('pitching' if battle.pitching else 'batting',
                           battle.field, battle.goal, *FIELDS[battle.field])
        losing = criteria('pitching', 'RUNS', 1, 'Do not allow', 'run', 'runs') if battle.pitching else '{}'
        final = raid.final(index)
        node(parent, 'SinglesMission', Id=identifier, GroupId=raid.id, SetsId=raid.id, Name=battle.name,
             Description=battle.description, Large_Texture='BKG_SHOWDOWN_BOSS', Order=index,
             StartDate=0, EndDate=0, Timed='false', Repeatable='false', RewardsXp=xp, RewardsStubs=stubs,
             RewardsItem=pack, RewardsItemQty=1, NumGames=1, UnlockCriteriaInitialState=2 if index == 0 else 4,
             UnlockCriteriaType=0, UnlockCriteriaDesc='', UnlockCriteriaDetail='{}', WinningCriteriaType=0,
             WinningCriteriaDetail=winning, LosingCriteriaType=0, LosingCriteriaDetail=losing,
             PerGameOptions=battle_options(team_id, int(identifier), battle, final),
             UserJerseyTeamId=0, OppJerseyTeamId=battle.club, UserAbbreviation='LOC', OppAbbreviation='CPU',
             provenance=PROVENANCE)


def situations(node, response, params, raid, run):
    if not ready(run):
        return False
    selected = values(params, 'situation_ids')
    if not params.get('situation_ids'):
        selected = {str(raid.moment(run['pending'] if run['pending'] is not None else len(run['results'])))}
    for identifier, (requested_raid, index) in BY_MOMENT.items():
        if identifier not in selected or requested_raid != raid:
            continue
        battle = raid.battles[index]
        data = dict(version=1, name=battle.name, inning=battle.inning, inningIsTop=battle.pitching,
                    scoreCPU=1 if battle.pitching else battle.gap, scoreUser=2 if battle.pitching else 0,
                    userIsHome=True, balls=0, strikes=0, outs=battle.start_outs, runnerOnFirst=1 in battle.runners,
                    runnerOnSecond=2 in battle.runners, runnerOnThird=3 in battle.runners)
        node(response, 'Situation', id=identifier, data=json.dumps(data))
    return True


def save(dd, raid, entry, *, activate=False, fee=0, pay=None):
    local = {**dd.state.get('showdown_local', {}), str(raid.id): entry}
    state = dict(dd.state, showdown_local=local)
    if activate:
        state['showdown_active'] = raid.id
    if fee:
        state['solo_stubs'] = state.get('solo_stubs', 0) - fee
    if pay:
        stubs, xp, pack = pay
        state['solo_stubs'] = state.get('solo_stubs', 0) + stubs
        progression.advance(state, xp)
        economy.give_packs(state, pack)
    dd.save(state)


def hitter_choice(dd, squad, loans=()):
    from dd import ids
    from dd_showdown import cards_for

    cards = cards_for(dd)
    used_players = {cards[item].player_id for item in (*ids(squad), *loans)}
    candidates = [
        card for card in dd.cards.values()
        if card.imported is None and card.position > 0 and economy.rarity(card.rank) == HITTER_LOAN['rarity_id']
        and card.player_id not in used_players
    ]
    lineup = squad['lineup']
    choices = (
        (card.rank - cards[item].rank, card.rank, -card.item, slot)
        for card in candidates
        for slot, (item, position) in enumerate(lineup)
        if position in (card.position, 9)
    )
    gain, _, neg_item, slot = max(choices, default=(0, 0, 0, 0))
    if gain > 0:
        return 'lineup', slot, -neg_item
    if candidates:
        incoming = max(candidates, key=lambda card: (card.rank, -card.item))
        bench = squad['bench']
        slot = min(range(len(bench)), key=lambda slot: cards[bench[slot]].rank)
        if incoming.rank > cards[bench[slot]].rank:
            return 'bench', slot, incoming.item
    return None


def loan_hitter(dd, run):
    squad = run['squad']
    upgrade = hitter_choice(dd, squad, run.get('hitter_loans', ()))
    if upgrade is None:
        return False
    group, slot, selected = upgrade
    if group == 'lineup':
        squad[group][slot][0] = selected
    else:
        squad[group][slot] = selected
    run.setdefault('hitter_loans', []).append(selected)
    return True


def settle(dd, raid, entry, run, params, account_id, report):
    index = int(params.get('node_index', -1))
    if (str(raid.id) != str(params.get('raid_id')) or int(params.get('player_id', -1)) != account_id
            or not 0 <= index < len(raid.battles)):
        raise ValueError('Result does not match this local Showdown node.')
    flag = params.get('raid_success')
    if type(flag) not in (bool, int, str) or flag not in (0, 1, '0', '1', 'true', 'false'):
        raise ValueError('Invalid Showdown node result.')
    won = flag in (1, '1', 'true')
    if report is False or (report is not None and (report['outcome'] not in ('FINISHED', 'QUIT', 'QUIT_ON')
                                                   or won and report['outcome'] != 'FINISHED')):
        raise ValueError('Showdown report outcome disagrees with the posted result.')
    team = str(params.get('team_id', '')).replace('-', '').lower()
    key = f'{team}:{index}'
    receipts = entry.setdefault('receipts', {})
    if key in receipts:
        if receipts[key] != won:
            raise ValueError('Conflicting Showdown node result.')
        return None, False
    if not same_team(team, run) or status(raid, run) != 2 or run['pending'] != index:
        raise ValueError('Start the drafted Showdown node before posting its result.')
    receipts[key] = won
    run['results'].append(won)
    run['pending'] = None
    hitter_loan = won and not raid.final(index) and loan_hitter(dd, run)
    paid_nodes = entry.setdefault('paid_nodes', [])
    pay = None
    if won and index not in paid_nodes:
        paid_nodes.append(index)
        pay = raid.reward(index)
    save(dd, raid, entry, pay=pay)
    return pay, hitter_loan


def reply(dd, response, route, params, node, account_id, report, raid):
    from dd_showdown import cards_for, create, draft_offers

    entry = deepcopy(dd.state.get('showdown_local', {}).get(str(raid.id), {}))
    run = entry.get('run')
    if route.endswith('.view_situations'):
        return situations(node, response, params, raid, run)
    if route == 'raids.create_team':
        if status(raid, run) in (0, 3, 4):
            run = entry['run'] = create(dd)
            del run['result']
            run.update(pending=None, results=[])
            save(dd, raid, entry, activate=True)
        elif active_raid(dd.state) != raid:
            save(dd, raid, entry, activate=True)
        node(response, 'TeamId').text = run['id']
        return True
    if route == 'raids.update_progress':
        pay, hitter_loan = settle(dd, raid, entry, run, params, account_id, report)
        rewards(node, node(response, 'NodeRewards'), pay, hitter_loan=hitter_loan)
        current = run if same_team(params.get('team_id'), run) else None
        progress(node, response, raid, current, account_id)
        return True
    identifier = params.get('raid_team_id', params.get('team_id'))
    if identifier and not same_team(identifier, run):
        raise ValueError('Team does not match this local Showdown.')
    if route == 'raids.get_progress':
        progress(node, response, raid, run, account_id)
    elif route == 'raids.check_for_draft':
        node(response, 'raid', needs_draft=int(bool(run and run['paid'] and not ready(run))))
    elif not run:
        return False
    elif route == 'raids.join_team':
        if active_raid(dd.state) != raid:
            save(dd, raid, entry, activate=True)
        node(response, 'TeamId').text = run['id']
        progress(node, response, raid, run, account_id)
    elif route == 'raids.pay_entry_fees':
        if not run['paid']:
            if raid.fee and economy.wallet(dd.state) < raid.fee:
                raise economy.DDRequestError('Not enough Stubs for this local Showdown.')
            run['paid'] = True
            save(dd, raid, entry, activate=True, fee=raid.fee)
        node(response, 'StateId').text = '1'
    elif route == 'raids.get_picks':
        draft_offers(dd, node, response, run['offers'] if run['paid'] and not ready(run) else ())
    elif route == 'raids.pick_card':
        item = int(params.get('item_mlb_player_id', 0))
        accepted = run['paid'] and item in run['offers'] and run['pick'] in (None, item)
        if accepted and run['pick'] is None:
            run['pick'] = item
            run['squad']['starters'][0] = item
            save(dd, raid, entry, activate=True)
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
        if status(raid, run) != 2 or index != len(run['results']):
            raise ValueError('Select the next drafted local Showdown node.')
        if run['pending'] is None or active_raid(dd.state) != raid:
            run['pending'] = index
            save(dd, raid, entry, activate=True)
        node(response, 'raid', started=1)
    elif route == 'raids.abandon':
        entry['run'] = None
        save(dd, raid, entry)
        node(response, 'raid', abandoned=1)
    elif route == 'raids.captain_info':
        node(response, 'captain', active=0, enabled=0)
    elif route not in ('raids.generate_lineup', 'raids.rarity_counts'):
        return False
    return True
