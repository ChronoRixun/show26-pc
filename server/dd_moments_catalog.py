"""Main-menu Moments routes, club loan rosters, and first-clear rewards."""

import hashlib
import json
import uuid
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass

import dd_affinity
import dd_economy
import dd_moments
import dd_programs
from dd_moments_entries import CATEGORIES


LEDGER = 'main_menu_moments'
TEXTURE = dd_moments.TEXTURE
EGG_BONUS = 150
TEAM_ID = 10001
AVAILABLE, COMPLETE = dd_moments.AVAILABLE, dd_moments.COMPLETE
# GameplaySetupData reads native skill IDs (Rookie, Veteran, All-Star).
SKILLS = (4, 5, 6)


@dataclass(frozen=True)
class Drill:
    title: str
    description: str
    wins: tuple
    mode: str = 'batting'
    limits: tuple = ()
    length: int = 9
    inning: int = 3
    outs: int = 0
    user_score: int = 1
    cpu_score: int = 1
    balls: int = 0
    strikes: int = 0
    bases: tuple = ()
    team_criteria: bool = False
    duration: str = 'outs'


DRILLS = {
    'single': Drill('Make the count work', 'Start ahead 2–1 and get a hit in one trip to the plate.',
                    (('H', 1),), length=1, inning=4, balls=2, strikes=1, duration='plate_appearances'),
    'reach': Drill('Extend the inning', 'Work your way aboard twice and give the lineup more chances.',
                   (('OB', 2),), length=18, inning=2),
    'contact': Drill('Two clean knocks', 'Find an opening in the defense on two trips to the plate.',
                     (('H', 2),), length=18, inning=2),
    'gap': Drill('Find the alley', 'Drive a fair ball through a gap and take the extra base.',
                 (('XBH', 1),), length=3, duration='plate_appearances'),
    'drive': Drill('Bring the runner in', 'Start with a runner on second. Bring a runner home with a hit.',
                   (('H', 1), ('RBI', 1)), length=1, inning=5, bases=(2,), duration='plate_appearances'),
    'power': Drill('Three bags', 'Collect three total bases before the end of the session.',
                   (('TB', 3),), length=15, inning=2),
    'blast': Drill('Clear the seats twice', 'Find two pitches you can hit out of the park.',
                   (('HR', 2),), length=27, inning=1),
    'steal': Drill('Take second', 'Get aboard and steal a base. The first caught stealing ends the drill.',
                   (('SB', 1),), limits=(('CS', 1),), length=27, inning=1),
    'cycle': Drill('Cover the corners', 'Collect three hits, including a double and a triple.',
                   (('H', 3), ('2B', 1), ('3B', 1)), length=27, inning=1),
    'rally': Drill('Make the most of two on', 'Start with two runners aboard and push two runs across.',
                   (('RUNS', 2),), length=3, inning=7, bases=(1, 2), team_criteria=True),
    'surge': Drill('Keep the line moving', 'Put three runs on the board this inning.',
                   (('RUNS', 3),), length=3, inning=5, bases=(1,), team_criteria=True),
    'pressure': Drill('Four across', 'Score four times in the inning with a runner already in scoring position.',
                      (('RUNS', 4),), length=3, inning=6, bases=(2,), team_criteria=True),
    'escape': Drill('Hold the lead', 'Protect a one-run lead with the tying run on second. Punch out a batter.',
                    (('K', 1),), mode='pitching', limits=(('RUNS', 1),), length=2,
                    inning=8, outs=1, user_score=2, bases=(2,)),
    'strike': Drill('Two punchouts', 'Get two strikeouts from a bases-empty start in the seventh.',
                    (('K', 2),), mode='pitching', limits=(('RUNS', 1),), length=3,
                    inning=7, user_score=2),
    'bridge': Drill('Cover two frames', 'Get six outs while keeping the opponent to one run or fewer.',
                    (('IP', 2),), mode='pitching', limits=(('RUNS', 2),), length=6,
                    inning=5, user_score=3),
    'clamp': Drill('Close a clean frame', 'Finish a full inning with two strikeouts and no free passes.',
                   (('IP', 1), ('K', 2)), mode='pitching', limits=(('RUNS', 1), ('BB', 1), ('HBP', 1)),
                   length=3, inning=8, user_score=2),
    'comeback': Drill('Erase a one-run deficit', 'Take over in the second inning, down by one in a three-inning game.',
                      (('WIN', 1),), mode='game', length=3, inning=2, user_score=0),
    'series': Drill('Win the short set', 'Play a three-inning game from a scoreless start.',
                    (('WIN', 1),), mode='game', length=3, inning=1, user_score=0, cpu_score=0),
    'final': Drill('Win over six', 'Play a six-inning game from a scoreless start.',
                   (('WIN', 1),), mode='game', length=6, inning=1, user_score=0, cpu_score=0),
}

