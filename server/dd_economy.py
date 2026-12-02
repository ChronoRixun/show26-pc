"""Local DD onboarding, pack catalogue and wallet settlement."""

from bisect import bisect_right
from copy import deepcopy
from dataclasses import dataclass
from fractions import Fraction
from math import lcm
from secrets import choice, randbelow
from uuid import uuid4

from card_import26 import RARITY_THRESHOLDS


STARTING_STUBS = 5000
GURRIEL = 116302
GOLD_STARTER = 119829  # Eury Pérez, 81 OVR in the supplied Live Series roster.
LEGACY_STARTER = 510001
SHOW_PACK, DD_STARTER, EQUIPMENT, SILVER, GOLD, CHASE32, BATSKIN, AUDIO = range(510010, 510018)
NOW_LATER, BALLIN, HEADLINERS, LIVE88, LIVE90, CHASE_ANY = range(510020, 510026)
REWIND, FINEST, ULTRA_FINEST = range(510026, 510029)
ROOKIE_ODDS = (('Common', 4000), ('Bronze', 3799), ('Silver', 2032), ('Gold', 148), ('Diamond', 21))
SHOW_ODDS = ((85, 40), (80, 10), (75, 3))


class DDRequestError(ValueError):
    pass


@dataclass(frozen=True)
class Pack:
    name: str
    texture: str
    odds: tuple = ()
    choices: tuple = ()
    choice_sizes: tuple = ()

    @property
    def is_choice(self):
        return bool(self.choices or self.choice_sizes)


@dataclass(frozen=True)
class Product:
    name: str
    cost: int
    packs: tuple
    odds: tuple


PACKS = {
    SHOW_PACK: Pack('The Show Pack', 'PACK_THESHOW', SHOW_ODDS),
    DD_STARTER: Pack('DD Starter Pack', 'PACK_THESHOW', ((80, 1),)),
    EQUIPMENT: Pack('Equipment Choice Pack', 'CPACK_BATSKINS', choices=(541001, 541002, 541003)),
    SILVER: Pack('Silver Topper', 'PACK_THESHOW', ((85, 50), (80, 10), (75, 1))),
    GOLD: Pack('Gold Topper', 'PACK_BALLINHABIT', ((85, 25), (80, 1))),
    CHASE32: Pack('Chase Pack 32', 'CPACK_CHASE_ANY', ((90, 9), (85, 1))),
    BATSKIN: Pack('Batskin Choice', 'CPACK_BATSKINS', ((85, 1),), (541006, 541007)),
    AUDIO: Pack('Audio Unlockables Choice', 'CPACK_AUDIO_UNLOCKABLES', ((85, 2), (80, 1)),
                (541008, 541009, 541010)),
    NOW_LATER: Pack('Now & Later The Show Pack', 'PACK_THESHOW_25_LATER', SHOW_ODDS),
    BALLIN: Pack("Ballin' Is A Habit Pack", 'PACK_BALLINHABIT', ((80, 1),)),
    HEADLINERS: Pack('Headliners', 'PACK_HEADLINERS_ANY', ((80, 1),)),
    LIVE88: Pack('Live Series 88+', 'PACK_THESHOW', ((88, 1),)),
    LIVE90: Pack('Live Series 90+', 'PACK_THESHOW', ((90, 1),)),
    CHASE_ANY: Pack('Chase Any', 'CPACK_CHASE_ANY', ((85, 1),)),
    REWIND: Pack('Rewind Choice', 'CPACK_HEADLINERS_PLAYER_ANY', choice_sizes=(20, 18)),
    FINEST: Pack('2026 Finest Choice (Packs 1–3)', 'PACK_THESHOW', choice_sizes=(3,)),
    ULTRA_FINEST: Pack('Ultra-or-Finest Choice', 'PACK_THESHOW', choice_sizes=(2,)),
}
SHOP = {
    SHOW_PACK: Product(PACKS[SHOW_PACK].name, 1500, ((SHOW_PACK, 1),), SHOW_ODDS),
    520010: Product('10-Pack Bundle (+Silver)', 15000, ((SHOW_PACK, 10), (SILVER, 1)), PACKS[SILVER].odds),
    520020: Product('20-Pack Bundle (+Gold)', 30000, ((SHOW_PACK, 20), (GOLD, 1)), PACKS[GOLD].odds),
    520050: Product('50-Pack Bundle (+Chase Pack 32)', 75000, ((SHOW_PACK, 50), (CHASE32, 1)), PACKS[CHASE32].odds),
    BATSKIN: Product(PACKS[BATSKIN].name, 5000, ((BATSKIN, 1),), PACKS[BATSKIN].odds),
    AUDIO: Product(PACKS[AUDIO].name, 5000, ((AUDIO, 1),), PACKS[AUDIO].odds),
}

