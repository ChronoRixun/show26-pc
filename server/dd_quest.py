"""Wire replies and saved state for the local Diamond Quest."""

import json
import os
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from uuid import UUID

import dd_economy
import dd_moments
import dd_programs
import dd_progression


QUEST_ID = 26601
GRICH_QUEST_ID = 26619
GAME_OPTIONS_TYPE = 'ARENACOACHS'
SUB_MODE = 8
ROOKIE_SKILL = 4
DIFFICULTIES = ('Rookie', 'Veteran', 'All-Star', 'Hall of Fame', 'Legend', 'G.O.A.T.')
# The frontend hashes XML keys before resolving localized text parameters.
# These aliases supply the IDs in FRONTEND.LANG_EN, whose field names are stripped.
SELECTOR_RARE_RATE = 'base_drop_rate_display_apadb7y_'  # 0xe0762d38
SELECTOR_EPIC_RATE = 'rare_drop_rate_display_aaaec6i_'  # 0xe1763d38
ENCOUNTER_BONUS_MOD = 'win_bonus_mod_ui_aaaagaea_s_i'    # 0xdf6b7734
# T 0:05–1:33, in Rookie through G.O.A.T. order.
ODDS_TABLES = (
    ((85, 80), (90, 85), (95, 90), (100, 95), (100, 100), (100, 100)),
    ((15, 5), (25, 10), (35, 15), (50, 25), (75, 40), (100, 75)),
    ((10, 2), (20, 6), (30, 10), (45, 20), (70, 35), (100, 70)),
    ((10, 2), (15, 4), (25, 6), (35, 14), (55, 28), (100, 70)),
    ((30, 24), (35, 26), (45, 34), (55, 48), (75, 60), (100, 100)),
)


@dataclass(frozen=True)
class Quest:
    id: int
    name: str
    table: int
    epic: tuple
    rare: tuple = ()
    no_sell: bool = False

    @property
    def stadium_count(self):
        return len(self.epic)

    @property
    def rare_rewards(self):
        return self.rare or (BALLIN,) * self.stadium_count


# Pipeline's offer pool is local until the choices appear in a recording.
BALLIN = dd_programs.BALLIN
SHOW_PACK = dd_programs.SHOW
MOONSHOT_PACK = dd_programs.DELUXE_OPTIONS[0]
ALL_STAR_PACK = dd_programs.DELUXE_OPTIONS[3]
PIPELINE_CHOICES = dd_programs.players('Pipeline', (
    ('Aiva Arquette', 98, 'MIA'), ('Cam Caminiti', 99, 'ATL'), ('Carlos Lagrange', 98, 'NYY'),
    ('Charlie Condon', 98, 'COL'), ('Jacob Reimer', 98, 'NYM'), ('Jhonny Level', 98, 'SF'),
))
PIPELINE_PACK = dd_programs.pack(dd_programs.product(
    'Pipeline Choice Pack', 'Choose 3 players.', 'CPACK_PIPELINE_CHOOSE3', rounds=((3, PIPELINE_CHOICES),)))
BRONZE_PACK = dd_programs.pack(dd_programs.product(
    'Bronze Pack', 'Contains 1 Player', 'PACK_TOPPERS_BRONZE', band=(65, 74)))
SILVER_PACK = dd_programs.pack(dd_programs.product(
    'Silver Pack', 'Contains 1 Player', 'PACK_TOPPERS_SILVER', band=(75, 79)))
QUESTS = {quest.id: quest for quest in (
    Quest(26602, 'Spooky Quest', 0, dd_programs.players('Spooky', (
        ('Kerry Wood', 99, 'CHC'), ('Bo Bichette', 99, 'NYM'))), no_sell=True),
    Quest(26603, 'Eckersley / Springer [local name]', 1, (
        dd_programs.card('Dennis Eckersley', 'Awards', 99, 'OAK', position='CP'),
        dd_programs.card('George Springer', 'The Show Classics', 99, 'HOU', position='CF'))),
    Quest(26604, 'Deluxe Moonshot [local name]', 1, (MOONSHOT_PACK,) * 3),
    Quest(QUEST_ID, 'Pipeline Quest', 2, (PIPELINE_PACK,) * 2),
    Quest(26605, 'Deluxe All-Star Game [local name]', 2, (ALL_STAR_PACK,) * 2),
    Quest(26606, 'Summer [local name]', 2, dd_programs.players('Summer', (
        ('Dick Allen', 95, 'PHI'), ('Gary Sheffield', 95, 'NYY')))),
    Quest(26607, 'McGriff / Castillo [local name]', 2, dd_programs.players('Vintage', (
        ('Fred McGriff', 93, 'ATL'), ('Luis Castillo', 93, 'CIN')))),
    Quest(26608, 'Damon / Smith [local name]', 3, dd_programs.players('Mural', (
        ('Johnny Damon', 92, 'BOS'), ('Ozzie Smith', 92, 'STL')))),
    Quest(26609, 'Young / Parker [local name]', 2, dd_programs.players('Cityscapes', (
        ('Michael Young', 91, 'TEX'), ('Dave Parker', 91, 'PIT')))),
    Quest(26610, 'Egg Vouchers [local name]', 0, tuple(
        dd_programs.item(f'{color} Egg', texture=f'VOUCHER_EGG_{color.upper()}')
        for color in ('Pink', 'Purple'))),
    Quest(26618, 'Anderson / Broxton [local name]', 4, (
        dd_programs.card('Garret Anderson', 'Rookie', 86, 'LAA'),
        dd_programs.card('Jonathan Broxton', 'All-Star', 86, 'LAD', position='CP')), no_sell=True),
    Quest(GRICH_QUEST_ID, 'Grich / Musial [local name]', 3,
          (dd_programs.card('Stan Musial', 'All-Star', 88, 'STL', position='LF'),
           dd_programs.card('Bob Feller', 'All-Star', 88, 'CLE', position='SP')),
          (dd_programs.card('Bobby Grich', 'Breakout', 86, 'BAL'),
           dd_programs.card('Eddie Mathews', 'All-Star', 86, 'ATL'))),
)}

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
    BOARD_COORDINATES.index((10, 7)): (7, 7, 'Tigers', 'Detroit'),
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
SECOND_OPPONENT_SPACE = BOARD_COORDINATES.index((7, 6))
CLEVELAND_OPPONENT_SPACE = BOARD_COORDINATES.index((5, 7))
BOSS_SPACE = BOARD_COORDINATES.index((4, 6))
# The client projects the first coordinate vertically on the board.
SWEEPER_PATH = tuple(BOARD_COORDINATES.index((column, 5)) for column in range(3, 10))
SWEEPER_START = SWEEPER_PATH[0]
SPACE_ACTIVE = 1 << 27
SPACE_STARTING_POINT = 1 << 26
SPACE_STADIUM = 1 << 24
SPACE_VISITED = 1 << 6

# Guarded traces identify types 1 (cart), 2 (opponent), 4 (hazard) and 5 (mini boss).
# The chest and mystery type assignments still require a guarded trace.
TILE_TYPES = {CART_SPACE: 1, OPPONENT_SPACE: 2, SECOND_OPPONENT_SPACE: 2,
              CLEVELAND_OPPONENT_SPACE: 2, TREASURE_SPACE: 3, BOSS_SPACE: 5, MYSTERY_SPACE: 6}