STAT_NAMES = {
    'H': 'hit', 'XBH': 'extra-base hit', 'RBI': 'RBI', 'TB': 'total base', 'OB': 'time on base',
    'HR': 'home run', 'SB': 'stolen base', 'CS': 'caught stealing', '2B': 'double', '3B': 'triple',
    'RUNS': 'run', 'K': 'strikeout', 'IP': 'inning pitched', 'BB': 'walk', 'HBP': 'hit batter', 'WIN': 'win',
}


@dataclass(frozen=True)
class Entry:
    id: int
    set_id: int
    group_id: int
    order: int
    team: int
    opponent: int
    drill: str
    featured: str
    skill: int

    @property
    def team_id(self):
        return self.id + 2000

    @property
    def situation_id(self):
        return self.id + 1000

    @property
    def stubs(self):
        return (25, 40, 65)[self.skill]


@dataclass(frozen=True)
class Set:
    id: int
    group_id: int
    name: str
    order: int
    entries: tuple


@dataclass(frozen=True)
class Group:
    id: int
    order: int
    name: str
    description: str
    sets: tuple


def build_catalogue():
    groups = []
    slot = 0
    overflow = 900
    for category_index, (name, description, definitions) in enumerate(CATEGORIES):
        group_id = 36000 + category_index
        sets = []
        for set_index, (set_name, specs) in enumerate(definitions):
            set_id = 36100 + slot
            # Keep separate space for the many club fixtures in All-Time Teams.
            first_entry = (0, 8)[slot] if slot < 2 else 48 + (slot - 2) * 8
            capacity = 40 if slot == 1 else 8
            # Larger sets can extend into the range reserved after the regular slots.
            extras = max(0, len(specs) - capacity)
            offsets = (*range(first_entry, first_entry + min(len(specs), capacity)),
                       *range(overflow, overflow + extras))
            overflow += extras
            entries = []
            for order, (offset, (club, opponent, drill, *featured)) in enumerate(zip(offsets, specs, strict=True)):
                skill = (0 if set_name == 'Starter' or set_name == 'Pipeline Joshua Báez' else
                         2 if set_name in ('All-Time Teams Extreme', 'Pack Palooza')
                         or drill in ('final', 'series', 'surge', 'pressure')
                         or set_name == 'April Spotlight Drop 3' and drill == 'blast' else 1)
                entries.append(Entry(36300 + offset, set_id, group_id, order, dd_affinity.CLUB_IDS[club],
                                     dd_affinity.CLUB_IDS[opponent], drill, featured[0] if featured else '', skill))
            sets.append(Set(set_id, group_id, set_name, set_index, tuple(entries)))
            slot += 1
        groups.append(Group(group_id, category_index, name, description, tuple(sets)))
    return {group.id: group for group in groups}


GROUPS = build_catalogue()
SETS = {series.id: series for group in GROUPS.values() for series in group.sets}
ENTRIES = {entry.id: entry for series in SETS.values() for entry in series.entries}
TEAMS = {entry.team_id: entry for entry in ENTRIES.values()}
SITUATIONS = {entry.situation_id: entry for entry in ENTRIES.values()}


def requested(params, *names):
    raw = next((params[name] for name in names if name in params), '')
    items = raw if isinstance(raw, (list, tuple)) else str(raw).split(',')
    return dict.fromkeys(int(value) for item in items if (value := str(item).strip()).isdecimal())


def ledger(dd):
    return (dd.state or {}).get(LEDGER, {})


def pending(dd):
    return ENTRIES.get(ledger(dd).get('pending'))


def featured_card(dd, entry):
    if entry.team not in dd.clubs or entry.opponent not in dd.clubs:
        return None
    drill = DRILLS[entry.drill]
    if drill.team_criteria or drill.mode == 'game':
        return None

    if not hasattr(dd, '_local_moment_names'):
        index = defaultdict(list)
        for card in dd.cards.values():
            name = card.imported['name'] if card.imported else f'{card.first} {card.last}'
            index[dd_programs.normalized(name)].append(card)
        dd._local_moment_names = index
    pitcher = drill.mode == 'pitching'
    if entry.featured:
        matches = [card for card in dd._local_moment_names[dd_programs.normalized(entry.featured)]
                   if (card.position == 0) == pitcher]
        if matches:
            return max(matches, key=lambda card: (
                card.team == entry.team,
                entry.group_id == 36003 and (card.imported or {}).get('series') == 'Jolt',
                card.rank, -card.item))
    _, cards, squad = dd.clubs[entry.team]
    pool = squad['starters'] if pitcher else [item for item, _ in squad['lineup']]
    return max((cards[item] for item in pool if cards[item].team == entry.team),
               key=lambda card: (card.rank, -card.item), default=None)


