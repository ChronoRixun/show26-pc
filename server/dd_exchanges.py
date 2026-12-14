"""Collection locks, reward thresholds, and atomic exchanges for local DD."""

from copy import deepcopy
from dataclasses import dataclass
from math import exp

import dd_affinity as affinity
import dd_economy as economy
import dd_programs as programs
from dd_programs_015 import (
    ALL_STAR_COLLECTION_BASE, ALL_STAR_COLLECTIONS, ALL_TIME_UUIDS, EXTREME_CARDS, EXTREME_COLLECTION_BASE,
)
import dd_progression as progression


BATTLE_ROYALE, PLAYERS, ITEMS = 720002, 720001, 720004
GROUPS = (
    (BATTLE_ROYALE, 'Battle Royale', 'EXCHANGE_BR'),
    (PLAYERS, 'Players', 'EXCHANGE_PLAYERS'),
    (ITEMS, 'Items', 'EXCHANGE_ITEMS'),
)
BRONZE, SILVER, GOLD = (
    programs.product(f'{label} Exchange Pack', f'Contains 1 {label} player.',
                     texture=f'PACK_EXCHANGE_{label.upper()}', band=band, series='Live')
    for label, band in (('Bronze', (65, 74)), ('Silver', (75, 79)), ('Gold', (80, 84)))
)
VARIANT_NAMES = programs.SPOOKY_NAMES
VARIANT_VOUCHERS = tuple(programs.item(f'Spooky {name} Variant Voucher') for name in VARIANT_NAMES)
VARIANT_PACK = programs.product('Spooky Variant Voucher Pack', 'Contains 1 Spooky Variant Voucher.',
                                draws=VARIANT_VOUCHERS)
LIVE91 = programs.product('91+ Live Series Pack', 'Contains 1 player.', texture='PACK_LIVE_DIAMOND_91',
                          series='Live', band=(91, 94))
DEGROM = programs.card('Jacob deGrom', 'Milestone', 99)
COMMON = 721012
STARTER_EXCHANGE = 721013
PAGE_SIZE = 8


@dataclass(frozen=True)
class Exchange:
    id: int
    name: str
    target: int
    reward: programs.Reward
    ranks: tuple = ()
    series: str = ''
    exact: tuple = ()
    provenance: str = 'local (points target unread)'
    description: str = ''


EXCHANGES = {rule.id: rule for rule in (
    *(Exchange(721001 + i, f'Exchange 85+ OVR Live Series Players for 2026 Finest {name}', 100000,
               programs.card(name, programs.FINEST, 99), (85, 99), 'Live')
      for i, name in enumerate(('James Wood', 'Brice Turang', 'Yandy Díaz', 'Parker Messick'))),
    Exchange(721005, 'Exchange Red Diamonds for Spooky Variant Voucher Pack', 100000,
             programs.pack(VARIANT_PACK), (95, 99),
             description='Exchange Red Diamonds and receive a Spooky Variant Voucher Pack. Collect the voucher with the base Spooky player item.'),
    Exchange(721006, 'Exchange Variant Spooky Vouchers for Spooky Variant Voucher Pack', 100,
             programs.pack(VARIANT_PACK), exact=VARIANT_VOUCHERS),
    Exchange(721007, 'Exchange No-Sell Milestone Jacob deGrom for Sellable Milestone Jacob deGrom', 100,
             DEGROM, exact=(DEGROM,)),
    Exchange(721008, 'Exchange 82+ OVR Players for Cityscapes Robin Yount', 30000,
             programs.card('Robin Yount', 'Cityscapes'), (82, 99)),
    Exchange(721009, 'Exchange Players for World Baseball Classic Austin Wells', 10000,
             programs.card('Austin Wells', programs.WBC_SERIES), (0, 99)),
    Exchange(721010, 'Exchange Silver Players for a Gold Player', 3, programs.pack(GOLD), (75, 79),
             provenance='local (three cards shown on the hub)'),
    Exchange(721011, 'Exchange Bronze Players for a Silver Player', 10000, programs.pack(SILVER), (65, 74)),
    Exchange(COMMON, 'Exchange Common Players for a Bronze Player', 2250, programs.pack(BRONZE), (0, 64),
             provenance='recorded', description='Exchange Common Players and Receive a Bronze Player Pack'),
    Exchange(STARTER_EXCHANGE, 'Exchange Common Live Series Players', 300, programs.pack(BRONZE), (0, 64), 'Live',
             provenance='local reward; Starter goal is recorded'),
)}