ROLLS = (3, 6, 1, 4, 2, 5)
PEANUT_TILE_AMOUNT = 25
MYSTERY_PEANUT_AMOUNT = 500
OPPONENT_PEANUTS = 53  # U displayed 52, but AI confirms the credited balance rose by 53.
STADIUM_INNINGS = 6
STADIUM_WIN_PEANUTS = 259  # AI sample; the general amount formula is still unknown.
OPPONENT_XP = 174
OPPONENT_STUBS = 1
WIN_MOD = 3
BONUS_WIN_MOD = 5
FORFEIT_MOD = -5
CONCESSION_COST = 25
CONCESSION_ID = 26611
PERK_ID = 26612  # Lucky-roll perk. Retains the previous saved/wire ID.
PULSE_ID = 26621
CART_PERK_ID = 26622
LIFE_LINE_ID = 26627
NERVE_ID = 26628
DOWN_BUT_NOT_OUT_ID = 26631
PERKS = {
    PERK_ID: ('Oppo-Taco', 'Contact boost on outside pitches'),
    PULSE_ID: ('Pulse Pounder', 'Increased Pitch Velocity while losing'),
    LIFE_LINE_ID: ('Life Line', 'Contact boost with runners on base and 2 outs'),
    DOWN_BUT_NOT_OUT_ID: ('Down But Not Out', 'Exit Velocity while behind in the count'),
    26632: ('Insider Info', 'Slight Contact boost on inside pitches'),
    26633: ('Eagle Eye', 'Vision bonus while behind in the count'),
    26634: ('Rally Time', 'Exit Velocity boost while losing and with two outs'),
    26635: ('Base Commander', 'Increased Speed while stealing when there are 0 outs'),
    26636: ('Bunt Cheese', 'Slight Drag Bunt boost with no one on base'),
    CART_PERK_ID: ('Local Scout', 'A local quest perk.'),
}
PERK_ICONS = {
    PERK_ID: 'oppotaco',
    PULSE_ID: 'pulsepounder',
    LIFE_LINE_ID: 'lifeline',
    DOWN_BUT_NOT_OUT_ID: 'downnotout',
    26632: 'insiderinfo',
    26633: 'eagleeye',
    26634: 'rallytime',
    26635: 'basecommander',
    26636: 'buntcheese',
}
YIP_ID = 26613
TREASURE_ID = 26614
MOMENT_ID = 26615
SITUATION_ID = 26616
MOMENT_TEAM_ID = 26617
DETROIT = 7
CLEVELAND = 6
YANKEES = 2
SWEEPER_NAME = 'The Zone Sweeper'
SWEEPER_INNINGS = 3
SWEEPER_GAME_PEANUTS = 123  # AE loss sample; game reward formula is not confirmed.
OPPONENT_TITLE = 'Double Trouble'
SECOND_MOMENT_ID = 26623
SECOND_SITUATION_ID = 26624
CLEVELAND_MOMENT_ID = 26625
CLEVELAND_SITUATION_ID = 26626
BOSS_MOMENT_ID = 26629
BOSS_SITUATION_ID = 26630
XBH = (-1, 'XBH', 'Tally 1 extra-base hit (XBH).', 'Tally ', ' extra-base hit')
RUN = (-2, 'R', 'Score 1 run.', 'Score ', ' run')
LEAD = (-2, 'R', 'Take the lead before running out of outs.', 'Score ', ' run')


@dataclass(frozen=True)
class Encounter:
    mission: int
    situation: int
    name: str
    goals: tuple
    club: int = DETROIT
    perk: int = PULSE_ID
    peanuts: int = OPPONENT_PEANUTS
    xp: int = OPPONENT_XP
    stubs: int = OPPONENT_STUBS
    reward: dd_programs.Reward = BRONZE_PACK
    enemy_type: int = 1
    outs: int = 3


ENCOUNTERS = {
    OPPONENT_SPACE: Encounter(MOMENT_ID, SITUATION_ID, OPPONENT_TITLE, (XBH, RUN)),
    SECOND_OPPONENT_SPACE: Encounter(SECOND_MOMENT_ID, SECOND_SITUATION_ID, 'Opponent Challenge', (XBH,)),
    CLEVELAND_OPPONENT_SPACE: Encounter(CLEVELAND_MOMENT_ID, CLEVELAND_SITUATION_ID, 'Opponent Challenge',
                                       (RUN,), CLEVELAND, LIFE_LINE_ID, 41, 137, 0),
    BOSS_SPACE: Encounter(BOSS_MOMENT_ID, BOSS_SITUATION_ID, 'Showdown vs. Feller',
                          (LEAD,), club=CLEVELAND, perk=DOWN_BUT_NOT_OUT_ID, peanuts=38,
                          xp=0, stubs=0, reward=SILVER_PACK, enemy_type=2, outs=9),
}
MISSIONS = {entry.mission: entry for entry in ENCOUNTERS.values()}
SITUATIONS = {entry.situation: entry for entry in ENCOUNTERS.values()}
TREASURE_STUBS = 50
SWEEPER_COOLDOWN = 2
SWEEPER_PENALTY = 50


def integer(params, key, default):
    value = params.get(key, default)
    if isinstance(value, bool) or isinstance(value, float) and not value.is_integer():
        raise ValueError(f'Invalid Diamond Quest {key}.')
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f'Invalid Diamond Quest {key}.') from exc


def stadiums(quest):
    clubs = dict(list(STADIUMS.items())[:quest.stadium_count])
    if quest.id == GRICH_QUEST_ID:
        clubs[SECOND_STADIUM_SPACE] = (CLEVELAND, CLEVELAND, 'Guardians', 'Cleveland')
    return clubs


def fresh_run(sequence=0, challenge_id=QUEST_ID, peanuts=0):
    return dict(challenge_id=challenge_id, space=START_SPACE, sweeper_space=SWEEPER_START,
                remaining_moves=0, peanuts=peanuts, earned_peanuts=0, earned_xp=0, earned_stubs=0,
                visited=[START_SPACE], stadiums_defeated=[],
                roll_count=0, last_move=None, space_grants=[], perks=[], yip=False, yip_expired=False,
                purchased=False, sweeper_cooldown=0, sweeper_defeated=False,
                sweeper_encounter=None, sequence=sequence, status='active', pending=None,
                treasure=False, encounter_rewards=[], extraction=None, drop_rate_delta=0, stadium_packs={},
                stadium_skill=ROOKIE_SKILL, opponents={}, move_count=0)


def load_run(saved, peanuts):
    if saved is None:
        return None
    run = dict(saved, peanuts=peanuts)
    if 'challenge_id' not in run:
        run.update(challenge_id=QUEST_ID, perks=[], opponents={}, encounter_rewards=[])
        if run.pop('perk', False):
            run['perks'].append(CART_PERK_ID if run['purchased'] else PERK_ID)
        status = run.pop('opponent_status', None)
        if status:
            run['opponents'][str(OPPONENT_SPACE)] = status
    if run['sweeper_space'] not in SWEEPER_PATH:
        run['sweeper_space'] = SWEEPER_PATH[min(run['move_count'], len(SWEEPER_PATH) - 1)]
    encounter = run['sweeper_encounter']
    if encounter is not None and 'armed' not in encounter:
        settled = encounter.get('penalty') or encounter.get('cooldown')
        run['sweeper_encounter'] = (dict(armed=True, outcome='lost', space=run['space'])
                                    if settled else dict(armed=False))
    return run