# IDs and any presentation fields absent from the recorded entitlement are local.
# Type 2 is equipment, 3 sponsorship, and 7 unlockable.
ITEMS = {
    541001: ('DSP Bat Grip', 2, 2, 'BATGRIP_DSP', 25, 'RTTS'),
    541002: ('KB17 Pro-Fit Maple Bat', 2, 2, 'BAT_KB17', 25, 'RTTS'),
    541003: ('Varo Arc Weight', 2, 2, 'RITUAL_VAROARCWEIGHT', 100, 'RTTS'),
    541004: ('Victus Sponsorship', 3, 2, 'BATSKIN_VICTUSPENCIL', 0, 'Franchise'),
    541006: ('Victus Pencil Bat Skin', 2, 4, 'BATSKIN_VICTUSPENCIL', 0, 'DD'),
    541007: ('Victus Warhawk Bat Skin', 2, 4, 'BATSKIN_VICTUSWARHAWK', 0, 'DD'),
    541008: ('Local Audio Unlockable 1', 7, 3, 'CPACK_AUDIO_UNLOCKABLES', 0, 'DD'),
    541009: ('Local Audio Unlockable 2', 7, 3, 'CPACK_AUDIO_UNLOCKABLES', 0, 'DD'),
    541010: ('Local Audio Unlockable 3', 7, 4, 'CPACK_AUDIO_UNLOCKABLES', 0, 'DD'),
    541011: ('The Lot Banner', 7, 0, '', 0, 'DD'),
    541012: ('Starter Icon', 7, 0, '', 0, 'DD'),
    541013: ('Topps Bat Skin', 2, 4, 'BATSKIN_TOPPS', 0, 'DD'),
    541014: ('Starter Unlockable', 7, 0, '', 0, 'DD'),
    541015: ('Starter Program Icon', 7, 0, '', 0, 'DD'),
}
WELCOME_ITEMS = (541001, 541002, 541003, 541004)
REWARD_CARDS = {
    68869: ('Hyun-Jin Ryu', 'WBC', 99, 'AS_WBC_FA_RYU_HYUNJIN'),
    68930: ('An-Ko Lin', 'WBC', 99, 'AS_WBC_FA_LIN_ANKO'),
    68543: ('Adam Ottavino', 'WBC', 99, 'AS_WBC_FA_OTTAVINO_ADAM'),
    69709: ('Bo-Gyeong Moon', 'WBC', 99, 'AS_WBC_FA_MOON_BOGYEONG'),
    68853: ('James Paxton', 'WBC', 99, 'AS_WBC_FA_PAXTON_JAMES'),
    68858: ('Hyun-Min Ahn', 'WBC', 99, 'AS_WBC_FA_AHN_HYUNMIN'),
    68896: ('Didi Gregorius', 'WBC', 99, 'AS_WBC_FA_GREGORIUS_DIDI'),
    542001: ('Aaron Judge', 'Call-Up', 80, 'AS_JUDGE_AARON_67099'),
    66490: ('Albert Pujols', 'All-Star', 81, 'AS_AS_LAA_PUJOLS_ALBERT'),
    542003: ('Felix Hernandez', 'Prospect', 82, 'AS_AW_SEA_HERNANDEZ_FELIX_66217'),
    542004: ('Troy Tulowitzki', 'All-Star', 83, 'AS_MS_COL_TULOWITZKI_TROY_66211'),
}
WALLET_ROUTES = frozenset(('universal_profile.view_currency', 'universal_profile.update_currency'))
PACK_LIST = frozenset(('inventory.view_packs', 'arena_tutorial.inventory.view_packs'))
PACK_OPEN = frozenset(('inventory.open_pack', 'arena_tutorial.inventory.open_pack'))
ROUTES = WALLET_ROUTES | PACK_LIST | PACK_OPEN | {
    'arena.enter', 'arena_inventory.pack_count',
    'inventory.view', 'inventory.check_for_rewards', 'inventory.draft_pack_open',
    'inventory.draft_pack_submit_picks', 'show_shop_product.view', 'show_shop_product.get_status',
    'show_shop_product.view_platform_products', 'show_shop_product.buy', 'show_shop_product.purchase_complete',
    'show_shop_product.redeem_all', 'show_shop_product.redeem',
}


