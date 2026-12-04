"""Recorded Show 26 XP path and Starter Program content."""

from bisect import bisect_right
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass

import dd_economy as economy
from dd_gameplay_xp import report_xp


XP_PATH = 26026
STARTER = 26027
BONUS_INTERVAL = 30000
GAMEPLAY_XP = 50  # Local fallback credit for finished games without verified native stats.
# The track's PROGRESS_SUBTITLE query uses this XML key (hash 0x9d6f7654).
TRACK_CURRENCY = 'progress_currency_paap5ap5_j1_'
CURRENCY_XP, CURRENCY_AFFINITY, CURRENCY_STARS = 0, 1, 2


@dataclass(frozen=True)
class Reward:
    kind: str
    value: int

    @property
    def name(self):
        if self.kind == 'pack':
            return economy.PACKS[self.value].name
        if self.kind == 'card':
            name, series, rank, _ = economy.REWARD_CARDS[self.value]
            return f'{rank} {name} ({series})'
        if self.kind == 'item':
            return economy.ITEMS[self.value][0]
        return f'{self.value:,} {"Stubs" if self.kind == "stubs" else "XP"}'


P = lambda product: Reward('pack', product)
C = lambda item: Reward('card', item)
I = lambda item: Reward('item', item)
S = lambda amount: Reward('stubs', amount)
X = lambda amount: Reward('xp', amount)

XP_LEVELS = (
    (3000, P(economy.NOW_LATER)),
    (7500, P(economy.BALLIN)),
    (12500, P(economy.SHOW_PACK)),
    (17500, S(500)),
    (22500, P(economy.NOW_LATER)),
    (27500, C(68869)),
    (32500, S(500)),
    (37500, P(economy.SHOW_PACK)),
    (42500, P(economy.BALLIN)),
    (50000, P(economy.REWIND)),
    (57500, P(economy.NOW_LATER)),
    (65000, C(68930)),
    (72500, S(1000)),
    (80000, P(economy.BALLIN)),
    (87500, P(economy.FINEST)),
    (95000, C(68543)),
    (102500, P(economy.NOW_LATER)),
    (110000, P(economy.HEADLINERS)),
    (117500, P(economy.BALLIN)),
    (125000, S(1000)),
    (132500, P(economy.LIVE88)),
    (140000, C(69709)),
    (150000, P(economy.NOW_LATER)),
    (160000, S(1000)),
    (170000, P(economy.REWIND)),
    (180000, P(economy.HEADLINERS)),
    (190000, P(economy.BALLIN)),
    (200000, S(1500)),
    (210000, P(economy.NOW_LATER)),
    (220000, P(economy.ULTRA_FINEST)),
    (230000, P(economy.BALLIN)),
    (240000, C(68853)),
    (250000, P(economy.SHOW_PACK)),
    (260000, S(2000)),
    (270000, P(economy.NOW_LATER)),
    (280000, P(economy.HEADLINERS)),
    (290000, P(economy.REWIND)),
    (300000, S(2500)),
    (310000, P(economy.NOW_LATER)),
    (325000, C(68858)),
    (340000, P(economy.HEADLINERS)),
    (355000, P(economy.LIVE90)),
    (370000, P(economy.NOW_LATER)),
    (385000, P(economy.CHASE_ANY)),
    (400000, C(68896)),
)
STARTER_LEVELS = (
    (1, (C(542001), S(200))), (3, (I(541011), X(3500))), (5, (I(541012),)),
    (10, (I(541013),)), (15, (C(66490), X(5000))), (20, (P(economy.SHOW_PACK),)),
    (25, (I(541014),)), (30, (X(5000),)), (35, (C(542003),)),
    (40, (I(541015), X(5000))), (45, (P(economy.BALLIN),)), (60, (C(542004), X(5000))),
)
PROGRAMS = {
    XP_PATH: ('10th Inning XP Path', tuple((threshold, (reward,)) for threshold, reward in XP_LEVELS)),
    STARTER: ('Starter', STARTER_LEVELS),
}
ROUTES = frozenset(('arena.active_xp_program', 'mission.view_client', 'program.mission_details',
                    'program.all_progress', 'program.view', 'program.list_filtered', 'program.list',
                    'program.overview', 'program.find_active'))