def saved_peanuts(state):
    return state.get('diamond_quest_peanuts', (state.get('diamond_quest') or {}).get('peanuts', 0))


def start_run(dd, current, challenge_id):
    state = dd.state
    parked = dict(state.get('diamond_quest_parked', {}))
    peanuts = saved_peanuts(state)
    if current is not None and current['status'] == 'active':
        parked[str(current['challenge_id'])] = current
    run = load_run(parked.pop(str(challenge_id), None), peanuts)
    sequence = state.get('diamond_quest_sequence', 0)
    if run is None:
        sequence += 1
        run = fresh_run(sequence, challenge_id, peanuts)
    dd.save(dict(state, diamond_quest_sequence=sequence, diamond_quest=run,
                 diamond_quest_parked=parked, diamond_quest_peanuts=peanuts))


def add_perk(run, perk_id):
    if perk_id not in run['perks']:
        run['perks'].append(perk_id)


def perk_or_yip(node, parent, tag, item_id=PERK_ID):
    fields = {}
    texture = ''
    if tag == 'yip':
        if item_id == NERVE_ID:
            name, effect = 'Losing Your Nerve', 'Ludicrously DECREASED Pitch Accuracy'
            fields.update(games_remaining=1)
        else:
            item_id = YIP_ID
            name, effect = 'Local Nerves', 'A local quest effect.'
    else:
        name, effect = PERKS[item_id]
        # Native perk cards suppress both badges with -1 rather than ownership counts.
        fields.update(quantity_tab_index=-1, no_sell=-1)
        if icon := PERK_ICONS.get(item_id):
            texture = f'perks_icon_dq_{icon}'
    return node(parent, tag, id=item_id, type_id=8 if tag == 'perk' else 0, series_id=0, rarity_id=0,
                quick_sell_value=0, is_discovered=1, name=name, description=effect, texture_name=texture,
                behavior=0, behavior2=0, strength=0, strength2=0, active_counts=0,
                active_runner_situation=0, active_score=0, active_score_parameter=0,
                active_outs=0, active_game_type=0, active_situation=0,
                active_comparison=0, active_comparison_parameter=0, **fields)


def reward_spec(dd, reward, locked=False):
    item = dd_programs.resolve(dd, reward.value) if reward.kind == 'card' else reward.value
    return reward.kind, item, locked


def quest_definition(dd, node, parent, quest, run, *, active_effects=False, reward_space=None):
    clubs = stadiums(quest)
    restrictions = {
        26602: 'No Restrictions; Wood & Bichette: No Sell',
        26618: 'No Restrictions; Anderson & Broxton: No Sell',
    }.get(quest.id, 'No Restrictions')
    challenge = node(parent, 'challenge', id=quest.id, map_id=quest.id, name=quest.name,
                     description='Win a stadium game and escape, or keep going for another reward.',
                     squad_type=restrictions, started=int(run is not None and run['status'] == 'active'),
                     coachs_run_id=run['sequence'] if run else 0, num_stadiums=len(clubs),
                     perks_purchased=int(run is not None and run['purchased']))
    rewards = node(challenge, 'rewards')
    render_reward(dd, node, rewards, 'guaranteed_reward', reward_spec(dd, SHOW_PACK))
    for tag, tier in (('base_card', quest.rare_rewards), ('rare_card', quest.epic)):
        if reward_space is not None:
            tier = (tier[list(clubs).index(reward_space)],)
        for reward, count in Counter(tier).items():
            spec = reward_spec(dd, reward, tag == 'rare_card' and quest.no_sell)
            render_reward(dd, node, rewards, tag, spec, count=count)
    stadium_odds(node, challenge, 'difficulties', odds(quest, run), selector=True)
    teams = node(node(challenge, 'stadiums'), 'teams')
    for (space, (club, stadium_id, name, location)), rare, epic in zip(
            clubs.items(), quest.rare_rewards, quest.epic, strict=True):
        stadium = node(teams, 'team', space_index=space, id=club, stadium_id=stadium_id,
                       name=name, location=location)
        render_reward(dd, node, node(stadium, 'base_cards'), 'item', reward_spec(dd, rare))
        render_reward(dd, node, node(stadium, 'rare_cards'), 'item', reward_spec(dd, epic, quest.no_sell))
    # The client draws from each encounter list without matching space_index.
    for tag, fallback in (('opponents', OPPONENT_SPACE), ('mini_bosses', BOSS_SPACE)):
        group = node(challenge, tag)
        space = run['space'] if run is not None else fallback
        encounter = ENCOUNTERS.get(space)
        if encounter is None or encounter.enemy_type != ENCOUNTERS[fallback].enemy_type:
            space, encounter = fallback, ENCOUNTERS[fallback]
        node(node(group, 'moments'), 'moment', id=encounter.mission, space_index=space)
        node(node(group, 'teams'), 'team', id=encounter.club, stadium_id=encounter.club,
             name='Guardians' if encounter.club == CLEVELAND else 'Tigers')
        render_reward(dd, node, node(group, 'rewards'), 'reward', reward_spec(dd, encounter.reward), drop_rate=100)
    perks = node(challenge, 'perks')
    yips = node(challenge, 'yips')
    for item_id in run['perks'] if active_effects else PERKS:
        perk_or_yip(node, perks, 'perk', item_id)
    if not active_effects or run['yip']:
        perk_or_yip(node, yips, 'yip')
    if active_effects and run.get('zone_yip'):
        perk_or_yip(node, yips, 'yip', NERVE_ID)
    sweeper = node(challenge, 'zone_sweepers', name=SWEEPER_NAME)
    node(sweeper, 'rewards')
    node(node(sweeper, 'teams'), 'team', id=YANKEES, stadium_id=YANKEES, name='Yankees')
    perk_or_yip(node, node(sweeper, 'zone_sweeper_yips'), 'yip', NERVE_ID)
    perk_or_yip(node, node(sweeper, 'zone_sweeper_perks'), 'perk')
    return challenge