def available(dd, entry, actor):
    drill = DRILLS[entry.drill]
    return (entry.team in dd.clubs and entry.opponent in dd.clubs
            and (actor is not None or drill.team_criteria or drill.mode == 'game'))


def card_name(card):
    return card.imported['name'] if card.imported else f'{card.first} {card.last}'


def options(entry):
    drill = DRILLS[entry.drill]
    data = json.loads(dd_moments.options(entry.team_id, situation_id=entry.situation_id))
    game = data['OptionsList'][0]
    skill = str(SKILLS[entry.skill])
    game['OpponentTeamData']['TeamId'] = entry.opponent
    game['GameplaySetupData'].update(HittingDifficulty=skill, PitchingDifficulty=skill,
                                     NumInnings=drill.length if drill.mode == 'game' else 9,
                                     Stadium=str(entry.team))
    for base in drill.bases:
        game['StartingSituationData'][('firstBase', 'secondBase', 'thirdBase')[base - 1]] = base
    game['DurationData'] = dict(Type='innings' if drill.mode == 'game' else drill.duration, Value=drill.length)
    return json.dumps(data)


def criteria(drill, conditions, player_id, *, losing=False):
    return json.dumps(dict(stat_binder=0, stat_conditions=[
        dict(mode=drill.mode, field='R' if drill.mode == 'batting' and field == 'RUNS' else field,
             condition='>=', value=amount, id=player_id,
             pre='Avoid ' if losing else 'Record ', post=f' {STAT_NAMES[field]}s',
             post_singular=f' {STAT_NAMES[field]}')
        for field, amount in conditions
    ]))


def mission_info(dd, node, parent, entry):
    drill = DRILLS[entry.drill]
    actor = featured_card(dd, entry)
    enabled = available(dd, entry, actor)
    name = f'{drill.title} vs {dd_affinity.CLUBS[entry.opponent].abbreviation}'
    if actor:
        identity = card_name(actor)
        name = f'{identity}: {name}'
        if entry.featured and dd_programs.normalized(identity) != dd_programs.normalized(entry.featured):
            label = f'{identity} is your {dd_affinity.CLUBS[entry.team].name} loan for this drill.'
        else:
            label = f'Play as {identity}.'
    else:
        label = f'Play as the {dd_affinity.CLUBS[entry.team].name}.'
    state = COMPLETE if entry.id in ledger(dd).get('complete', ()) else AVAILABLE if enabled else 1
    node(parent, 'SinglesMission', Id=entry.id, GroupId=entry.group_id, SetsId=entry.set_id,
         Name=name, Description=f'{label} {drill.description}', Large_Texture=TEXTURE,
         Order=entry.order, StartDate=0, EndDate=0, Timed='false', TimeText='', Repeatable='true',
         NumGames=1, RewardsXp=0, RewardsStubs=entry.stubs, RewardsItem=0, UnlockCriteriaInitialState=state,
         UnlockCriteriaType=0, UnlockCriteriaDesc='', UnlockCriteriaDetail='{}', WinningCriteriaType=0,
         WinningCriteriaDetail=criteria(drill, drill.wins, actor.item if actor else -1),
         LosingCriteriaType=0, LosingCriteriaDetail=criteria(drill, drill.limits, -1, losing=True),
         PerGameOptions=options(entry), UserJerseyTeamId=entry.team, OppJerseyTeamId=entry.opponent,
         UserAbbreviation=dd_affinity.CLUBS[entry.team].abbreviation,
         OppAbbreviation=dd_affinity.CLUBS[entry.opponent].abbreviation, provenance='original local scenario')