def value(ovr):
    if ovr <= 60:
        return 100
    if ovr <= 64:
        return (106, 128, 156, 191)[ovr - 61]
    # Show 23 formula as a local extrapolation for the unread Show 26 bands.
    t = ovr - 75
    return min(100000, max(100, round(exp(7.55991802 + 0.222300533 * t
                                        + 0.00129263993 * t**2 + 0.0000151926318 * t**3))))


def identifier(dd, reward):
    return programs.resolve(dd, reward.value) if reward.kind == 'card' else reward.value


def locked_ids(dd, state):
    numbers = {number for row in state.get('dd_collections', {}).values() for number in row.get('locked', ())}
    old = set(state.get('starter_collection', {}).get('locked', ()))
    if old:
        numbers.update(card.item for card in dd.cards.values() if card.fields()['uuid'] in old)
    return numbers


def quantity(dd, state, item_id):
    return int(item_id in dd.base_owned(state)) + state.get('owned_items', {}).get(str(item_id), 0)


def squad_ids(state):
    squad = state.get('squad', {})
    return {item for item, _ in squad.get('lineup', ())} | {
        item for role in ('bench', 'relief', 'starters') for item in squad.get(role, ())}


def eligible(dd, state, rule):
    locked = locked_ids(dd, state)
    base = dd.base_owned(state)
    squad = squad_ids(state)
    no_sell = state.get('no_sell_items', {})
    exact = {identifier(dd, reward) for reward in rule.exact}
    result = {}
    for key, count in state.get('owned_items', {}).items():
        item_id = int(key)
        protected = max(no_sell.get(key, 0), int(item_id in locked | squad and item_id not in base))
        card = dd.cards.get(item_id)
        if exact:
            if item_id not in exact:
                continue
            if rule.id == 721006:
                protected = max(1, protected)  # Spend only duplicates of variant vouchers.
            if rule.id == 721007:
                count, protected = min(count, no_sell.get(key, 0)), int(item_id in locked | squad)
            points, provenance = 100, 'local (flat swap value)'
        else:
            if card is None or not rule.ranks[0] <= card.rank <= rule.ranks[1]:
                continue
            if rule.series and (card.imported or {}).get('series', 'Live') != rule.series:
                continue
            points = 1 if rule.id == 721010 else value(card.rank)
            provenance = ('recorded' if 51 <= card.rank <= 64 and rule.id != 721010
                          else 'local (points extrapolated)')
        if count > protected:
            result[item_id] = (count - protected, points, provenance)
    return result


def item_selection(params, quantities=False):
    try:
        raw_ids = str(params.get('item_ids', ''))
        if len(raw_ids) > 13000:
            raise ValueError
        item_ids = [int(part) for part in raw_ids.removesuffix(',').split(',')]
        if not 1 <= len(item_ids) <= 1000 or len(item_ids) != len(set(item_ids)) or min(item_ids) <= 0:
            raise ValueError
        if not quantities:
            return sorted(item_ids)
        raw_amounts = str(params.get('item_qtys', ''))
        if len(raw_amounts) > 1100:
            raise ValueError
        amounts = [int(part) for part in raw_amounts.removesuffix(',').split(',')]
        if not 1 <= len(item_ids) == len(amounts) <= 99 or not all(0 < amount <= 999 for amount in amounts):
            raise ValueError
        return sorted([item_id, amount] for item_id, amount in zip(item_ids, amounts))
    except ValueError as exc:
        raise economy.DDRequestError('Invalid item selection.') from exc