def board(dd, node, response, run):
    state = run if run is not None else fresh_run(peanuts=saved_peanuts(dd.state))
    quest = QUESTS[state['challenge_id']]
    clubs = stadiums(quest)
    visited = set(state['visited'])
    words = [
        (SPACE_ACTIVE if space in PLAYABLE_SPACES else 0)
        | (SPACE_VISITED if space in visited else 0)
        | (SPACE_STARTING_POINT if space == START_SPACE else 0)
        | (SPACE_STADIUM if space in clubs else 0)
        | ((SWEEPER_PATH.index(space) + 1) << 12 if space in SWEEPER_PATH else 0)
        | TILE_TYPES.get(space, 0)
        for space in range(len(BOARD_COORDINATES))
    ]
    defeated = state['stadiums_defeated']
    treasure_count = int(state['treasure']) + len(banked_rewards(state))
    row = node(node(response, 'coachs_runs'), 'coachs_run', id=state['sequence'], challenge_id=quest.id,
               coachs_run_id=state['sequence'],
               map_id=quest.id, max_spaces=len(words), bits=','.join(map(str, words)),
               STARTING_SPACE_ID=START_SPACE, SWEEPER_STARTING_SPACE=SWEEPER_START,
               current_space=state['space'], current_sweeper_space=state['sweeper_space'],
               remaining_moves=state['remaining_moves'], peanuts=state['peanuts'],
               zone_sweeper_state=int(not state['sweeper_cooldown'] and not state['sweeper_defeated']),
               sweeper_cooldown=state['sweeper_cooldown'], sweeper_defeated=int(state['sweeper_defeated']),
               sweeper_peanut_penalty=SWEEPER_PENALTY, uncover_progress=discovered(state),
               earned_peanuts=state.get('earned_peanuts', 0), earned_xp=state.get('earned_xp', 0),
               earned_stubs=state.get('earned_stubs', 0), num_stadiums=len(clubs),
               num_stadiums_defeated=len(defeated), in_stadium_flow=int(state['pending'] is not None),
               treasure_count=treasure_count, drop_rate_delta=state['drop_rate_delta'],
               is_current_stadium_defeated=int(state['space'] in defeated),
               stadiums_defeated=','.join(map(str, defeated)))
    quest_definition(dd, node, row, quest, run)
    perk_or_yip(node, node(row, 'possible_perks'), 'perk', state.get('presentation_perk', PERK_ID))
    if state['yip']:
        perk_or_yip(node, node(row, 'possible_yips'), 'yip')
    perk_or_yip(node, node(row, 'zone_sweeper_yips'), 'yip', NERVE_ID)
    inventory = node(row, 'perk_inventory')
    for item_id in state['perks']:
        perk_or_yip(node, inventory, 'perk', item_id)
    for name, active, nerve in (('yip_inventory', state['yip'], state.get('zone_yip')),
                                ('expired_yips', state['yip_expired'], state.get('zone_yip_expired'))):
        container = node(row, name)
        if active:
            perk_or_yip(node, container, 'yip')
        if nerve:
            perk_or_yip(node, container, 'yip', NERVE_ID)


def adjacent(source, target):
    if source not in PLAYABLE_SPACES or target not in PLAYABLE_SPACES:
        return False
    col1, row1 = BOARD_COORDINATES[source]
    col2, row2 = BOARD_COORDINATES[target]
    return abs(col1 - col2) + abs(row1 - row2) == 1


def sweeper_pending(run):
    encounter = run['sweeper_encounter']
    return encounter is not None and 'outcome' not in encounter


def check_sweeper_encounter(run):
    if (run['space'] == run['sweeper_space'] and not run['sweeper_cooldown']
            and not run['sweeper_defeated'] and run['sweeper_encounter'] is None):
        run['sweeper_encounter'] = dict(armed=False)


def roll(run):
    if run['remaining_moves']:
        return
    value = ROLLS[run['roll_count'] % len(ROLLS)]
    run.update(remaining_moves=value, roll_count=run['roll_count'] + 1,
               yip_expired=run['yip'], yip=value == 1)
    if value == 6:
        add_perk(run, PERK_ID)
        run['presentation_perk'] = PERK_ID
    if run['sweeper_cooldown']:
        run['sweeper_cooldown'] -= 1
        if not run['sweeper_cooldown']:
            run.update(sweeper_space=SWEEPER_START, sweeper_encounter=None)


def move(run, params):
    source = integer(params, 'current_space_id', -1)
    target = integer(params, 'selected_space_id', -1)
    if run['space'] == target and run['last_move'] == [source, target]:
        return
    if sweeper_pending(run):
        raise ValueError('Play the Zone Sweeper challenge before moving.')
    if source != run['space'] or not adjacent(source, target) or not run['remaining_moves']:
        raise ValueError('Roll and select an adjacent Diamond Quest space.')
    if run['opponents'].get(str(source)) in ('offered', 'forfeit_pending'):
        forfeit_opponent(run)
    run.update(space=target, last_move=[source, target], remaining_moves=run['remaining_moves'] - 1,
               move_count=run['move_count'] + 1)
    run.pop('presentation_perk', None)
    run.pop('boss_roster_armed', None)
    if target not in run['visited']:
        run['visited'].append(target)
    if target == TREASURE_SPACE:
        run['treasure'] = True
    if target == PEANUT_SPACE:
        grant_peanuts(run, PEANUT_TILE_AMOUNT)
    if target in stadiums(QUESTS[run['challenge_id']]):
        run['stadium_skill'] = ROOKIE_SKILL
        run.pop('stadium_innings', None)
    if not run['sweeper_cooldown'] and not run['sweeper_defeated']:
        index = SWEEPER_PATH.index(run['sweeper_space'])
        run['sweeper_space'] = SWEEPER_PATH[min(index + 1, len(SWEEPER_PATH) - 1)]
    check_sweeper_encounter(run)


def move_sweeper(run, params):
    target = integer(params, 'selected_space_id', -1)
    # Movement is settled with the player step. The client's animation can
    # acknowledge either the old or refreshed board without a second step.
    if run['move_count'] == 0 or target not in SWEEPER_PATH:
        raise ValueError('Unknown Diamond Quest sweeper position.')


def credit_peanuts(run, amount):
    run['peanuts'] += amount
    run['earned_peanuts'] = run.get('earned_peanuts', 0) + amount


def grant_peanuts(run, amount):
    space = run['space']
    encounter = run['sweeper_encounter'] or {}
    settled_encounter = run['opponents'].get(str(space)) in ('won', 'lost')
    settled_sweeper = encounter.get('outcome') == 'lost' and encounter.get('space') == space
    settled_stadium = space in run['stadiums_defeated']
    if 0 <= amount <= 0x7fffffff and (settled_encounter or settled_sweeper or settled_stadium):
        return  # The accepted game result already settled the wallet.
    expected = {PEANUT_SPACE: PEANUT_TILE_AMOUNT, MYSTERY_SPACE: MYSTERY_PEANUT_AMOUNT}.get(space)
    if amount != expected:
        raise ValueError('No matching Diamond Quest peanut grant.')
    if space not in run['space_grants']:
        run['space_grants'].append(space)
        credit_peanuts(run, amount)


def sweeper_action(run, method, params):
    encounter = run['sweeper_encounter'] or {}
    if encounter.get('outcome') != 'lost':
        raise ValueError('Finish the Zone Sweeper challenge before applying its penalty.')
    if method == 'deduct_peanuts' and integer(params, 'peanut_percentage', -1) != SWEEPER_PENALTY:
        raise ValueError('Invalid Diamond Quest sweeper penalty.')


def expire_game_penalty(run):
    run['zone_yip_expired'] = run.pop('zone_yip', False)


def concessions(node, response, run):
    cart = node(response, 'coachs_cart', peanuts=run['peanuts'])
    offer = node(cart, 'concession', id=CONCESSION_ID, cost=CONCESSION_COST,
                 purchased=int(run['purchased']), name='Local Scout', description='A local quest perk.')
    perk_or_yip(node, offer, 'item', CART_PERK_ID)