def append_situations(dd, response, node, entries=None):
    if entries is None:
        entries = getattr(dd, '_local_moment_situations', ())
        active = pending(dd)
        if active and active not in entries:
            entries = (*entries, active)
    known = {row.get('id') for row in response.findall('Situation')}
    for entry in entries:
        if str(entry.situation_id) in known:
            continue
        drill = DRILLS[entry.drill]
        situation = dict(version=1, name=drill.title, inning=drill.inning,
                         inningIsTop=drill.mode == 'pitching' or drill.mode == 'game' and drill.inning == 1,
                         scoreCPU=drill.cpu_score, scoreUser=drill.user_score, userIsHome=True,
                         balls=drill.balls, strikes=drill.strikes, outs=drill.outs, runnerOnFirst=1 in drill.bases,
                         runnerOnSecond=2 in drill.bases, runnerOnThird=3 in drill.bases)
        node(response, 'Situation', id=entry.situation_id, data=json.dumps(situation))


def loan_squad(dd, entry, actor):
    _, club_cards, club_squad = dd.clubs[entry.team]
    cards, squad = dict(club_cards), deepcopy(club_squad)
    if actor is None:
        return cards, squad
    if actor.position:
        active = 'lineup'
        slot = next((index for index, (_, position) in enumerate(squad[active])
                     if position == actor.position), len(squad[active]) - 1)
        starting_item, position = squad[active][slot]
        squad[active][slot] = [actor.item, position]
    else:
        active, slot = 'starters', 0
        starting_item = squad[active][slot]
        squad[active][slot] = actor.item

    for role, lineup in squad.items():
        for index, row in enumerate(lineup):
            if (role, index) == (active, slot):
                continue
            item = row[0] if role == 'lineup' else row
            if cards[item].player_id != actor.player_id:
                continue
            replacement = starting_item
            if role == 'relief':
                occupied = {card.player_id for card in club_cards.values()} | {actor.player_id}
                candidates = (card for card in dd.local_cards.values()
                              if card.position == 0 and not card.starter and card.player_id not in occupied)
                reliever = max(candidates, key=lambda card: (card.team == entry.team, card.rank, -card.item),
                               default=None)
                if reliever is None:
                    raise dd_economy.DDRequestError('A replacement reliever is unavailable for this Moment.')
                cards[reliever.item] = reliever
                replacement = reliever.item
            lineup[index] = [replacement, row[1]] if role == 'lineup' else replacement
    if active == 'lineup':
        squad[active].insert(0, squad[active].pop(slot))
    cards[actor.item] = actor
    return cards, squad


def launch(dd, response, entry):
    actor = featured_card(dd, entry)
    if not available(dd, entry, actor):
        raise dd_economy.DDRequestError('A club loan roster is unavailable for this Moment.')
    cards, squad = loan_squad(dd, entry, actor)
    dd.view_team(response, entry.team, squad_override=squad, cards_override=cards,
                 team_overrides=dict(id=entry.team_id, use_dh='true', jersey_team_id=entry.team))
    if ledger(dd).get('pending') != entry.id:
        state = dd.state if dd.state is not None else dd_economy.new_profile()
        dd.save(dict(state, **{LEDGER: {**ledger(dd), 'pending': entry.id}}))


def settle(dd, entry, params):
    game_uuid = str(params.get('game_uuid', ''))
    outcome = params.get('game_state')
    if (str(uuid.UUID(game_uuid)) != game_uuid or int(params.get('game_id', -2)) not in (-1, 0)
            or outcome not in ('FINISHED', 'QUIT', 'QUIT_ON')):
        raise dd_economy.DDRequestError('Invalid Moment result.')
    data = dd_moments.totals(params)
    digest = hashlib.sha256(json.dumps([entry.id, outcome, data], sort_keys=True).encode()).hexdigest()
    saved = ledger(dd)
    receipts = saved.get('receipts', {})
    if game_uuid in receipts:
        receipt = receipts[game_uuid]
        if receipt['digest'] != digest:
            raise dd_economy.DDRequestError('Conflicting Moment result.')
        return receipt
    if saved.get('pending') != entry.id:
        raise dd_economy.DDRequestError('Launch this Moment before submitting a result.')
    actor = featured_card(dd, entry)
    drill = DRILLS[entry.drill]
    won = (outcome == 'FINISHED' and available(dd, entry, actor)
           and dd_programs.moment_result_won(data, drill.wins, drill.limits, actor))
    complete = saved.get('complete', ())
    award = 0
    if won and entry.id not in complete:
        complete = [*complete, entry.id]
        award = entry.stubs
        series = SETS[entry.set_id]
        if series.name == 'Egg Hunt' and all(row.id in complete for row in series.entries):
            award += EGG_BONUS
    receipt = dict(won=won, digest=digest, data=data, awarded=award)
    progress = dict(saved, pending=None, complete=complete, receipts={**receipts, game_uuid: receipt})
    dd.save(dict(dd.state, **{LEDGER: progress}, solo_stubs=dd.state.get('solo_stubs', 0) + award))
    return receipt