def rarity(rank):
    return bisect_right(RARITY_THRESHOLDS, rank)


def give_packs(state, product, count=1, *, no_sell=False):
    first = state.get('next_pack_id', 610001)
    owned = state.setdefault('packs', {})
    for identifier in range(first, first + count):
        owned[str(identifier)] = {'product': product, 'no_sell': no_sell}
    state['next_pack_id'] = first + count
    return str(first)


def give_item(state, item, *, no_sell=False):
    key = str(item)
    owned = state.setdefault('owned_items', {})
    owned[key] = owned.get(key, 0) + 1
    if no_sell:
        locked = state.setdefault('no_sell_items', {})
        locked[key] = locked.get(key, 0) + 1
    return owned[key]


def new_profile():
    state = dict(version=1, starting_stubs=STARTING_STUBS, welcome_claimed=False)
    give_packs(state, SHOW_PACK, 10)
    give_packs(state, DD_STARTER, no_sell=True)
    return state


def wallet(state):
    return (state.get('starting_stubs', 0) + state.get('cpu_progress', {}).get('stubs', 0)
            + state.get('solo_stubs', 0) + state.get('program_stubs', 0) - state.get('shop_spent', 0))


def item_fields(dd, item):
    if item in dd.cards:
        return dd.cards[item].fields()
    if item in REWARD_CARDS:
        name, series, rank, texture = REWARD_CARDS[item]
        if item < 100000:
            texture = f'{texture}_{item}'
        return dict(id=item, item_id=item, item_mlb_player_id=item, name=name, series=series, series_name=series,
                    uuid=f'00000000-0026-4000-8000-{item:012d}', rank=rank, rarity_id=rarity(rank),
                    type_id=0, actionshot_handle='ACTIONGENERIC', actionshot_id=item, texture_name=texture,
                    quick_sell_value=0)
    name, kind, grade, texture, value, mode = ITEMS[item]
    return dict(id=item, item_id=item, uuid=f'00000000-0026-4000-8000-{item:012d}', name=name,
                type_id=kind, rarity_id=grade, texture_name=texture, quick_sell_value=value, game_mode=mode)


def pack_row(node, parent, identifier, definition, count=1):
    product = definition['product']
    pack = PACKS[product]
    description = ('DD Starter Pack. One Gold Live Series starting pitcher. No Sell.'
                   if product == DD_STARTER else odds_text(pack.odds))
    row = node(parent, 'item', id=identifier, item_id=identifier, type_id=6 if pack.is_choice else 4,
               item_draft_pack_id=identifier if pack.is_choice else 0, quantity=count, rarity_id=4,
               name=pack.name, texture_name=pack.texture, description=description,
               no_sell=int(definition['no_sell']), anim_index=0, odds_valid=0)
    node(row, 'item_exclusives')
    return row