@dataclass(frozen=True)
class Task:
    key: str
    name: str
    target: int
    credit: int
    group: str = 'Stats'
    detail: str = ''
    stat: str = ''
    modes: tuple[str, ...] = ()


GAMEPLAY_XP_DESCRIPTION = ('Play any mode in MLB The Show! Each game you play earns XP '
                           'which progresses this program and unlocks new rewards.')
BOSS_COLLECTION = 'Inning Boss Collection'
FIRST_DROP = '1st Drop Missions'
XP_TASK_GROUPS = (
    (BOSS_COLLECTION, 'Collect the 9th Inning XP Reward Path bosses and the 10th Inning XP Path Voucher.'),
    (FIRST_DROP, 'Complete Missions in Diamond Dynasty games to earn XP in the 10th Inning XP Reward Path.'),
)
# The stock View Collection action passes the goal ID as collection_id.
XP_COLLECTION_IDS = {'ninth_inning_boss_collection': 27600, 'tenth_inning_xp_path_voucher': 27601}
XP_TASKS = (
    Task('runs', '10 Runs', 10, 4000, FIRST_DROP, 'Score 10 runs on any difficulty.', 'RUNS'),
    Task('conquest_strikeouts', '20 Strikeouts in Conquest', 20, 5500, FIRST_DROP,
         'Strike out 20 batters in Conquest on any difficulty.', 'K', ('Conquest',)),
    Task('ranked_xbh', '15 XBH in Ranked', 15, 7500, FIRST_DROP,
         'Tally 15 extra-base hits in Weekend Classic and Solo or Co-op Ranked.',
         'XBH', ('1 vs 1 Ranked', 'Ranked Co-op', 'Weekend Classic')),
    Task('home_runs', '25 Home Runs', 25, 7500, FIRST_DROP, 'Hit 25 home runs on any difficulty.', 'HR'),
    Task('total_bases', '150 Total Bases', 150, 7500, FIRST_DROP,
         'Tally 150 total bases on any difficulty.', 'TB'),
    Task('ninth_inning_boss_collection', '9th Inning Boss Collection', 2, 1000, BOSS_COLLECTION,
         'Collect the two 9th Inning XP Reward Path bosses for a voucher to redeem for 30,000 XP '
         'in the 10th Inning XP Reward Path.', 'collected', ('Collections',)),
    Task('tenth_inning_xp_path_voucher', '10th Inning XP Path Voucher', 1, 30000, BOSS_COLLECTION,
         'Collect the 10th Inning XP Path Voucher for 30,000 XP.', 'collected', ('Collections',)),
)
STARTER_TASKS = (
    Task('moment_judge', 'Aaron Judge', 1, 3, 'Moments', 'Get one hit on Rookie.'),
    Task('moment_ohtani', 'Shohei Ohtani', 1, 3, 'Moments', 'Get one extra-base hit on Rookie.'),
    Task('moment_pujols', 'Albert Pujols', 1, 3, 'Moments', 'Rookie'),
    Task('moment_felix', 'Felix Hernandez', 1, 3, 'Moments', 'Record three outs and one strikeout without allowing a run on Rookie.'),
    Task('moment_tulo', 'Troy Tulowitzki', 1, 3, 'Moments', 'Rookie'),
    Task('wins', 'Win 1 Game', 1, 3), Task('hits', '5 Hits', 5, 3),
    Task('home_runs', '1 Home Run', 1, 3), Task('strikeouts', '5 Strikeouts', 5, 3),
    Task('pitching_outs', 'Pitch 5 Innings', 15, 3),
    Task('common_collection', 'Collect 9 Common Live Series Players', 9, 5, 'Collections'),
    Task('bat_skin_collection', 'Collect a Bat Skin', 1, 5, 'Collections'),
    Task('unlockable_collection', 'Collect an Unlockable', 1, 5, 'Collections'),
    Task('common_exchange', 'Exchange Common Live Series Players', 300, 5, 'Exchange'),
    Task('starter_showdown', 'Defeat the Starter Showdown Final Boss', 1, 10, 'Showdown',
         'Free entry. The two nodes award 100 and 200 Stubs.'),
)
TASKS = {XP_PATH: XP_TASKS, STARTER: STARTER_TASKS}
GROUP_TYPE = {'Stats': 10, 'Moments': 11, 'Collections': 12, 'Exchange': 13, 'Showdown': 14}