INDEX_ROUTES = {
    'singles_mission.view_groups': ('group_ids', GROUPS),
    'singles_mission.view_group_progress': ('group_ids', GROUPS),
    'singles_mission.view_sets': ('group_ids', GROUPS),
    'singles_mission.view_set_progress': ('set_ids', SETS),
    'singles_mission.view_missions': ('set_ids', SETS),
    'singles_mission.view_missions_by_ids': ('moment_ids', ENTRIES),
    'singles_mission.view_progress': ('mission_ids', ENTRIES),
    'singles_mission.view_situations': ('situation_ids', SITUATIONS),
    'arena_tutorial.singles_mission.view_situations': ('situation_ids', SITUATIONS),
    'singles_mission.view_teams': ('team_ids', TEAMS),
    'singles_mission.score_post': ('mission_id', ENTRIES),
    'singles_mission.reset_mission': ('mission_id', ENTRIES),
}


def scoped(dd, route, params):
    if route == 'singles_mission.get_checksum':
        return True
    if route == 'singles_mission.get_groups_list':
        return str(params.get('raid_groups', '')).lower() not in ('1', 'true')
    if route == 'arena_team.view_by_team':
        entry = pending(dd)
        return entry is not None and str(params.get('team_id')) == str(entry.opponent)
    if route == 'raids.start_node':
        return not params and pending(dd) is not None
    if route not in INDEX_ROUTES or 'raid_team_id' in params:
        return False
    key, index = INDEX_ROUTES[route]
    ids = requested(params, key, 'mission_ids' if key == 'moment_ids' else key)
    return bool(ids.keys() & index.keys()) or (
        not dd.has_team and not ids and route in (
            'singles_mission.view_groups', 'singles_mission.view_group_progress',
            'singles_mission.view_sets', 'singles_mission.view_set_progress',
            'singles_mission.view_situations'))


def ensure(node, response, tag):
    found = response.find(tag)
    return found if found is not None else node(response, tag)


def append_legacy(dd, node, response, route, params, key, rest):
    if not rest or not dd.has_team:
        return
    # The legacy endpoints expect CSV, including for starter IDs.
    query = dict(params, **{key: ','.join(map(str, rest))})
    if route == 'singles_mission.view_missions_by_ids':
        import dd_quest
        import dd_showdown
        from dd import LOCAL_ACCOUNT_ID

        state = dd.state
        run = state.get('showdown', {}).get('run')
        if dd_showdown.handles(route, query, state, run):
            dd_showdown.reply(dd, response, route, query, node, TEAM_ID, LOCAL_ACCOUNT_ID)
        if dd_quest.moment_scoped(route, query):
            dd_quest.moment_reply(dd, response, route, query, node)
    if not dd_programs.moment_reply(dd, node, response, route, query, TEAM_ID, affinity_moments=dd_affinity.MOMENTS):
        dd_moments.reply(dd, response, route, query, node, TEAM_ID)


CATALOGUE_CHECKSUM = repr((CATEGORIES, DRILLS, GROUPS, STAT_NAMES, SKILLS, EGG_BONUS))


def checksum(dd):
    if not hasattr(dd, '_local_moment_checksum'):
        lineup = []
        for entry in ENTRIES.values():
            actor = featured_card(dd, entry)
            lineup.append((actor.item if actor else None, available(dd, entry, actor)))
        content = CATALOGUE_CHECKSUM + repr(lineup)
        dd._local_moment_checksum = hashlib.sha256(content.encode()).hexdigest()
    return hashlib.sha256((dd._local_moment_checksum + str(dd.has_team)).encode()).hexdigest()