def odds_text(odds):
    return ', '.join(f'{rank}+ OVR 1:{denominator}' for rank, denominator in odds)


def profile_item(node, parent, fields, quantity, locked, **extra):
    fields = dict(fields, quantity=quantity, no_sell=int(locked), **extra)
    return node(parent, 'item', **fields)


def welcome(dd, response, node):
    purchases = node(response, 'purchases')
    state = deepcopy(dd.state) if dd.state is not None else new_profile()
    if state.get('welcome_claimed', True):
        return
    purchase = node(purchases, 'purchase', uuid=str(uuid4()), name='Launch Bundle - PlayStation',
                    item_type_id=6)
    items = node(purchase, 'items')
    for item in WELCOME_ITEMS:
        give_item(state, item, no_sell=True)
        profile_item(node, items, item_fields(dd, item), 1, True)
    # The welcome player is already owned as part of the starting lineup.
    profile_item(node, items, item_fields(dd, GURRIEL), 1, True)
    equipment = give_packs(state, EQUIPMENT, no_sell=True)
    pack_row(node, items, equipment, state['packs'][equipment])
    state['welcome_claimed'] = True
    dd.save(state)


def grouped_packs(state, rtts=False):
    groups = {}
    for identifier, pack in state.get('packs', {}).items():
        if (pack['product'] == EQUIPMENT) == rtts:
            groups.setdefault((pack['product'], pack['no_sell']), []).append((identifier, pack))
    return groups.values()


def has_legacy_pack(dd, state):
    return dd.has_team and 'starter_ids' not in state and not state.get('opened')


def pack_count(dd, node, response, state, tag):
    node(response, tag, num_packs=len(grouped_packs(state)) + int(has_legacy_pack(dd, state)))


def list_packs(dd, node, response, state, params):
    items = node(response, 'items')
    rtts = params.get('view_mode') == 'RTTS'
    for group in grouped_packs(state, rtts):
        identifier, pack = group[0]
        pack_row(node, items, identifier, pack, len(group))
    if not rtts and has_legacy_pack(dd, state):
        legacy = node(items, 'item', id=LEGACY_STARTER, item_id=LEGACY_STARTER, type_id=4, quantity=1,
                      rarity_id=4, name='Starter Pack', texture_name='PACK_THESHOW', no_sell=1,
                      description='One local Live Series player.', odds_valid=0, anim_index=0)
        node(legacy, 'item_exclusives')


def shelf(node, response, params):
    offers = node(response, 'products')
    if params.get('filter', 'PACKS') != 'PACKS':
        return
    requested = int(params.get('filter_id', 0))
    for identifier, product in SHOP.items():
        if requested and identifier != requested:
            continue
        pack = PACKS[product.packs[0][0]]
        contents = ' + '.join(f'{count} x {PACKS[pid].name}' for pid, count in product.packs)
        offer = node(offers, 'product', id=identifier, name=product.name, texture_name=pack.texture,
                     cost=product.cost, display_cost=product.cost, time_remaining=0,
                     description=f'{contents}. Odds: {odds_text(product.odds)}.',
                     odds_valid=0, item_type_id=6 if pack.is_choice else 4, quantity_remaining=2147483647,
                     purchase_limit=0, purchase_limit_used=0, purchase_limit_tab=0)
        node(offer, 'item_exclusives')
        odds = node(offer, 'odds')
        for rank, denominator in product.odds:
            node(odds, 'rate', min_ovr=rank, numerator=1, denominator=denominator)