def apply_reward(state, progress, reward, *, no_sell=False):
    if reward.kind == 'pack':
        economy.give_packs(state, reward.value, no_sell=no_sell)
    elif reward.kind in ('card', 'item'):
        economy.give_item(state, reward.value, no_sell=no_sell)
    elif reward.kind == 'stubs':
        state['program_stubs'] = state.get('program_stubs', 0) + reward.value
    else:
        progress['xp'] += reward.value


def current(state):
    return state.get('progression', {'xp': state.get('cpu_progress', {}).get('xp', 0)})


def advance(state, gameplay_xp, increments=None):
    """Update a new save value before the caller atomically saves its verified receipt."""
    mutable_inventory(state)
    before = current(state)
    progress = dict(xp=before.get('xp', 0) + gameplay_xp, stars=before.get('stars', 0),
                    stats=dict(before.get('stats', {})), bonus_claims=before.get('bonus_claims', 0))
    stats = progress['stats']
    for key, count in (increments or {}).items():
        stats[key] = stats.get(key, 0) + count
    for program, key in ((STARTER, 'stars'), (XP_PATH, 'xp')):
        for task in TASKS[program]:
            if before.get('stats', {}).get(task.key, 0) < task.target <= stats.get(task.key, 0):
                progress[key] += task.credit
        for threshold, rewards in PROGRAMS[program][1]:
            if before.get(key, 0) < threshold <= progress[key]:
                for reward in rewards:
                    apply_reward(state, progress, reward, no_sell=program == STARTER)
    bonus = max(0, progress['xp'] - XP_LEVELS[-1][0]) // BONUS_INTERVAL
    if bonus > progress['bonus_claims']:
        economy.give_packs(state, economy.SHOW_PACK, bonus - progress['bonus_claims'])
        progress['bonus_claims'] = bonus
    state['progression'] = progress
    return progress['xp'] - before.get('xp', 0)


def record_game(state, report, side, *, mode='', dd=None, card_ids=None):
    if report['outcome'] != 'FINISHED':
        return 0
    other = 'home' if side == 'away' else 'away'
    totals = report['totals']
    metrics = report.get('progress_stats', {})
    batting = metrics.get(side, {})
    strikeouts = metrics.get(other, {}).get('batter_strikeouts', 0)
    increments = dict(wins=int(totals[side]['runs'] > totals[other]['runs']),
                      runs=totals[side]['runs'], hits=totals[side]['hits'],
                      strikeouts=strikeouts, home_runs=batting.get('home_runs', 0),
                      pitching_outs=batting.get('pitching_outs', 0), total_bases=batting.get('total_bases', 0))
    if mode == 'Conquest':
        increments['conquest_strikeouts'] = strikeouts
    elif mode == 'Ranked':
        increments['ranked_xbh'] = batting.get('extra_base_hits', 0)
    tracked = report.get('game_uuid') or report.get('uuid')
    if tracked:
        import dd_programs
        dd_programs.backfill_program_aggregates(dd, state)
    before = current(state)['xp']
    calculated_xp = report_xp(report, side)
    advance(state, GAMEPLAY_XP if calculated_xp is None else calculated_xp, increments)
    if tracked:
        import dd_affinity
        if dd is not None and card_ids is None:
            from dd import ids
            card_ids = ids(state['squad'])
        dd_programs.record_game(dd, state, report, side, mode or 'Play vs CPU',
                                extra_programs=dd_affinity.PROGRAMS if dd is not None else (),
                                allowed_items=set(card_ids or ()))
    return current(state)['xp'] - before