def purchase(run, params):
    if integer(params, 'concession_id', -1) != CONCESSION_ID or integer(params, 'cost', -1) != CONCESSION_COST:
        raise ValueError('Unknown Diamond Quest concession or price.')
    if run['purchased']:
        return
    if run['space'] != CART_SPACE or run['peanuts'] < CONCESSION_COST:
        raise ValueError('Visit the cart with enough peanuts.')
    run.update(peanuts=run['peanuts'] - CONCESSION_COST, purchased=True)
    add_perk(run, CART_PERK_ID)


def stadium_ready(run):
    return (run['status'] == 'active' and run['space'] in stadiums(QUESTS[run['challenge_id']])
            and run['space'] not in run['stadiums_defeated'] and not sweeper_pending(run))


def shift_rates(rates, modifier):
    return [[max(0, min(100, rate + modifier)) for rate in row] for row in rates]


def odds(quest, run):
    base = ODDS_TABLES[quest.table]
    if run is None:
        return base
    if 'odds' in run:
        return run['odds']
    return shift_rates(base, run['drop_rate_delta'])


def adjust_odds(run, modifier):
    run['odds'] = shift_rates(odds(QUESTS[run['challenge_id']], run), modifier)
    run['drop_rate_delta'] += modifier


def stadium_odds(node, challenge, tag, rates, *, selector=False):
    levels = node(challenge, tag)
    for skill, (name, (rare, epic)) in enumerate(zip(DIFFICULTIES, rates, strict=True), ROOKIE_SKILL):
        # The native base/rare slots are labeled Rare/Epic in the frontend.
        row = node(levels, 'difficulty', id=skill, skill_level=skill, name=name, base_drop_rate=rare,
                   rare_drop_rate=epic)
        if selector:
            row.attrib.update({SELECTOR_RARE_RATE: str(rare), SELECTOR_EPIC_RATE: str(epic)})


def stadium_awards(dd, game_uuid, run):
    quest = QUESTS[run['challenge_id']]
    stadium_index = list(STADIUMS).index(run['space'])
    awards = [reward_spec(dd, SHOW_PACK)]
    rolls = sha256(UUID(game_uuid).bytes).digest()
    rates = odds(quest, run)[run['stadium_skill'] - ROOKIE_SKILL]
    for reward, locked, rate, offset in zip(
            (quest.rare_rewards[stadium_index], quest.epic[stadium_index]),
            (False, quest.no_sell), rates, (0, 8), strict=True):
        if int.from_bytes(rolls[offset:offset + 8], 'little') % 100 < rate:
            awards.append(reward_spec(dd, reward, locked))
    return list(reversed(awards))


def stadium_innings():
    guarded_override = (os.environ.get('SHOW26_DQ_TEST_STADIUM_INNINGS') == '1'
                        and os.environ.get('LAUNCH_INPUT_GUARD') == '1'
                        and os.environ.get('APS5_PAD_FILE_ONLY') == '1')
    return 1 if guarded_override else STADIUM_INNINGS


def game_options(dd, params):
    saved = load_run(dd.state.get('diamond_quest'), saved_peanuts(dd.state))
    if saved and saved['status'] == 'active' and sweeper_pending(saved):
        encounter = saved['sweeper_encounter']
        if not encounter.get('armed'):
            armed = dict(saved, sweeper_encounter=dict(encounter, armed=True))
            dd.save(dict(dd.state, diamond_quest=armed))
        return DIFFICULTIES[0], SWEEPER_INNINGS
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
    innings = saved.get('stadium_innings', stadium_innings()) if saved else stadium_innings()
    return DIFFICULTIES[skill - ROOKIE_SKILL], innings


def difficulties(dd, node, response, run, params):
    enemy = integer(params, 'type', 0)
    spot = run['space']
    key = str(spot)
    quest = QUESTS[run['challenge_id']]
    encounter = ENCOUNTERS.get(spot)
    if enemy == 0 and stadium_ready(run):
        club, stadium, title, _ = stadiums(quest)[spot]
        criteria = ('Defeat the opposing team.',)
    elif enemy == 3 and run['status'] == 'active' and sweeper_pending(run):
        club = stadium = YANKEES
        title = 'Yankees'
        criteria = ('Defeat opponent in a 3-inning game.',)
    elif (encounter is not None and enemy == encounter.enemy_type and run['status'] == 'active'
          and run['pending'] is None and not sweeper_pending(run)
          and run['opponents'].get(key) in (None, 'offered')
          and integer(params, 'moment_id', encounter.mission) == encounter.mission):
        run['opponents'][key] = 'offered'
        club = stadium = encounter.club
        title = 'Mini Boss Showdown' if enemy == 2 else 'Opponent Challenge'
        criteria = tuple(goal[2] for goal in encounter.goals)
    else:
        raise ValueError('Select an available Diamond Quest encounter.')
    challenge = quest_definition(dd, node, response, quest, run, active_effects=True,
                                 reward_space=spot if enemy == 0 else None)
    challenge.set('type', str(enemy))
    node(challenge, 'team', id=club, stadium_id=stadium, name=title)
    if enemy == 3:
        challenge.attrib.update(innings=str(SWEEPER_INNINGS), forfeit_allowed='0')
    node(challenge, 'drop_rate_mods', quit_mod=abs(FORFEIT_MOD), win_mod=WIN_MOD, win_bonus_mod=BONUS_WIN_MOD,
         **{ENCOUNTER_BONUS_MOD: BONUS_WIN_MOD})
    if enemy in (1, 2):
        stadium_odds(node, challenge, 'forfeit_preview', shift_rates(odds(quest, run), FORFEIT_MOD))
    treasure = node(challenge, 'rewards_earned')
    for spec in banked_rewards(run):
        render_reward(dd, node, treasure, 'reward', spec, amount=1)
    goals = node(response, 'goals')
    for criterion in criteria:
        node(goals, 'criteria', desc=criterion)


def forfeit_opponent(run, *, tentative=False):
    key = str(run['space'])
    if run['opponents'][key] != 'forfeit_pending':
        if tentative:
            run['before_forfeit_odds'] = [list(row) for row in odds(QUESTS[run['challenge_id']], run)]
        adjust_odds(run, FORFEIT_MOD)
    if not tentative:
        run.pop('before_forfeit_odds', None)
    run['opponents'][key] = 'forfeit_pending' if tentative else 'forfeited'


def moment_scoped(route, params):
    if route == 'singles_mission.view_missions_by_ids':
        return any(str(key) in str(params.get('moment_ids', '')).split(',') for key in MISSIONS)
    if route == 'singles_mission.view_situations':
        return any(str(key) in str(params.get('situation_ids', '')).split(',') for key in SITUATIONS)
    if route == 'singles_mission.view_teams':
        return str(MOMENT_TEAM_ID) in str(params.get('team_ids', '')).split(',')
    return route == 'singles_mission.score_post' and str(params.get('mission_id', '')) in map(str, MISSIONS)