def purchase(dd, node, response, route, params):
    state = deepcopy(dd.state) if dd.state is not None else new_profile()
    if route == 'show_shop_product.purchase_complete':
        receipt = params.get('purchase_uuid')
        item_type = state.get('purchases', {}).get(receipt)
        if item_type is None:
            raise DDRequestError('Unknown local purchase.')
    else:
        product = SHOP.get(int(params.get('product_id', 0)))
        if product is None or int(params.get('quantity', 1)) != 1:
            raise DDRequestError('Select one local shop product.')
        if wallet(state) < product.cost:
            raise DDRequestError('Not enough Stubs.')
        for pack, count in product.packs:
            give_packs(state, pack, count)
        state['shop_spent'] = state.get('shop_spent', 0) + product.cost
        receipt = str(uuid4())
        item_type = 6 if PACKS[product.packs[0][0]].is_choice else 4
        state.setdefault('purchases', {})[receipt] = item_type
        dd.save(state)
    node(response, 'purchase', uuid=receipt, item_type_id=item_type)


def draw_range(odds):
    scale = lcm(*(denominator for _, denominator in odds))
    roll = randbelow(scale)
    upper = 100
    for minimum, denominator in odds:
        if roll < scale // denominator:
            return minimum, upper
        upper = minimum
    return 0, upper


def eligible_player(dd, low, high, excluded=(), *, live_only=False):
    pool = [item for item in dd.imported_pack_items
            if item not in excluded and low <= dd.cards[item].rank < high
            and (not live_only or dd.cards[item].imported['series'] == 'Live')]
    if not pool:
        pool = [card.item for card in dd.local_cards.values()
                if card.team < 30 and low <= card.rank < high and card.item not in excluded]
    if not pool:
        raise DDRequestError('No local players in the requested rarity band.')
    return choice(pool)


def rookie_reward(dd, state):
    roll = randbelow(10000)
    boundaries = (0, *RARITY_THRESHOLDS)
    for index, (_, points) in enumerate(ROOKIE_ODDS):
        if roll < points:
            item = eligible_player(dd, boundaries[index], boundaries[index + 1])
            count = give_item(state, item) + int(item in dd.base_owned(state))
            return dict(item=item, quantity=count, is_new=int(count == 1))
        roll -= points
    raise AssertionError('Rookie reward odds do not cover the full draw.')


def standard_draw(dd, product):
    if product == DD_STARTER:
        return [GOLD_STARTER]
    pack = PACKS[product]
    if not pack.odds or pack.is_choice:
        raise DDRequestError('This reward requires a choice catalogue.')
    player = eligible_player(dd, *draw_range(pack.odds), live_only=product in (LIVE88, LIVE90))
    draws = [player]
    if product in (SHOW_PACK, NOW_LATER):
        for _ in range(3):
            draws.append(eligible_player(dd, 0, 75, draws))
    return draws


def open_pack(dd, node, response, params):
    identifier = str(int(params.get('item_id', params.get('id', 0))))
    items = node(response, 'items')
    if identifier == str(LEGACY_STARTER) and dd.has_team and 'starter_ids' not in dd.state:
        if not dd.state.get('opened'):
            dd.save(dict(dd.state, opened=True))
        profile_item(node, items, item_fields(dd, dd.reward), 1, True, is_new=1)
        return

    state = deepcopy(dd.state) if dd.state is not None else {}
    receipt = state.get('opened_packs', {}).get(identifier)
    if receipt is None:
        pack = state.get('packs', {}).get(identifier)
        if pack is None:
            raise DDRequestError('This pack is unavailable.')
        product = pack['product']
        locked = pack['no_sell'] or product == DD_STARTER
        receipt = []
        for item in standard_draw(dd, product):
            quantity = give_item(state, item, no_sell=locked) + int(dd.has_team and item in dd.base_owned(state))
            receipt.append(dict(item=item, quantity=quantity, no_sell=locked, is_new=int(quantity == 1)))
        del state['packs'][identifier]
        state.setdefault('opened_packs', {})[identifier] = receipt
        dd.save(state)
    for grant in receipt:
        profile_item(node, items, item_fields(dd, grant['item']), grant['quantity'],
                     grant['no_sell'], is_new=grant['is_new'])