def task_row(node, parent, task, index, stats, tag):
    current = min(task.target, stats.get(task.key, 0))
    row = node(parent, tag, id=index, name=task.name, description=task.detail or task.name,
                type=GROUP_TYPE[task.group], category=task.group, tickets=task.credit, no_sell=1,
                progress_current=current, progress_max=task.target, is_complete=int(current == task.target),
                difficulty='Rookie' if task.group == 'Moments' else '')
    if task.key == 'common_exchange':
        row.set('mission_id', '721013')
    if task.group == 'Collections':
        row.set('collection_id', str({
            'common_collection': 27251, 'bat_skin_collection': 27252, 'unlockable_collection': 27253,
        }[task.key]))
    return row


def xp_task_row(node, parent, task, index, stats, tag):
    from dd_programs import ANY_MODE, local_id

    count = min(task.target, stats.get(task.key, 0))
    modes = task.modes or ANY_MODE
    collection_id = XP_COLLECTION_IDS.get(task.key)
    row = node(parent, tag, id=collection_id or index, name=task.name, description=task.detail, type_tab=0,
               type=4 if collection_id else 0, tickets=task.credit,
               mode_name=', '.join(modes), stat=task.stat, progress_current=count,
               progress_max=task.target, is_complete=int(count == task.target))
    items = node(row, 'items')
    if task.key == 'tenth_inning_xp_path_voucher':
        item = local_id('item', task.name)
        node(items, 'item', id=item, item_id=item, name=task.name, type_id=7, rarity_id=4,
             texture_name='VOUCHER_COLLECT_INNING_10', quantity=1, no_sell=-1)
    where = node(row, 'where_to_play')
    for mode in modes:
        node(where, 'mode', name=mode)


def xp_path_detail(dd, node, header, stage, progress):
    from dd_programs import Reward as TrackReward, local_id, tier_row

    maximum = XP_LEVELS[-1][0]
    earned = progress.get('xp', 0)
    visible = min(earned, maximum)
    bonus_progress = max(0, earned - maximum) % BONUS_INTERVAL
    header.attrib.update(max_bonus_tickets=str(BONUS_INTERVAL), unlimited_tickets_earned=str(bonus_progress))
    bonus = economy.PACKS[economy.SHOW_PACK]
    node(node(header, 'unlimited_rewards'), 'unlimited_reward', name=bonus.name,
         texture_name=bonus.texture, amount=0, type_id=4)
    node(header, 'bonus_loop', start_xp=maximum, interval=BONUS_INTERVAL,
         progress_current=bonus_progress,
         next_xp=maximum + BONUS_INTERVAL * (progress.get('bonus_claims', 0) + 1),
         claimed=progress.get('bonus_claims', 0))
    node(stage, 'goals', id=local_id('group', f'{XP_PATH}:Gameplay XP'), name='Gameplay XP',
         description=GAMEPLAY_XP_DESCRIPTION, mode_name='All modes', type=0, is_group=0, type_tab=0)
    groups = {name: node(stage, 'goals', id=local_id('group', f'{XP_PATH}:{name}'),
                         name=name, description=description, type=2, is_group=1, type_tab=0)
              for name, description in XP_TASK_GROUPS}
    stats = progress.get('stats', {})
    for index, task in enumerate(XP_TASKS, 1):
        xp_task_row(node, groups[task.group], task, index, stats, 'goal')

    rewards = node(header, 'rewards')
    for index, (threshold, reward) in enumerate(XP_LEVELS, 1):
        # The progression ledger uses the same numeric item IDs for grants.
        face = TrackReward('catalogue' if reward.kind == 'card' else reward.kind, reward.value, no_sell=False)
        tier_row(dd, node, rewards, index, threshold, (face,), visible, earned >= threshold)


def tier_items(dd, node, row, rewards, no_sell):
    items = node(row, 'items')
    extras = node(row, 'extras')
    for reward in rewards:
        if reward.kind == 'pack':
            economy.pack_row(node, items, reward.value, {'product': reward.value, 'no_sell': no_sell})
        elif reward.kind in ('card', 'item'):
            face = economy.profile_item(node, items, economy.item_fields(dd, reward.value), 1, no_sell)
            face.set(economy.ITEM_LABEL_FIELD, face.get('name'))
        else:
            node(extras, 'extra', amount=reward.value, type_index=1 if reward.kind == 'stubs' else 2,
                 label='Stubs' if reward.kind == 'stubs' else 'XP')