def moment_reply(dd, response, route, params, node):
    saved = dd.state or {}
    quest_id = (saved.get('diamond_quest') or {}).get('challenge_id', QUEST_ID)
    if route == 'singles_mission.view_missions_by_ids':
        group = node(response, 'SinglesMissionSet', set_id=quest_id)
        for encounter in MISSIONS.values():
            mission_id = encounter.mission
            if str(mission_id) not in str(params.get('moment_ids', '')).split(','):
                continue
            options = json.loads(dd_moments.options(MOMENT_TEAM_ID, situation_id=encounter.situation))
            entry = options['OptionsList'][0]
            entry['GameplaySetupData'].update(NumInnings=1, HittingDifficulty='1', PitchingDifficulty='1',
                                              Stadium=str(encounter.club))
            entry['OpponentTeamData']['TeamId'] = encounter.club
            entry['DurationData']['Value'] = encounter.outs
            if mission_id == MOMENT_ID:
                entry['StartingSituationData'].update(secondBase=7, thirdBase=8)
            result = json.dumps(dict(stat_binder=0, stat_conditions=[
                dict(mode='batting', field=field, condition='>=', value=1, id=index,
                     pre=prefix, post=unit + 's', post_singular=unit)
                for index, field, _, prefix, unit in encounter.goals
            ]))
            node(group, 'SinglesMission', Id=mission_id, GroupId=quest_id, SetsId=quest_id,
                 Name=encounter.name, Description=' '.join(goal[2] for goal in encounter.goals), NumGames=1, Repeatable='false',
                 StartDate=0, EndDate=0, Order=0, Large_Texture=dd_moments.TEXTURE,
                 UnlockCriteriaInitialState=dd_moments.AVAILABLE, UnlockCriteriaType=0,
                 UnlockCriteriaDesc='', UnlockCriteriaDetail='{}', BuyInCostStubs=0, BuyInCostTix=0,
                 WinningCriteriaType=0, WinningCriteriaDetail=result, LosingCriteriaType=0,
                 LosingCriteriaDetail='{}', PerGameOptions=json.dumps(options), RewardsXp=encounter.xp,
                 RewardsStubs=encounter.stubs, RewardsItem=0, RewardsItemQty=0, RewardsTix=0,
                 RewardsItemNoSell='false', NumRepeats=0, Timed='false', TimeText='', ShowBeforeStart='false',
                 UserJerseyTeamId=0, OppJerseyTeamId=encounter.club, UserAbbreviation='LOC',
                 OppAbbreviation='CLE' if encounter.club == CLEVELAND else 'DET')
    elif route == 'singles_mission.view_situations':
        requested = str(params.get('situation_ids', '')).split(',')
        if not params.get('situation_ids'):
            run = saved.get('diamond_quest') or {}
            spot = run.get('space')
            if spot in ENCOUNTERS and run.get('opponents', {}).get(str(spot)) == 'offered':
                requested = [str(ENCOUNTERS[spot].situation)]
        for situation_id, encounter in SITUATIONS.items():
            if str(situation_id) not in requested:
                continue
            runners = encounter.mission == MOMENT_ID
            data = dict(version=1, name=encounter.name, inning=1, inningIsTop=True,
                        scoreCPU=0, scoreUser=0, userIsHome=False, balls=0, strikes=0, outs=0,
                        runnerOnFirst=False, runnerOnSecond=runners, runnerOnThird=runners)
            node(response, 'Situation', id=situation_id, data=json.dumps(data))
    elif route == 'singles_mission.view_teams':
        run = saved.get('diamond_quest') or {}
        if (run.get('space') == BOSS_SPACE and run.get('opponents', {}).get(str(BOSS_SPACE)) == 'offered'
                and not run.get('boss_roster_armed')):
            dd.save(dict(saved, diamond_quest=dict(run, boss_roster_armed=True)))
        dd.view_team(response, team_overrides={'id': MOMENT_TEAM_ID, 'use_dh': 'true', 'jersey_team_id': 0})
    else:
        won, data = record_moment(dd, params)
        return_state = dd_moments.COMPLETE if won else 0
        node(response, 'SinglesMissionProgress', state=return_state, games_completed=int(won),
             data=json.dumps(data), result_bzyyv77=0)


def boss_roster(dd, response, club):
    run = dd.state.get('diamond_quest') or {}
    if (club != CLEVELAND or run.get('status') != 'active' or run.get('space') != BOSS_SPACE
            or not run.get('boss_roster_armed')):
        return False
    item = dd_programs.resolve(dd, QUESTS[GRICH_QUEST_ID].epic[1].value)
    if item not in dd.cards:
        return False
    _, cards, squad = dd.clubs[club]
    starters = [item, *squad['starters'][1:]]
    dd.view_team(response, club, cards_override=cards | {item: dd.cards[item]},
                 squad_override=dict(squad, starters=starters))
    return True


def record_moment(dd, params):
    game_uuid = str(params.get('game_uuid', ''))
    outcome = params.get('game_state')
    mission = integer(params, 'mission_id', -1)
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
        if existing.get('mission', MOMENT_ID) != mission or existing['digest'] != digest:
            raise ValueError('Conflicting Diamond Quest Moment result.')
        return existing['won'], data
    run = deepcopy(load_run(dd.state.get('diamond_quest'), saved_peanuts(dd.state)))
    encounter = ENCOUNTERS.get(run['space']) if run is not None else None
    if (encounter is None or encounter.mission != mission or run['status'] != 'active'
            or run['opponents'].get(str(run['space'])) not in ('offered', 'forfeit_pending')):
        raise ValueError('Open the Diamond Quest encounter first.')
    achieved = {row['id'] for row in data['winning_totals'] if row['value'] >= 1 and row['success']}
    won = (outcome == 'FINISHED' and bool(win) and loss == '' and achieved == {goal[0] for goal in encounter.goals}
           and not any(row['success'] for row in data['losing_totals']))
    key = str(run['space'])
    if run['opponents'][key] == 'forfeit_pending':
        run['drop_rate_delta'] -= FORFEIT_MOD
        previous = run.pop('before_forfeit_odds', None)
        if previous is not None:
            run['odds'] = previous
        run['opponents'][key] = 'offered'
    state = deepcopy(dd.state)
    xp = 0
    expire_game_penalty(run)
    run.pop('boss_roster_armed', None)
    if won:
        run['opponents'][key] = 'won'
        # The bonus is recorded; the UUID draw retains the local trigger.
        modifier = BONUS_WIN_MOD if UUID(game_uuid).int % 4 == 0 else WIN_MOD
        adjust_odds(run, modifier)
        credit_peanuts(run, encounter.peanuts)
        add_perk(run, encounter.perk)
        run['presentation_perk'] = encounter.perk
        run['encounter_rewards'].append(reward_spec(dd, encounter.reward))
        if encounter.stubs:
            state['solo_stubs'] = state.get('solo_stubs', 0) + encounter.stubs
            run['earned_stubs'] = run.get('earned_stubs', 0) + encounter.stubs
        xp = dd_progression.advance(state, encounter.xp) if encounter.xp else 0
        run['earned_xp'] = run.get('earned_xp', 0) + xp
    elif outcome == 'FINISHED':
        run['opponents'][key] = 'lost'
    else:
        forfeit_opponent(run)
    state.setdefault('diamond_quest_moment_receipts', {})[game_uuid] = dict(
        won=won, mission=mission, digest=digest, xp=xp, aligned_progress=dd_progression.current(state))
    state.update(diamond_quest=run, diamond_quest_peanuts=run['peanuts'], last_cpu_game=game_uuid)
    dd.save(state)
    return won, data