def choice_pack(dd, node, response, route, params):
    identifier = str(int(params.get('item_draft_pack_id', params.get('item_id', 0))))
    state = deepcopy(dd.state) if dd.state is not None else {}
    drafts = state.setdefault('choice_packs', {})
    draft = drafts.get(identifier)
    is_submit = route == 'inventory.draft_pack_submit_picks'
    if draft is None:
        pack = state.get('packs', {}).get(identifier)
        if not is_submit and pack is not None and PACKS[pack['product']].choice_sizes:
            raise DDRequestError('The recorded player pool for this reward is unavailable locally.')
        if is_submit or pack is None or not PACKS[pack['product']].choices:
            raise DDRequestError('Open an owned choice pack first.')
        product = pack['product']
        options = list(PACKS[product].choices)
        if product == AUDIO and randbelow(2):
            options.remove(541010)
        draft = dict(options=options, pick=None, no_sell=pack['no_sell'])
        drafts[identifier] = draft
        dd.save(state)
    if is_submit:
        pick = int(params.get('item_pick_ids', '0'))
        if int(params.get('current_round', 0)) != 0 or pick not in draft['options'] or draft['pick'] not in (None, pick):
            raise DDRequestError('Select one offered item for this round.')
        if draft['pick'] is None:
            draft['pick'] = pick
            draft['quantity'] = give_item(state, pick, no_sell=draft['no_sell'])
            del state['packs'][identifier]
            dd.save(state)
    selected = draft['pick']
    section = node(response, 'draft', round_current=1, round_total=1, picks_total=int(selected is None))
    current = node(section, 'picks_current')
    previous = node(section, 'picks_previous')
    for item in draft['options'] if selected is None else (selected,):
        profile_item(node, previous if selected is not None else current, item_fields(dd, item),
                     draft.get('quantity', 1), draft['no_sell'], pick_index=int(selected is not None))


def reply(dd, node, response, route, params):
    state = dd.state if dd.state is not None else new_profile()
    if route in WALLET_ROUTES:
        stubs = wallet(state)
        earned = stubs + state.get('shop_spent', 0)
        node(response, 'wallet', currency=stubs, currency_earned=earned, currency_platform=0, currency_other=0,
             faction_tickets=0, client_currency_wallet_purchased=0, client_currency_wallet_earned=stubs,
             client_faction_tickets=0, stub_cap_reached=0)
    elif route in ('arena.enter', 'arena_inventory.pack_count'):
        pack_count(dd, node, response, state, 'inventory' if route == 'arena.enter' else 'packs')
    elif route in PACK_LIST:
        list_packs(dd, node, response, state, params)
    elif route in PACK_OPEN:
        open_pack(dd, node, response, params)
    elif route == 'inventory.view':
        items = node(response, 'items')
        owned = state.get('owned_items', {})
        locked = state.get('no_sell_items', {})
        inventory = dd.base_owned(state)
        for item in sorted(inventory | {int(item) for item in owned}):
            key = str(item)
            included = item in inventory
            profile_item(node, items, item_fields(dd, item), owned.get(key, 0) + int(included),
                         included or locked.get(key, 0) > 0)
    elif route == 'inventory.check_for_rewards':
        node(response, 'items')
    elif route in ('inventory.draft_pack_open', 'inventory.draft_pack_submit_picks'):
        choice_pack(dd, node, response, route, params)
    elif route == 'show_shop_product.view':
        shelf(node, response, params)
    elif route == 'show_shop_product.view_platform_products':
        node(response, 'products')
        node(response, 'redeemables')
    elif route == 'show_shop_product.get_status':
        node(response, 'status', enabled=1)
    elif route in ('show_shop_product.buy', 'show_shop_product.purchase_complete'):
        purchase(dd, node, response, route, params)
    elif route == 'show_shop_product.redeem_all':
        welcome(dd, response, node)
    else:
        raise DDRequestError('Use the local welcome grant for onboarding items.')