def program(dd, node, parent, program_id, progress, *, tiers=True):
    name, levels = PROGRAMS[program_id]
    xp = program_id == XP_PATH
    value = progress.get('xp' if xp else 'stars', 0)
    thresholds = [level[0] for level in levels]
    level = bisect_right(thresholds, value)
    maximum = thresholds[-1]
    current = min(value, maximum)
    next_at = thresholds[level] if level < len(levels) else maximum
    header = node(parent, 'program', id=program_id, xp_program_id=program_id if xp else 0,
                  name=name, name_short=name, description='Earn Gameplay XP in every game.' if xp else
                  'Earn stars with Starter Moments, missions, collections, an exchange, and Showdown.',
                  tickets_earned=current, ticket_earned=current, xp_earned=value if xp else 0,
                  total_program_tickets=maximum, max_program_tickets=maximum, total_tickets=maximum,
                  xp_to_next_level=next_at - current, current_level=level,
                  next_level=min(level + 1, len(levels)), percent_complete=100 * current // maximum,
                  is_complete=int(current == maximum), current_stage=0,
                  xp_earned_apao34n_=value if xp else current, reward_unlocks_aaaa0aaa_yvx=level,
                  program_type='XP' if xp else 'STARS', ui_type=0 if xp else 1,
                  **{TRACK_CURRENCY: CURRENCY_XP if xp else CURRENCY_STARS})
    if not xp:
        header.attrib.update(subtitle='Earn Troy Tulowitzki!',
                             texture_name='ANN_WIDEHALF_PURPLE',
                             featured_label_rtay_8i_='Earn Troy Tulowitzki!')
        featured = node(header, 'featured_items')
        winner = economy.profile_item(node, featured, economy.item_fields(dd, 542004), 1, True)
        winner.tag = 'featured_item'
    if not tiers:
        return header
    stage = node(node(header, 'stages'), 'stage', stage=0, is_unlocked=1)
    if xp:
        xp_path_detail(dd, node, header, stage, progress)
        return header
    stats = progress.get('stats', {})
    goals = {}
    for index, task in enumerate(TASKS[program_id], 1):
        if task.group not in goals:
            goals[task.group] = node(stage, 'goals', name=task.group, is_group=1, type_tab=0)
        task_row(node, goals[task.group], task, index, stats, 'goal')
    rewards = node(header, 'rewards')
    for index, (threshold, entries) in enumerate(levels, 1):
        row = node(rewards, 'reward', level=index, name=' + '.join(reward.name for reward in entries),
                   tickets_required=threshold, cur_val=current, is_claimed=int(value >= threshold),
                   no_sell=1, type_id=-1)
        tier_items(dd, node, row, entries, True)
        primary = row.find('items/item')
        extra = row.find('extras/extra')
        for bonus in row.findall('extras/extra[@label="XP"]'):
            bonus.set('type_index', '0')
        row.attrib.update(stage_level_9irt____=str(index), reward_status_aafaaa9agx_5=str(threshold),
                          status_index=str(int(value >= threshold)),
                          display_index='3' if primary is not None and extra is not None else
                          '1' if primary is not None else '2')
        if primary is not None:
            row.attrib.update(id=primary.get('id'), type_id=primary.get('type_id'))
            row.append(deepcopy(primary))
    return header


def reply(dd, node, response, route, params):
    progress = current(dd.state or {})
    if route == 'arena.active_xp_program':
        node(response, 'program', id=XP_PATH, xp_program_id=XP_PATH)
        return True
    requested = int(params.get('program_id', 0) or 0)
    if requested and requested not in PROGRAMS:
        return False
    if route in ('program.mission_details', 'mission.view_client'):
        parent = node(response, 'missions')
        project = xp_task_row if requested == XP_PATH else task_row
        for index, task in enumerate(TASKS[requested or STARTER], 1):
            project(node, parent, task, index, progress.get('stats', {}), 'mission')
    elif route in ('program.view', 'program.overview'):
        program(dd, node, response, requested or XP_PATH, progress)
    elif route in ('program.list', 'program.list_filtered', 'program.all_progress'):
        from dd_programs import list_programs

        def legacy(parent, identifiers):
            progress = current(dd.state or {})
            for identifier in identifiers:
                program(dd, node, parent, identifier, progress, tiers=route == 'program.all_progress')

        return list_programs(dd, node, response, route, params, legacy=legacy)
    elif route == 'program.find_active':
        for identifier in PROGRAMS:
            program(dd, node, response, identifier, progress, tiers=False)
    return True