def report_receipt(state, game_uuid):
    return state.get('diamond_quest_receipts', {}).get(game_uuid)


def reported_skill(report, fallback):
    names = {name.rstrip('.').casefold(): skill
             for skill, name in enumerate(DIFFICULTIES, ROOKIE_SKILL)}
    for line in report.get('log', '').split('^n^'):
        header, sep, value = line.partition(' Difficulty is ')
        if sep and header in ('Hitting', 'Pitching'):
            skill = names.get(value.strip().rstrip('.').casefold())
            if skill is not None:
                return skill
    return fallback


def record_result(dd, report, digest, account_id, account_name, created_at, team_id):
    game_uuid = report['game_uuid']
    if str(UUID(game_uuid)) != game_uuid:
        raise ValueError('Invalid Diamond Quest game UUID.')
    existing = report_receipt(dd.state, game_uuid)
    if existing is not None:
        if existing['digest'] != digest:
            raise ValueError('Conflicting Diamond Quest game report.')
        return 'duplicate'
    run = deepcopy(load_run(dd.state.get('diamond_quest'), saved_peanuts(dd.state)))
    if run is None or run['status'] != 'active':
        raise ValueError('Report does not match a pending Diamond Quest game.')
    sweeper = sweeper_pending(run) and run['sweeper_encounter'].get('armed')
    space = run['space']
    if sweeper:
        opponent, name, location = YANKEES, 'Yankees', 'New York'
        skill, scheduled = ROOKIE_SKILL, (SWEEPER_INNINGS,)
    elif stadium_ready(run) and run['pending'] == space:
        opponent, _, name, location = stadiums(QUESTS[run['challenge_id']])[space]
        skill = reported_skill(report, run['stadium_skill'])
        scheduled = (run['stadium_innings'],) if 'stadium_innings' in run else (1, 3)
    else:
        raise ValueError('Report does not match a pending Diamond Quest game.')
    teams = report['teams']
    local_side = 'home' if teams['home'] == team_id else 'away'
    cpu_side = 'away' if local_side == 'home' else 'home'
    if (teams != {local_side: team_id, cpu_side: opponent}
            or report['players'] != {local_side: account_id, cpu_side: 0}
            or report['outcome'] not in ('FINISHED', 'QUIT', 'QUIT_ON')
            or report['scheduled'] not in scheduled):
        raise ValueError('Report does not match the pending Diamond Quest game.')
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
    expire_game_penalty(run)
    run['pending'] = None
    if sweeper:
        run['sweeper_encounter'].update(outcome='won' if won else 'lost', space=space)
        if won:
            run['sweeper_defeated'] = True
        else:
            if report['outcome'] == 'FINISHED':
                credit_peanuts(run, SWEEPER_GAME_PEANUTS)
            wallet = run['peanuts']
            run.update(peanuts=wallet - wallet * SWEEPER_PENALTY // 100,
                       zone_yip=True, zone_yip_expired=False, sweeper_cooldown=SWEEPER_COOLDOWN)
    elif won:
        run['stadium_skill'] = skill
        run['stadiums_defeated'].append(space)
        run['stadium_packs'][str(space)] = stadium_awards(dd, game_uuid, run)
        credit_peanuts(run, STADIUM_WIN_PEANUTS)
    else:
        run.update(status='lost', treasure=False, stadium_packs={}, encounter_rewards=[])
    receipt = dict(digest=digest, created_at=created_at, teams=teams, mode='Diamond Quest',
                   sub_mode=SUB_MODE, run_id=run['sequence'], space=space, won=won,
                   skill_level=skill, skill_name=DIFFICULTIES[skill - ROOKIE_SKILL],
                   encounter='sweeper' if sweeper else 'stadium',
                   **{key: report[key] for key in ('outcome', 'scheduled', 'totals', 'line_score')})
    state = deepcopy(dd.state)
    state.update(diamond_quest=run, diamond_quest_peanuts=run['peanuts'])
    state.setdefault('diamond_quest_receipts', {})[game_uuid] = receipt
    state['last_cpu_game'] = game_uuid
    before_xp = dd_progression.current(state)['xp']
    dd_progression.record_game(state, report, local_side, mode='Diamond Quest', dd=dd)
    receipt['aligned_progress'] = dd_progression.current(state)
    receipt['xp'] = receipt['aligned_progress']['xp'] - before_xp
    run['earned_xp'] = run.get('earned_xp', 0) + receipt['xp']
    dd.save(state)
    return 'accepted'


def render_reward(dd, node, parent, tag, spec, *, count=1, owned_id=None, **attrs):
    kind, item, locked = spec
    if kind == 'pack':
        face = dd_programs.blank_pack(dd, node, parent, item, count=count, no_sell=locked)
        if owned_id is not None:
            face.set('id', str(owned_id))
            face.set('item_id', str(owned_id))
            if dd_economy.PACKS[item].is_choice:
                face.set('item_draft_pack_id', str(owned_id))
    else:
        face = dd_economy.profile_item(node, parent, dd_economy.item_fields(dd, item), count, locked)
    if tag == 'item':
        return face
    fields = dict(face.attrib, stubs=0, xp=0, item_quantity=count)
    fields.update(attrs)
    row = node(parent, tag, **fields)
    parent.remove(face)
    row.append(face)
    return row


def reward_breakdown(dd, node, response, quest, run):
    challenge = quest_definition(dd, node, response, quest, run)
    challenge.set('win_rule', 'A win lets you leave with your treasure or play on.')
    challenge.set('loss_rule', 'A loss ends the quest and forfeits your treasure.')
    goals = node(challenge, 'goals')
    keeps_rewards = run is not None and run['status'] in ('active', 'finished')
    if run is not None:
        challenge.attrib.update(earned_peanuts=str(run.get('earned_peanuts', 0)),
                                earned_xp=str(run.get('earned_xp', 0)),
                                earned_stubs=str(run.get('earned_stubs', 0)),
                                uncover_progress=str(discovered(run)),
                                treasure_count=str(int(run['treasure']) + len(banked_rewards(run))))
    for space in stadiums(quest):
        won = keeps_rewards and space in run['stadiums_defeated']
        render_reward(dd, node, goals, 'goal', reward_spec(dd, SHOW_PACK), id=space, complete=int(won))
    node(goals, 'goal', id=TREASURE_ID, name='Extract the local treasure',
         complete=int(keeps_rewards and run['treasure']), stubs=TREASURE_STUBS, xp=0, item_id=0)
    earned = node(challenge, 'rewards_earned')
    if run is not None and run['status'] == 'active':
        for spec in banked_rewards(run):
            render_reward(dd, node, earned, 'reward', spec, amount=1)
    if run is not None and run['extraction'] is not None:
        extraction = run['extraction']
        for owned, spec in extraction.get('rewards', ()):
            render_reward(dd, node, earned, 'reward', spec, owned_id=owned, amount=1)
        for owned, product in extraction.get('packs', ()):  # Existing extraction receipts.
            render_reward(dd, node, earned, 'reward', ('pack', product, False), owned_id=owned, amount=1)
        if extraction['stubs']:
            node(earned, 'reward', id=TREASURE_ID, name='Local treasure', stubs=extraction['stubs'],
                 amount=extraction['stubs'], xp=0, item_id=0)