def reply(dd, node, response, route, params):
    method = route.rsplit('.', 1)[-1]
    if method == 'get_checksum':
        node(response, 'Checksum', value=checksum(dd))
        return
    if method == 'get_groups_list':
        ids = (*GROUPS, dd_moments.GROUP_ID) if dd.has_team else GROUPS
        node(response, 'SinglesMissionGroups', ids=','.join(map(str, ids)))
        return
    if method == 'view_by_team':
        dd.view_team(response, pending(dd).opponent)
        return
    if method == 'start_node':
        node(response, 'raid', started=1)
        return

    key, index = INDEX_ROUTES[route]
    ids = requested(params, key, 'mission_ids' if key == 'moment_ids' else key)
    selected = [index[number] for number in ids if number in index]
    complete = set(ledger(dd).get('complete', ()))
    if method in ('view_groups', 'view_group_progress', 'view_sets', 'view_set_progress', 'view_progress',
                  'view_missions', 'view_missions_by_ids', 'view_situations'):
        append_legacy(dd, node, response, route, params, key, ids.keys() - index.keys())

    if method in ('view_groups', 'view_group_progress', 'view_sets'):
        if not ids:
            selected = list(GROUPS.values())
        tag = {'view_groups': 'SinglesMissionGroups', 'view_group_progress': 'SinglesGroupProgress',
               'view_sets': 'SinglesMissionGroup'}[method]
        parent = ensure(node, response, tag)
        if method == 'view_groups':
            for group in selected:
                node(parent, 'Group', id=group.id, name=group.name, Description=group.description,
                     textureLarge=TEXTURE, textureSmall=TEXTURE, order=group.order, unlockCriteriaInitialState=AVAILABLE,
                     unlockCriteriaType=0, unlockCriteriaDesc='', unlockCriteriaDetail='{}', TimeText='', EndDate=0)
            local_group = parent.find(f"Group[@id='{dd_moments.GROUP_ID}']")
            if local_group is not None:
                local_group.set('order', str(len(GROUPS)))
                parent.remove(local_group)
                parent.append(local_group)
        elif method == 'view_group_progress':
            for group in selected:
                done = all(entry.id in complete for series in group.sets for entry in series.entries)
                node(parent, 'Group', group_id=group.id, state=COMPLETE if done else AVAILABLE)
        else:
            for group in selected:
                for series in group.sets:
                    description = f'Local challenges for {series.name}.'
                    if series.name == 'Egg Hunt':
                        description += f' Clear the set for an extra {EGG_BONUS} Stubs.'
                    node(parent, 'Set', Id=series.id, GroupId=group.id, Name=series.name, Description=description,
                         TextureLarge=TEXTURE, TextureSmall=TEXTURE, Order=series.order, NumGames=len(series.entries),
                         UnlockCriteriaInitialState=AVAILABLE, UnlockCriteriaType=0, UnlockCriteriaDesc='',
                         UnlockCriteriaDetail='{}', TimeText='', EndDate=0)
    elif method == 'view_set_progress':
        parent = ensure(node, response, 'SinglesSetProgress')
        for series in selected or (() if ids else SETS.values()):
            done = all(entry.id in complete for entry in series.entries)
            node(parent, 'Set', set_id=series.id, state=COMPLETE if done else AVAILABLE)
    elif method == 'view_missions':
        dd._local_moment_situations = tuple(entry for series in selected for entry in series.entries)
        for series in selected:
            parent = node(response, 'SinglesMissionSet', set_id=series.id)
            for entry in series.entries:
                mission_info(dd, node, parent, entry)
    elif method == 'view_missions_by_ids':
        dd._local_moment_situations = tuple(selected)
        parents = response.findall('SinglesMissionSet')
        parent = parents[0] if parents else node(response, 'SinglesMissionSet', set_id=selected[0].set_id)
        for extra in parents[1:]:
            parent.extend(extra)
            response.remove(extra)
        for entry in selected:
            mission_info(dd, node, parent, entry)
        order = {identifier: position for position, identifier in enumerate(ids)}
        parent[:] = sorted(parent, key=lambda row: order.get(int(row.get('Id', '0')), len(order)))
    elif method == 'view_progress':
        parent = ensure(node, response, 'SinglesMissionProgress')
        for entry in selected:
            done = entry.id in complete
            status = COMPLETE if done else AVAILABLE if available(dd, entry, featured_card(dd, entry)) else 1
            node(parent, 'Mission', mission_id=entry.id, state=status, games_completed=int(done),
                 data=json.dumps(dd_moments.EMPTY_RESULT))
    elif method == 'view_situations':
        append_situations(dd, response, node, selected if ids else None)
    elif method == 'view_teams':
        launch(dd, response, selected[0])
    elif method == 'reset_mission':
        if ledger(dd).get('pending') == selected[0].id:
            dd.save(dict(dd.state, **{LEDGER: {**ledger(dd), 'pending': None}}))
    elif method == 'score_post':
        receipt = settle(dd, selected[0], params)
        node(response, 'SinglesMissionProgress', state=COMPLETE if receipt['won'] else 0,
             games_completed=int(receipt['won']), data=json.dumps(receipt['data']), result_bzyyv77=0)