def game_grants(before, after):
    """Snapshot grants made by this settlement before publishing the new save."""
    items = []
    owned = before.get('owned_items', {})
    locked_before = before.get('no_sell_items', {})
    locked_after = after.get('no_sell_items', {})
    for item, total in after.get('owned_items', {}).items():
        quantity = total - owned.get(item, 0)
        locked = locked_after.get(item, 0) - locked_before.get(item, 0)
        for count, no_sell in ((quantity - locked, False), (locked, True)):
            if count > 0:
                items.append(dict(id=int(item), count=count, no_sell=no_sell))
    previous_packs = before.get('packs', {})
    packs = {identifier: dict(definition) for identifier, definition in after.get('packs', {}).items()
             if identifier not in previous_packs}
    return dict(stubs=economy.wallet(after) - economy.wallet(before), items=items, packs=packs)


def post_game(dd, node, response, receipt, current):
    snapshot = receipt.get('aligned_progress', current)
    earned_xp = receipt.get('xp', 0)
    xp = snapshot.get('xp', 0)
    tiers = [(index, threshold, reward) for index, (threshold, reward) in enumerate(XP_LEVELS, 1)
             if xp - earned_xp < threshold <= xp]
    tier_packs = Counter(reward.value for _, _, reward in tiers if reward.kind == 'pack')
    tier_item_counts = Counter(reward.value for _, _, reward in tiers if reward.kind in ('card', 'item'))
    post = node(response, 'post_game', earned_tickets=earned_xp)
    rewards = node(post, 'rewards')
    grants = receipt.get('postgame_grants')
    draw = receipt.get('rookie_reward')
    if grants is not None:
        post.set('earned_stubs', str(grants['stubs']))
        for item in grants['items']:
            count = item['count']
            if not item['no_sell']:
                on_xp_path = min(count, tier_item_counts[item['id']])
                tier_item_counts[item['id']] -= on_xp_path
                count -= on_xp_path
            if not count:
                continue
            row = economy.profile_item(node, rewards, economy.item_fields(dd, item['id']),
                                       count, item['no_sell'])
            row.tag = 'reward'
            if draw is not None and item['id'] == draw['item'] and not item['no_sell']:
                row.set('is_new', str(draw['is_new']))
        for identifier, definition in grants['packs'].items():
            product = definition['product']
            if not definition['no_sell'] and tier_packs[product]:
                tier_packs[product] -= 1
                continue
            economy.pack_row(node, rewards, identifier, definition).tag = 'reward'
    elif draw is not None:
        economy.profile_item(node, rewards, economy.item_fields(dd, draw['item']), draw['quantity'],
                             False, is_new=draw['is_new']).tag = 'reward'
    header = program(dd, node, post, XP_PATH, snapshot, tiers=False)
    for index, (threshold, _) in enumerate(XP_LEVELS, 1):
        node(header, 'reward_data', level=index, tickets_required=threshold)
    for index, threshold, reward in tiers:
        row = node(header, 'xp_reward', level=index, name=reward.name, tickets_required=threshold)
        if reward.kind == 'stubs':
            node(node(row, 'extra_reward'), 'reward', amount=reward.value, type_index=1, label='Stubs')
        else:
            item = node(row, 'reward')
            if reward.kind == 'pack':
                economy.pack_row(node, item, reward.value, {'product': reward.value, 'no_sell': False})
            else:
                economy.profile_item(node, item, economy.item_fields(dd, reward.value), 1, False)


def mutable_inventory(state):
    """Copy the nested maps that progression may update on a pending receipt."""
    for key in ('packs', 'owned_items', 'no_sell_items'):
        if key in state:
            state[key] = deepcopy(state[key])
    return state