def discovered(run):
    return min(100, 2 * (1 + run['move_count']))


def banked_rewards(run):
    banked = []
    for space in reversed(run['stadiums_defeated']):
        for spec in run['stadium_packs'].get(str(space), ()):
            banked.append(('pack', spec, False) if isinstance(spec, int) else spec)
    banked.extend(reversed(run['encounter_rewards']))
    return banked


def extract(dd, run):
    if run['extraction'] is not None:
        return
    if run['status'] != 'active' or run['space'] not in run['stadiums_defeated'] or run['pending'] is not None:
        raise ValueError('Win a Diamond Quest stadium before extracting.')
    stubs = TREASURE_STUBS if run['treasure'] else 0
    state = deepcopy(dd.state)
    state.update(diamond_quest=run, solo_stubs=state.get('solo_stubs', 0) + stubs)
    rewards = []
    for kind, item, locked in banked_rewards(run):
        if kind == 'pack':
            owned = int(dd_economy.give_packs(state, item, no_sell=locked))
        else:
            owned = item
            dd_economy.give_item(state, item, no_sell=locked)
        rewards.append([owned, [kind, item, locked]])
    run.update(status='finished', extraction=dict(rewards=rewards, stubs=stubs))
    dd.save(state)


def note_squad_selection(dd, params):
    # The client requests this lineup on a new selection, but not on the
    # update_active it sends when returning from a completed stadium loss.
    run = dd.state.get('diamond_quest') or {}
    if (run.get('status') == 'lost'
            and str(params.get('coachs_run_id')) == str(run.get('challenge_id', QUEST_ID))):
        dd._diamond_quest_selection = run['sequence']


def retire(dd, saved, params):
    current_id = saved['challenge_id'] if saved is not None else QUEST_ID
    selected = integer(params, 'selected_challenge_id', current_id)
    if selected not in QUESTS:
        raise ValueError('Unknown Diamond Quest.')
    parked = dict(dd.state.get('diamond_quest_parked', {}))
    target = saved if selected == current_id else parked.get(str(selected))
    if target is None or target['status'] not in ('active', 'lost'):
        return
    if integer(params, 'coachs_run_id', target['sequence']) != target['sequence']:
        return
    end_reason = integer(params, 'end_reason', 0)
    if end_reason == 1 and target['status'] != 'lost' and target['pending'] is None:
        return
    if selected != current_id:
        del parked[str(selected)]
        dd.save(dict(dd.state, diamond_quest_parked=parked))
        return
    dd.save(dict(dd.state, diamond_quest_peanuts=saved['peanuts'],
                 diamond_quest=dict(saved, status='abandoned', pending=None, end_reason=end_reason,
                                    treasure=False, stadium_packs={}, encounter_rewards=[])))


def reply(dd, response, route, params, node):
    method = route.split('.', 1)[1]
    saved = load_run(dd.state.get('diamond_quest'), saved_peanuts(dd.state))
    if method == 'view_challenges':
        challenges = node(response, 'challenges', intro_complete=1)
        clubs = {club: name for quest in QUESTS.values() for club, _, name, _ in stadiums(quest).values()}
        selected_club = integer(params, 'filter_team_id', -1)
        parked = dd.state.get('diamond_quest_parked', {})
        for quest in QUESTS.values():
            if selected_club in (-1, *(stadium[0] for stadium in stadiums(quest).values())):
                run = saved if saved is not None and saved['challenge_id'] == quest.id else parked.get(str(quest.id))
                quest_definition(dd, node, challenges, quest, run)
        filters = node(response, 'team_filters')
        for club, name in clubs.items():
            node(filters, 'team', id=club, name=name)
        return True
    if method == 'view':
        board(dd, node, response, saved)
        return True
    if method == 'view_rewards':
        quest_id = integer(params, 'challenge_id', saved['challenge_id'] if saved else QUEST_ID)
        if quest_id not in QUESTS:
            raise ValueError('Unknown Diamond Quest.')
        run = saved if saved and saved['challenge_id'] == quest_id else dd.state.get('diamond_quest_parked', {}).get(str(quest_id))
        reward_breakdown(dd, node, response, QUESTS[quest_id], run)
        return True
    if method == 'restart':
        retire(dd, saved, params)
        return True
    if method == 'update_active':
        current_id = saved['challenge_id'] if saved is not None else QUEST_ID
        challenge_id = integer(params, 'challenge_id', current_id)
        if challenge_id not in QUESTS:
            raise ValueError('Unknown Diamond Quest.')
        if saved is None or current_id != challenge_id:
            start_run(dd, saved, challenge_id)
        elif saved['status'] in ('abandoned', 'finished') or (
                saved['status'] == 'lost' and getattr(dd, '_diamond_quest_selection', None) == saved['sequence']):
            start_run(dd, saved, challenge_id)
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
        difficulties(dd, node, response, run, params)
    elif method == 'enter_stadium_game':
        if sweeper_pending(run):
            run['sweeper_encounter']['armed'] = True
        elif stadium_ready(run):
            if run['pending'] is None:
                run.update(pending=run['space'], stadium_innings=stadium_innings())
        elif run['space'] not in run['stadiums_defeated']:
            raise ValueError('Select the local Diamond Quest stadium.')
    elif method == 'score_post':
        if (run['opponents'].get(str(run['space'])) == 'offered'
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
        if sweeper_pending(run):
            raise ValueError('Play the Zone Sweeper challenge before rolling.')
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
        item_id = integer(params, 'treasure_id', -1)
        from_chest = item_id == TREASURE_ID and run['treasure']
        encounter = ENCOUNTERS.get(run['space'])
        from_encounter = (encounter is not None and item_id == encounter.reward.value
                          and run['opponents'].get(str(run['space'])) == 'won')
        if not (from_chest or from_encounter):
            raise ValueError('No matching Diamond Quest treasure.')
    elif method == 'grant_perk':
        if integer(params, 'perk_id', -1) not in run['perks']:
            raise ValueError('No matching local Diamond Quest perk.')
    elif method == 'give_yip':
        item_id = integer(params, 'yip_id', -1)
        local_yip = item_id == YIP_ID and (run['yip'] or run['yip_expired'])
        zone_yip = item_id == NERVE_ID and (run.get('zone_yip') or run.get('zone_yip_expired'))
        if not (local_yip or zone_yip):
            raise ValueError('No matching Diamond Quest penalty.')
    elif method == 'view_concessions':
        concessions(node, response, run)
    elif method == 'purchase':
        purchase(run, params)
    else:
        return False
    if run != saved:
        dd.save(dict(dd.state, diamond_quest=run, diamond_quest_peanuts=run['peanuts']))
    return True