def exchange_advance(dd, state, rule, selection):
    key = f'{rule.id}:' + ','.join(f'{item}x{count}' for item, count in selection)
    saved = state.get('dd_exchanges', {})
    if key in saved.get('receipts', {}):
        return saved['receipts'][key]
    holdings = eligible(dd, state, rule)
    if not all(item in holdings and count <= holdings[item][0] for item, count in selection):
        raise economy.DDRequestError('One or more cards cannot be exchanged.')
    points = sum(holdings[item][1] * count for item, count in selection)
    if points < rule.target:
        raise economy.DDRequestError('Add enough eligible cards to fill the points bar.')
    state = deepcopy(state)
    for item, count in selection:
        item_key = str(item)
        owned = state['owned_items']
        owned[item_key] -= count
        if not owned[item_key]:
            del owned[item_key]
        if rule.id == 721007:
            no_sell = state['no_sell_items']
            no_sell[item_key] -= count
            if not no_sell[item_key]:
                del no_sell[item_key]
    reward, count = programs.grant(dd, state, rule.reward, no_sell=False)
    ledger = state.setdefault('dd_exchanges', {})
    receipt = dict(points=points, reward=reward, quantity=count)
    ledger.setdefault('receipts', {})[key] = receipt
    totals = ledger.setdefault('points', {})
    totals[str(rule.id)] = totals.get(str(rule.id), 0) + points
    common = sum(holdings[item][1] * count for item, count in selection
                 if item in dd.cards and dd.cards[item].rank < 65
                 and (dd.cards[item].imported or {}).get('series', 'Live') == 'Live')
    if common:
        progression.advance(state, 0, {'common_exchange': common})
    dd.save(state)
    return receipt


def exchange_reply(dd, node, response, route, params):
    if route == 'mission.view_groups' and str(params.get('mission_group_category', '')).lower() == 'exchange':
        parent = node(response, 'mission_groups')
        for group, name, texture in GROUPS:
            node(parent, 'mission_group', id=group, name=name, texture_name=texture)
        return True
    if route == 'mission.view_group':
        group = int(params.get('mission_group_id', 0) or 0)
        if group not in {row[0] for row in GROUPS}:
            return False
        parent = node(response, 'missions')
        if group == PLAYERS:
            for entry in EXCHANGES.values():
                if entry.id == STARTER_EXCHANGE:
                    continue
                row = node(parent, 'mission', id=entry.id, name=entry.name,
                           description=entry.description or entry.name, criteria_id=2, is_complete='false',
                           time_remaining=0, repeatable_tab=0, provenance=entry.provenance)
                reward = node(row, 'reward', display_index=0)
                programs.reward_face(dd, node, reward, entry.reward)
                node(reward, 'extras')
        return True
    if route not in ('mission.view_exchange', 'mission.advance'):
        return False
    mission_id = int(params.get('mission_id', 0) or 0)
    rule = EXCHANGES.get(mission_id)
    if rule is None:
        return False
    if route == 'mission.advance':
        receipt = exchange_advance(dd, dd.state, rule, item_selection(params, quantities=True))
        node(response, 'advancement_results', state_id=1, exchange_points=receipt['points'],
             reward_item_id=receipt['reward'])
        return True
    options = eligible(dd, dd.state, rule)
    ordered = sorted(options, key=lambda item: (options[item][1], item))
    pages = max(1, -(-len(ordered) // PAGE_SIZE))
    page = min(pages, max(1, int(params.get('page', 1))))
    visible = ordered[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]
    feed = node(response, 'feed', page=page, total_pages=pages)
    description = rule.description or rule.name
    node(feed, 'mission', id=mission_id, display_type=0, max_progress=rule.target, current_progress=0,
         description=description, description_aaaa819e____=description, provenance=rule.provenance)
    rows = node(feed, 'items', count=len(visible), total=len(ordered))
    for item_id in visible:
        count, points, provenance = options[item_id]
        economy.profile_item(node, rows, economy.item_fields(dd, item_id), count, False,
                             feed_value=points, show_feed_value_aaadajazg_x_=1, is_feed=0,
                             provenance=provenance)
    return True


@dataclass(frozen=True)
class Collection:
    id: int
    group: int
    name: str
    members: tuple
    tiers: tuple
    provenance: str = 'recorded'
    link: tuple = ()


COLLECTION_GROUPS = (
    (27001, '2026 Finest Elly De La Cruz', 1, 32, 'Collect series vouchers to earn 2026 Finest Elly De La Cruz!'),
    (27002, 'Legends and Flashbacks', 42, 1428, 'Collect players from all series for new rewards.'),
    (27003, 'G.O.A.T. & My Legacy', 2, 22, 'Complete challenging collections for exclusive rewards.'),
    (27004, 'Spooky Variants', 13, 28, 'Collect variant vouchers and base players to earn variants.'),
    (27005, '2026 Postseason Predictions', 2, 4, 'Collect 2026 postseason prediction vouchers here!'),
    (27006, 'XP Reward Path Inning Boss', 1, 2, 'Collect inning bosses for headstart XP vouchers.'),
    (27007, 'MLBx Ben Zobrist', 1, 30, ''),
    (27008, 'Spotlight', 12, 0, ''),
    (27009, 'Hall of Fame Carlos Beltran', 1, 30, ''),
    (27010, 'Awards Victor Martinez', 1, 24, ''),
    (27011, 'Milestone Miguel Cabrera', 1, 21, 'Collect series vouchers to earn Milestone Miguel Cabrera!'),
    (27012, 'Live Series', 39, 1200, 'Collect cards from all 30 teams.'),
    (27013, '2026 All-Star Week Predictions', 2, 8, ''),
    (27014, 'Starter', 7, 51, 'Complete small collections for rewards.'),
    (27015, 'Uniforms', 5, 315, 'Collect uniforms from 100+ years of baseball history.'),
    (27016, 'Unlockables & Equipment', 5, 175, ''),
    (27017, 'All-Time Teams EXTREME', 6, 6, 'Collect All-Time Teams Extreme variants.'),
    (27018, '2026 MLB All-Star Weekend', 4, 4, 'Collect rewards from 2026 MLB All-Star Weekend content.'),
)
LIVE_GROUP = 27012
STARTER_GROUP = 27014
LOCAL_SET = 'local (membership or reward details unread)'


def tiles(stops):
    return tuple((target, (programs.stubs(stubs), *extra)) for target, stubs, *extra in stops)


def cosmetic(name, members, levels, index):
    return Collection(27410 + index, 27016, name, members, levels, LOCAL_SET)


def vouchers(labels):
    return tuple(programs.item(label) for label in labels)


PREDICTION_WIN = vouchers(('2026 World Series NL Winning Voucher', '2026 World Series Brewers Winning Voucher'))
PREDICTION_LOSS = vouchers(tuple(f'2026 World Series {label} Losing Voucher'
                                 for label in ('AL', 'TB', 'NYY/BOS', 'LA', 'CLE')))
ALL_STAR_WIN = vouchers(tuple(f'2026 All-Star Week Winning Voucher {index}' for index in range(1, 5)))
ALL_STAR_LOSS = vouchers(tuple(f'2026 All-Star Week Losing Voucher {index}' for index in range(1, 5)))
LIVE_TEAM_KEYS = tuple(programs.item(f'{club.name} Live Series Completion Voucher') for club in affinity.CLUBS)
LIVE_DIV_KEYS = tuple(programs.item(f'{name} Live Series Completion Voucher') for name in affinity.DIVISIONS)
LIVE_LEAGUE_KEYS = tuple(programs.item(f'{name} Live Series Completion Voucher')
                         for name in ('American League', 'National League'))
BRAVES_REWARD = programs.card('Andruw Jones', 'Postseason', 88, 'ATL')
BRAVES_NAMES = tuple(map(programs.normalized, (
    'Chris Sale', 'Michael Harris II', 'Ronald Acuña Jr.', 'Matt Olson', 'Drake Baldwin',
    'Mauricio Dubón', 'Didier Fuentes', 'Robert Suarez', 'Spencer Schwellenbach', 'Dylan Dodd',
    'Lane Thomas', 'Ray Kerr', 'Austin Riley', 'Reynaldo López', 'Brent Suter',
)))
ELLY = programs.card('Elly De La Cruz', programs.FINEST, 99, 'CIN')
ELLY_MEMBERS = (
    programs.card('William Contreras', 'Awards'), programs.card('Cody Bellinger', '2026 All-Star', 98),
    programs.card('Jesús Made', 'Pipeline'),
    *vouchers(('Elly De La Cruz 2026 Topps Update Voucher', 'Finest 2026 Voucher')),
)


def live_team(index):
    club = affinity.CLUBS[index]
    rewards = (BRAVES_REWARD, LIVE_TEAM_KEYS[index]) if index == 15 else (LIVE_TEAM_KEYS[index],)
    return Collection(27200 + index, LIVE_GROUP, f'{club.name} Live Series', ('live', index, 40),
                      tiles(((10, 100), (20, 200), (30, 300))) + ((40, rewards),),
                      'recorded Braves thresholds; local roster selection' if index == 15 else 'local (Braves template)')


def live_division(index):
    return Collection(27230 + index, LIVE_GROUP, f'{affinity.DIVISIONS[index]} Live Series',
                      LIVE_TEAM_KEYS[index * 5:index * 5 + 5], ((5, (LIVE_DIV_KEYS[index],)),), LOCAL_SET)


BASE_COLLECTIONS = (
    Collection(27401, 27001, '2026 Finest Elly De La Cruz', ('elly',), ((32, (ELLY,)),), LOCAL_SET),
    Collection(27402, 27005, 'Winning Vouchers', PREDICTION_WIN,
               ((1, (programs.pack(programs.VAULT),)), (2, (programs.pack(LIVE91),)))),
    Collection(27403, 27005, 'Losing Vouchers', PREDICTION_LOSS,
               ((1, (programs.pack(programs.DELUXE),)), (2, (programs.pack(programs.PREMIER_RANDOM),)))),
    Collection(27404, 27013, 'Winning Vouchers', ALL_STAR_WIN, ((1, ()), (2, ()), (3, ())), LOCAL_SET),
    Collection(27405, 27013, 'Losing Vouchers', ALL_STAR_LOSS, ((1, ()), (2, ()), (3, ())), LOCAL_SET),
    cosmetic('Audio Calls', ('cosmetic', 'Audio Call', 25),
             tiles(((5, 250), (10, 500), (15, 1000), (25, 2000, programs.item("Homerun! It's Time To Get Ill Audio Call")))), 0),
    cosmetic('Stadium Sounds', ('cosmetic', 'Sound', 60),
             tiles(((15, 500), (30, 1000), (45, 1500), (60, 2500, programs.item("That'll Do, Pig Stadium Sound")))), 1),
    cosmetic('Bats', ('cosmetic', 'Bat', 75),
             tiles(((10, 250), (20, 500), (40, 1000), (75, 2500, programs.Reward('item', 541006)))), 2),
    cosmetic('Socks', ('cosmetic', 'Sock', 4),
             tiles(((1, 100), (2, 200), (3, 300), (4, 1000, *((programs.SHOW,) * 5)))), 3),
    cosmetic('Classic Stadiums', ('cosmetic', 'Stadium', 11),
             tiles(((1, 100), (3, 300))) + ((6, ()), (
                 11, (programs.stubs(1000), programs.item('Kingdome Stadium', 1, 'STADIUM_KINGDOME')))), 4),
    *(live_team(index) for index in range(30)),
    *(live_division(index) for index in range(6)),
    Collection(27236, LIVE_GROUP, 'American League Live Series', LIVE_DIV_KEYS[:3],
               ((3, (LIVE_LEAGUE_KEYS[0], programs.card('Félix Hernández', 'Awards', 99))),), LOCAL_SET),
    Collection(27237, LIVE_GROUP, 'National League Live Series', LIVE_DIV_KEYS[3:],
               ((3, (LIVE_LEAGUE_KEYS[1],)),), LOCAL_SET),
    Collection(27238, LIVE_GROUP, 'MLB Live Series', LIVE_LEAGUE_KEYS,
               ((2, (programs.card('Troy Tulowitzki', 'Milestone', 99, 'COL'),)),), LOCAL_SET),
    Collection(27251, STARTER_GROUP, 'Collect Common Players', ('common',),
               ((9, ()),), link=('starter', 'common_collection')),
    Collection(27252, STARTER_GROUP, 'Collect Bat Skins', ('cosmetic', 'Bat', 75),
               ((1, ()),), link=('starter', 'bat_skin_collection')),
    Collection(27253, STARTER_GROUP, 'Collect Unlockables', ('unlockable',),
               ((1, ()),), 'local (count unread)', ('starter', 'unlockable_collection')),
    Collection(27301, 0, '2026 Finest 1 Program Collection',
               (programs.card('Pete Crow-Armstrong', programs.FINEST, 99),),
               ((1, (programs.xp(2500),)),), link=(programs.FINEST2, 'finest1')),
    Collection(27302, 0, 'Spooky Diamond Quest Collection!',
               tuple(programs.card(name, 'Spooky', 99) for name in ('Kerry Wood', 'Bo Bichette')),
               ((1, (programs.xp(2500),)),), link=(programs.SPOOKY, 'diamond-quest')),
    Collection(27303, 0, 'Spooky Mini Seasons Collection!', (programs.card('Clay Buchholz', 'Spooky', 99),),
               ((1, (programs.xp(2500),)),), link=(programs.SPOOKY, 'mini-seasons')),
    *(Collection(27310 + index, 27004, f'Spooky {name} Variant',
                 (programs.card(name, 'Spooky', 99), VARIANT_VOUCHERS[index]),
                 ((2, (programs.card(name, 'Spooky', 99, variant=True),)),),
                 link=(programs.SPOOKY, f'variant-{index}')) for index, name in enumerate(VARIANT_NAMES)),
)
PROGRAM_COLLECTIONS = (
    *(Collection(EXTREME_COLLECTION_BASE + i, 27017, f'Extreme {series} {name} Collection',
                 (programs.card(name, series, 99, variant=True, recorded_club=club, catalogue_uuid=ALL_TIME_UUIDS[i][1]),), ((1, ()),),
                 link=(programs.ALL_TIME, f'extreme-{i}'))
      for i, (name, series, club) in enumerate(EXTREME_CARDS)),
    *(Collection(ALL_STAR_COLLECTION_BASE + i, 27018, f'Collect {title}',
                 (programs.card(name, series, ovr, recorded_club=club),), ((1, ()),),
                 link=(programs.ALL_STAR_GAME, f'all-star-collection-{i}'))
      for i, (title, name, series, ovr, club, _) in enumerate(ALL_STAR_COLLECTIONS)),
)
COLLECTIONS = {entry.id: entry for entry in (*BASE_COLLECTIONS, *PROGRAM_COLLECTIONS)}
GROUP_ART = {
    27001: 'ANN_WIDEHALF_RED',
    27003: 'COLLECT_GOAT_FULL',
    27007: 'COLLECT_SERIES_ZOBRIST_BKG',
    27008: 'COLLECT_SPOTLIGHT',
    27009: 'COLLECT_SERIES_BELTRAN_BKG',
    27010: 'COLLECT_SERIES_MARTINEZ_BKG',
    27011: 'COLLECT_SERIES_CABRERA_BKG',
    27012: 'COLLECT_LIVESERIES',
    27013: 'COLLECT_HRD_ASG_PREDICTION_BKG',
    27014: 'COLLECT_STARTER',
    27015: 'COLLECT_UNIFORMS',
    27016: 'COLLECT_UNLOCKABLES_EQUIPMENT',
}
COLLECTION_ART = {
    27402: 'ANN_WIDEHALF_POSTSEASON',
    27403: 'ANN_WIDEHALF_POSTSEASON',
    27404: 'COLLECT_HRD_ASG_PREDICTION_WIN',
    27405: 'COLLECT_HRD_ASG_PREDICTION_LOSE',
    27410: 'COLLECT_UNLOCKABLES_AUDIOCALLS',
    27411: 'COLLECT_UNLOCKABLES_STADIUMSOUNDS',
    27412: 'COLLECT_EQUIPMENT_BATS',
    27413: 'COLLECT_EQUIPMENT_SOCKS',
    27414: 'COLLECT_STADIUMS_CLASSIC',
    27251: 'COLLECT_STARTER_PLAYERS',
    27252: 'COLLECT_STARTER_BATSKIN',
    27253: 'COLLECT_STARTER_UNLOCKABLE',
}
GROUP_SHOWCASE = {
    27001: (ELLY,),
    27003: (
        programs.item('G.O.A.T. Test Icon', texture_name_lg='ICON_GOAT_DIAMOND_LG', sub_category_id=10005),
        programs.item('G.O.A.T. Test Banner', texture_name_sm='PROFILEBANNER_GOAT_DIAMOND_SM',
                      sub_category_id=10006),
        programs.item('Touch Grass Icon', texture_name_lg='ICON_TOUCHGRASS_LG', sub_category_id=10005),
    ),
    27007: (programs.card('Ben Zobrist', 'MLBx'),),
    27009: (programs.card('Carlos Beltrán', 'Hall of Fame'),),
    27010: (programs.card('Victor Martinez', 'Awards'),),
    27011: (programs.card('Miguel Cabrera', 'Milestone'),),
    LIVE_GROUP: COLLECTIONS[27238].tiers[0][1],
    STARTER_GROUP: (programs.SHOW,),
}


def collection_members(dd, definition):
    members = definition.members
    if not members or not isinstance(members[0], str):
        return tuple(dict.fromkeys(identifier(dd, reward) for reward in members))
    kind, *criteria = members
    if kind == 'cosmetic':
        pattern, limit = criteria
        candidates = [item for item, (name, _, _, _, _, mode) in economy.ITEMS.items()
                      if pattern.casefold() in name.casefold() and mode == 'DD']
        return tuple(sorted(candidates)[:limit])
    if kind == 'unlockable':
        return tuple(sorted(item for item, (_, kind, _, _, _, mode) in economy.ITEMS.items()
                            if kind == 7 and mode == 'DD'))
    if kind == 'elly':
        known = [identifier(dd, reward) for reward in ELLY_MEMBERS]
        candidates = sorted((card for card in dd.cards.values() if card.imported and card.rank >= 95
                             and 'COLLECTION' in card.imported.get('locations', ())
                             and card.item not in known and card.item != identifier(dd, ELLY)),
                            key=lambda card: (-card.rank, card.item))
        return (*known, *(card.item for card in candidates[:32 - len(known)]))
    club, limit = criteria if kind == 'live' else (None, None)
    candidates = sorted((card for card in dd.cards.values() if (card.imported or {}).get('series', 'Live') == 'Live'
                         and (club is None or card.team == club) and (kind != 'common' or card.rank < 65)),
                        key=lambda card: (
                            card.imported is None,
                            club == 15 and programs.normalized((card.imported or {}).get('name', '')) not in BRAVES_NAMES,
                            -card.rank, card.item))
    return tuple(card.item for card in candidates[:limit])


def collection_saved(state, collection_id):
    return state.get('dd_collections', {}).get(str(collection_id), {})


def collection_advance(dd, definition, members, selected):
    state = dd.state
    saved = collection_saved(state, definition.id)
    locked = set(saved.get('locked', ()))
    added = set(selected) - locked
    if not added:
        return
    if not all(item in members and quantity(dd, state, item) for item in added):
        raise economy.DDRequestError('You must own every selected card or item in this set.')
    state = deepcopy(state)
    locked.update(added)
    paid = set(saved.get('paid', ()))
    for target, rewards in definition.tiers:
        if target <= len(locked) and target not in paid:
            for reward in rewards:
                programs.grant(dd, state, reward)
            paid.add(target)
    state.setdefault('dd_collections', {})[str(definition.id)] = dict(locked=sorted(locked), paid=sorted(paid))
    if definition.link:
        program, key = definition.link
        if program == 'starter':
            progression.advance(state, 0, {key: len(added)})
        else:
            programs.credit(dd, state, programs.PROGRAMS[program], f'collection-{definition.id}-{len(locked)}',
                            {key: len(added)})
    dd.save(state)


def tile_attributes(state, definition):
    total = definition.tiers[-1][0]
    progress = len(collection_saved(state, definition.id).get('locked', ()))
    return dict(id=definition.id, name=definition.name, collection_group_id=definition.group,
                description=definition.name, texture_name=COLLECTION_ART.get(definition.id, ''),
                is_complete=str(progress >= total).lower(),
                progress_current=min(total, progress), progress_max=total, provenance=definition.provenance)


def groups_reply(dd, node, parent):
    for group, name, total, items, description in COLLECTION_GROUPS:
        definitions = [entry for entry in COLLECTIONS.values() if entry.group == group]
        completed = sum(len(collection_saved(dd.state, entry.id).get('locked', ())) >= entry.tiers[-1][0]
                        for entry in definitions)
        count = sum(len(collection_saved(dd.state, entry.id).get('locked', ())) for entry in definitions)
        tile = node(parent, 'collection_group', id=group, name=name, description=description,
                    texture_name=GROUP_ART.get(group, ''),
                    collection_count=total, collections_complete=completed, total_items=items, collected_items=count,
                    num_complete_collections=completed, total_collections=total,
                    progress_current=count, progress_max=items)
        featured = node(tile, 'featured_items')
        for reward in GROUP_SHOWCASE.get(group, ()):
            programs.reward_face(dd, node, featured, reward, tag='featured_item')


def live_hub(dd, node, response):
    hub = node(response, 'live_series', collection_group_id=LIVE_GROUP)
    for league_idx, league in enumerate(('American League', 'National League')):
        league_row = node(hub, 'league', id=league_idx, name=league, collection_id=27236 + league_idx)
        for division in range(league_idx * 3, league_idx * 3 + 3):
            division_row = node(league_row, 'division', id=division, name=affinity.DIVISIONS[division],
                                collection_id=27230 + division)
            for club in range(division * 5, division * 5 + 5):
                entry = COLLECTIONS[27200 + club]
                node(division_row, 'team', team_id=club, abbreviation=affinity.CLUBS[club].abbreviation,
                     **tile_attributes(dd.state, entry))
    node(hub, 'collection', **tile_attributes(dd.state, COLLECTIONS[27238]))


def collection_reply(dd, node, response, route, params):
    if route == 'collection.view_live_series':
        live_hub(dd, node, response)
        return True
    if route == 'collection.view_collections':
        group = int(params.get('collection_group_id', 0))
        if group not in {row[0] for row in COLLECTION_GROUPS}:
            return False
        parent = node(response, 'collections')
        for definition in COLLECTIONS.values():
            if definition.group == group:
                node(parent, 'collection', **tile_attributes(dd.state, definition))
        return True
    if route not in ('collection.view_collect_all', 'collection.advance', 'collection.view'):
        return False
    collection_id = int(params.get('collection_id', 0))
    if collection_id in progression.XP_COLLECTION_IDS.values():
        raise economy.DDRequestError('Inning Boss collections are unavailable in local Diamond Dynasty.')
    definition = COLLECTIONS.get(collection_id)
    if definition is None:
        return False
    members = collection_members(dd, definition)
    if route == 'collection.advance':
        collection_advance(dd, definition, members, item_selection(params))
    saved = collection_saved(dd.state, definition.id)
    locked, all_locked = set(saved.get('locked', ())), locked_ids(dd, dd.state)
    if route == 'collection.view_collect_all':
        parent = node(node(response, 'items'), 'available')
        for item in members:
            if item not in locked and quantity(dd, dd.state, item):
                node(parent, 'item', **economy.item_fields(dd, item))
        return True
    page_size = 40
    pages = max(1, -(-len(members) // page_size))
    page = max(1, min(pages, int(params.get('page', 1))))
    attrs = tile_attributes(dd.state, definition)
    detail = node(response, 'collection', **attrs, complete=int(attrs['is_complete'] == 'true'),
                  page=page, total_pages=pages)
    items = node(detail, 'items')
    for item in members[(page - 1) * page_size:page * page_size]:
        count = quantity(dd, dd.state, item)
        economy.profile_item(node, items, economy.item_fields(dd, item), count,
                             item in all_locked or bool(dd.state.get('no_sell_items', {}).get(str(item))),
                             collection_index=int(item in locked), is_collectable=int(count > 0 and item not in locked),
                             slot_type_id=0, sub_category_id=0)
    tiers = node(detail, 'rewards', progress_current=attrs['progress_current'], progress_max=attrs['progress_max'])
    for target, rewards in reversed(definition.tiers):
        first = next((r for r in rewards if r.kind in ('item', 'card', 'pack')), None)
        row = node(tiers, 'reward', item_id=identifier(dd, first) if first else 0, qty_required=target,
                   has_collected=str(target in saved.get('paid', ())).lower(),
                   stubs=sum(r.value for r in rewards if r.kind == 'stubs'),
                   xp=sum(r.value for r in rewards if r.kind == 'xp'))
        if first:
            programs.reward_face(dd, node, row, first, quantity=rewards.count(first), preview=True)
    return True
