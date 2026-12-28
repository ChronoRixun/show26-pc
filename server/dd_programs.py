"""Show 26 program catalogue, native projections, and receipt-based settlement."""

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field, replace
from functools import cached_property
from hashlib import blake2s
from secrets import choice, randbelow, SystemRandom
import unicodedata

import dd_economy as economy
from dd_shop_local import LOCAL_EDITIONS, LOCAL_EDITION_ITEMS, WBC_REWARDS
from dd_progression import CURRENCY_AFFINITY, CURRENCY_STARS, TRACK_CURRENCY


THEMED, PLAYER, SPOTLIGHT, LEGACY, MULTIPLAYER = 10002, 10005, 10019, 10020, 10006
MOONSHOT, CAPTAINS, FINEST2, SPOOKY, RETRO, TOPPS, WBC, FOREVER = range(26101, 26109)
WBC99, ALL_TIME, FIELD_DREAMS, PACK_PALOOZA, ALL_STAR_GAME, HOME_RUN_DERBY = range(26109, 26115)
# The grid's background and the tilted featured reward use different texture slots.
TILE_BACKGROUNDS = {
    MOONSHOT: 'PURPLE', CAPTAINS: 'RED', TOPPS: 'YELLOW', WBC99: 'RED', ALL_TIME: 'NAVY',
    FINEST2: 'BLUE', SPOOKY: 'NAVY', RETRO: 'RED', FIELD_DREAMS: 'GREEN',
    ALL_STAR_GAME: 'RED', HOME_RUN_DERBY: 'NAVY', PACK_PALOOZA: 'PURPLE', WBC: 'GREEN',
}
MP_MODES = ('1 vs 1 Ranked', 'Ranked Co-op', 'Battle Royale', 'Events', 'Weekend Classic')
SOLO_MODES = ('Play vs CPU', 'Mini Seasons', 'Conquest', 'Diamond Quest')
ANY_MODE = MP_MODES + SOLO_MODES
ROUTES = {'program.get_filter', 'program.team_progress'}
PACK_ROUTES = economy.PACK_OPEN | {'inventory.draft_pack_open', 'inventory.draft_pack_submit_picks'}
NUMERALS = ('I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X', 'XI', 'XII')
STAT_LABELS = {'hits': 'Hits', 'runs': 'Runs', 'home_runs': 'HR', 'innings': 'IP', 'strikeouts': 'Ks',
               'pxp': 'PXP', 'wins': 'Wins', 'total_bases': 'TB', 'extra_base_hits': 'XBH',
               'stolen_bases': 'SB', 'on_base': 'Times On Base', 'owned': 'Cards', 'moment': 'Moments',
               'Collections': 'Collected', 'Showdown': 'Games', 'Conquest': 'Goals'}

STANDIN_CARDS = {}
NAME_ALIASES = {'kuehns': 'tegankuhns', 'strohnider': 'sawyerstrosnider'}
KNOWN_REWARD_CLUBS = {
    ('troytulowitzki', 'All-Star'): 'COL',
    ('troytulowitzki', 'Standout'): 'COL',
    ('jorgepolanco', 'Spooky'): 'MIN',
    ('andypages', '2026 Finest'): 'LAD',
    ('cristophersanchez', '2026 Finest'): 'PHI',
    ('masonmiller', '2026 Finest'): 'SD',
    ('cadesmith', '2026 Finest'): 'CLE',
    ('michaelwacha', '2026 Finest'): 'KC',
    ('maxfried', '2026 Finest'): 'NYY',
    ('jacoblatz', '2026 Finest'): 'TEX',
    ('dillondingler', '2026 Finest'): 'DET',
}
NATIVE_REWARD_ART = {
    'didigregorius': ('WBC_FA_GREGORIUS_DIDI', 68896, 0),
    'troytulowitzki': ('MS_COL_TULOWITZKI_TROY', 66211, 0),
}
TRACK_EXTRA_TYPES = {'stubs': 1, 'xp': 0}
REWARD_SERIES_IDS = {
    'Rookie': 10001, 'Breakout': 10002, 'All-Star': 10004, 'Awards': 10005, 'Postseason': 10006,
    'Signature': 10009, 'Milestone': 10022, 'World Baseball Classic': 10028,
    'Contributor': 10044, 'Jolt': 10046, 'Spotlight': 10047,
    'New Threads': 10050, 'Summer': 10054, '2026 All-Star': 10056, 'The Show Classics': 10061,
    'Mural': 10064, 'Cityscapes': 10065, 'Vintage': 10066, 'Field of Dreams': 10070, 'Spooky': 10071,
}


@dataclass(frozen=True)
class CardSpec:
    name: str
    series: str
    rank: int = 0
    team: str = ''
    variant: bool = False
    recorded_club: str = field(default='', repr=False)
    legacy_name: str = field(default='', repr=False)
    catalogue_uuid: str = field(default='', repr=False)
    position: str = field(default='', repr=False)

    @cached_property
    def standin(self):
        saved_spec = replace(self, name=self.legacy_name) if self.legacy_name else self
        identifier = local_id('card', repr(saved_spec))
        economy.REWARD_CARDS[identifier] = (
            f'{self.name} [local stand-in]', self.series, self.rank or 99, '')
        STANDIN_CARDS[identifier] = self
        return identifier


@dataclass(frozen=True)
class Reward:
    kind: str
    value: int | CardSpec
    no_sell: bool = True


def local_id(namespace, label):
    number = int.from_bytes(blake2s(f'{namespace}|{label}'.encode(), digest_size=4).digest(), 'big')
    return 0x20000000 | (number & 0x0fffffff)


def normalized(name):
    return ''.join(ch for ch in unicodedata.normalize('NFKD', name).casefold() if ch.isalnum())


def card_index(dd):
    if not hasattr(dd, '_dd_program_card_index'):
        index = defaultdict(list)
        for card in dd.cards.values():
            if card.imported:
                index[normalized(card.imported['name'])].append(card)
        dd._dd_program_card_index = index
    return dd._dd_program_card_index


def resolve(dd, spec):
    if dd is None:
        return spec.standin
    candidates = [card for card in card_index(dd).get(normalized(spec.name), ())
                  if normalized(card.imported['series']) == normalized(spec.series)
                  and (not spec.rank or card.rank == spec.rank)
                  and (not spec.team or card.imported['team_short_name'] == spec.team)
                  and (not spec.catalogue_uuid or card.imported['uuid'] == spec.catalogue_uuid)]
    if spec.series == 'Spooky':
        candidates = [card for card in candidates
                      if ('COLLECTION' in card.imported.get('locations', ())) == spec.variant]
    elif spec.variant and not spec.catalogue_uuid:
        candidates = [card for card in candidates if 'COLLECTION' in card.imported.get('locations', ())]
    if len(candidates) == 1:
        return candidates[0].item
    edition = LOCAL_EDITIONS.get(spec.catalogue_uuid)
    if edition and dd.make_local_edition(edition) is not None:
        return edition.item
    return spec.standin


def standin_fields(dd, spec):
    from dd import PITCH_POSITIONS, POSITIONS, RATINGS
    from dd_affinity import CLUBS, CLUB_IDS
    key = normalized(spec.name)
    key = NAME_ALIASES.get(key, key)
    cards = card_index(dd).get(key, ())
    roster = dd.reward_roster.get(key, ())
    records = dd.reward_catalogue.get(key, ())
    exact = next((row for row in records if row['uuid'] == spec.catalogue_uuid), None)
    if exact is None:
        exact = next((row for row in records if row['series'] == spec.series
                      and (not spec.rank or row['ovr'] == spec.rank)), None)
    if exact is None:
        exact = WBC_REWARDS.get(spec.catalogue_uuid)
    club = spec.team or spec.recorded_club or KNOWN_REWARD_CLUBS.get((key, spec.series))
    if not club and exact and exact['team_short_name'] != 'FA':
        club = exact['team_short_name']
    team = CLUB_IDS.get(club)
    if team is None:
        team = next((c.team for c in cards if c.team < 30),
                    next((CLUB_IDS[row['team_short_name']] for row in records
                          if CLUB_IDS.get(row['team_short_name'], 511) < 30),
                         next((c.team for c in roster if c.team < 30), 511)))
    donors = sorted((*cards, *roster), key=lambda c: (
        c.team != team, (c.imported or {}).get('series') != spec.series,
        c.art is None or c.art[2] != 0, abs(c.rank - (spec.rank or 99)), c.item))
    display = None
    if spec.series == WBC_SERIES and dd.mounted_reward_art:
        art_club = exact['team_short_name'] if exact else club or 'FA'
        display = dd.mounted_reward_art.binding(spec.name, spec.series, art_club, exact=True)
    if display is None:
        display = next((dd.reward_art[row['uuid']] for row in ((exact,) if exact else ()) + tuple(records)
                        if row['uuid'] in dd.reward_art), None)
    art = (next((c.art for c in donors if c.art is not None), NATIVE_REWARD_ART.get(key))
           if display is None else (display.handle, display.id or spec.standin, display.border_style))
    first, _, last = spec.name.partition(' ')
    club = CLUBS[team].abbreviation if team < 30 else 'FA'
    fields = dict(first_name=first, last_name=last, team_id=team, team_short_name=club,
                  original_rank=spec.rank or 99, new_rank=spec.rank or 99)
    same_series = next((row for row in records if row['series'] == spec.series), None)
    identity = exact or same_series or next(iter(records), None)
    if identity:
        fields.update(name=spec.name, display_position=identity['display_position'],
                      display_secondary_positions=', '.join(identity.get('secondary_positions', ())))
    elif donors:
        fields.update(name=spec.name, display_position=donors[0].fields()['display_position'])
    if spec.position:
        fields.update(name=spec.name, display_position=spec.position)
    if series := exact or same_series:
        fields.update(series_id=series['series_id'], series_year=series.get('series_year') or 2026,
                      series_texture_name=series.get('series_texture_name') or '')
    elif spec.series in REWARD_SERIES_IDS:
        fields['series_id'] = REWARD_SERIES_IDS[spec.series]
    if exact:
        if spec.catalogue_uuid in WBC_REWARDS:
            fields['uuid'] = exact['uuid']
        fields.update({name: exact[name] for name in RATINGS if name in exact})
        if str(exact.get('jersey_number', '')).isdecimal():
            fields['jersey_number'] = exact['jersey_number']
        for hand in ('bat_hand', 'throw_hand'):
            if exact.get(hand) in ('R', 'L', 'S'):
                fields[hand] = ('R', 'L', 'S').index(exact[hand])
    if position := fields.get('display_position'):
        fields.update(position=0 if position in PITCH_POSITIONS else POSITIONS.index(position),
                      role=PITCH_POSITIONS.index(position) if position in PITCH_POSITIONS else 7)
    if art is not None:
        fields.update(zip(('actionshot_handle', 'actionshot_id', 'border_style'), art))
    if display is None and (art is None or (art[2] == 0 and spec.series != WBC_SERIES)):
        fields.update(dd.reward_art_fields(spec.name, spec.series, club, spec.standin))
    return fields


def card(name, series, rank=0, team='', variant=False, *, recorded_club='', legacy_name='', catalogue_uuid='',
         position=''):
    spec = CardSpec(name, series, rank, team, variant, recorded_club, legacy_name, catalogue_uuid, position)
    # Saved cosmetic substitutes remain resolvable after a catalogue refresh.
    spec.standin
    return Reward('card', spec)


def item(name, kind=7, texture='', *, legacy_name='', **presentation):
    identifier = local_id('item', legacy_name or name)
    economy.ITEMS[identifier] = (name, kind, 4, texture, 0, 'DD')
    if presentation:
        economy.ITEM_PRESENTATION[identifier] = presentation
    return Reward('item', identifier)


def uniform(name, art, club, kit):
    return item(name, texture=art, **economy.local_shop.uniform_fields(art, club, kit))


def pack(product):
    return Reward('pack', product)


def xp(amount):
    return Reward('xp', amount)


def stubs(amount):
    return Reward('stubs', amount)


SHOW = pack(economy.SHOW_PACK)
BALLIN = pack(economy.BALLIN)


@dataclass(frozen=True)
class PackRule:
    description: str
    rounds: tuple = ()
    draws: tuple = ()
    band: tuple = ()
    series: str = ''
    club: int | None = None
    count: int = 1
    rare_rounds: tuple = ()
    random_offer: int = 0
    contents: tuple = ()


PACK_RULES = {}


def product(name, description, texture='PACK_THESHOW', **kwargs):
    identifier = local_id('pack', name)
    rule = PACK_RULES[identifier] = PackRule(description, **kwargs)
    economy.PACKS[identifier] = economy.Pack(name, texture, choice_sizes=tuple(len(r[1]) for r in rule.rounds))
    return identifier


def players(series, entries):
    return tuple(card(entry, series) if isinstance(entry, str) else card(entry[0], series, *entry[1:])
                 for entry in entries)


DELUXE_NAMES = ('Moonshot', 'Pipeline', 'Trade Deadline', 'All-Star Game', 'Summer', 'Vintage',
                'Mural', 'Cityscapes', 'Jackie Robinson Day', 'Candy Basket', 'New Threads',
                'World Baseball Classic')
DELUXE_SERIES = ('Moonshot', 'Pipeline', 'New Threads', '2026 All-Star', 'Summer', 'Vintage',
                 'Mural', 'Cityscapes', 'Cityscapes', 'Spooky', 'New Threads', 'World Baseball Classic')
DELUXE_STEMS = ('MOONSHOT', 'PIPELINE', 'DEADLINE', 'ASG2026', 'SUMMER', 'VINTAGE',
                'MURAL', 'CITYSCAPES', 'JRD', 'BASKET', 'NEWTHREADS', 'WBC')
DELUXE_OPTIONS = tuple(pack(product(f'{name} Deluxe Pack', 'Contains 1 Player', f'PACK_{stem}_DELUXE',
                                    series=series, band=(0, 99)))
                       for name, series, stem in zip(DELUXE_NAMES, DELUXE_SERIES, DELUXE_STEMS, strict=True))
DELUXE = product('Deluxe Choice Pack', 'Choose 1 Deluxe Pack.', 'CPACK_RANDOM_DELUXE', rounds=((1, DELUXE_OPTIONS),))
RANDOM_DELUXE = product('Deluxe Pack', 'Contains a random Deluxe Pack.', 'PACK_RANDOM_DELUXE', draws=DELUXE_OPTIONS)
PREMIER_ART = {name: f'PACK_{stem}_PREMIER' for name, stem in zip(DELUXE_NAMES, DELUXE_STEMS, strict=True)}
PREMIER_ART.update({'Chocolate Bunny': 'CPACK_CHOCOLATE_BUNNY', 'Chocolate Eggs': 'CPACK_CHOCOLATE_EGGS'})
PREMIER_OPTIONS = tuple(pack(product(f'{name} Premier Pack', 'Contains 3 Players', PREMIER_ART[name],
                                     count=3, band=(0, 99),
                                     series=dict(zip(DELUXE_NAMES, DELUXE_SERIES)).get(name, 'Egg Hunt')))
                        for name in (*DELUXE_NAMES[:9], 'Chocolate Bunny', 'Chocolate Eggs', *DELUXE_NAMES[10:]))
PREMIER = product('Premier Choice Pack', 'Choose 1 Premier Pack.', 'CPACK_RANDOM_PREMIER', rounds=((1, PREMIER_OPTIONS),))
PREMIER_RANDOM = product('Premier Pack', 'Contains 3 Players', 'PACK_RANDOM_PREMIER', count=3, band=(75, 99))
WBC_PACK = product('World Baseball Classic Pack', 'Local World Baseball Classic player draw.',
                   'PACK_WBC_DELUXE', series='World Baseball Classic', band=(0, 99))
TOPPS_INSERT = product('Special Insert Pack', 'Local Topps Update Special Insert draw.',
                       series='2026 Topps Update Series Baseball', band=(0, 99))
WBC_UNIFORM_KITS = (
    ('Australia', 'AUS', 205, 1054), ('Brasil', 'BRZ', 206, 1056), ('Canada', 'CAN', 210, 1064),
    ('Chinese Taipei', 'TAI', 204, 1040), ('Colombia', 'CMB', 211, 1066), ('Cuba', 'CUB', 200, 1042),
    ('Czechia', 'CZR', 207, 1048), ('Dominican Republic', 'DR', 215, 1074),
    ('Great Britain', 'GBR', 212, 1058), ('Israel', 'ISR', 216, 1076), ('Italy', 'ITA', 201, 1046),
    ('Japan', 'JPN', 208, 1050), ('Korea', 'KOR', 209, 1052), ('Mexico', 'MEX', 213, 1062),
    ('Netherlands', 'NED', 202, 1044), ('Nicaragua', 'NIC', 217, 1078), ('Panama', 'PAN', 203, 1068),
    ('Puerto Rico', 'PR', 218, 1070), ('USA', 'USA', 214, 1060), ('Venezuela', 'VNZ', 219, 1072),
)
WBC_UNIFORMS = product('WBC Uniforms Choice', 'Choose 2 of 20 Home and 2 of 20 Road WBC Uniforms. Items cannot be sold.',
                       'CPACK_WBC_UNIFORMS',
                       rounds=tuple((2, tuple(uniform(f'{nation} WBC {side} Uniform',
                                                      f'UNI_WBC_{stem}_{suffix}', club, home_kit + away)
                                              for nation, stem, club, home_kit in WBC_UNIFORM_KITS))
                                    for away, (side, suffix) in enumerate((('Home', 'HOME'), ('Road', 'AWAY')))))

FINEST_POOLS = (
    (('Fernando Tatis Jr.', 'Jhoan Duran', 'Shohei Ohtani'),
     ('Walbert Ureña', 'Miguel Vargas', 'Sonny Gray', 'David Bednar', 'CJ Abrams')),
    (('Andy Pages', 'Cristopher Sánchez', 'Mason Miller'),
     ('Cade Smith', 'Michael Wacha', 'Max Fried', 'Jacob Latz', 'Dillon Dingler')),
    (('Kyle Schwarber', 'Josh Hader', 'Chris Sale'),
     ('Chase DeLauter', 'Louis Varland', 'TJ Rumfield', 'Eduardo Rodriguez', 'Drew Rasmussen')),
)
FINEST_PACKS = tuple(
    product(f'2026 Finest Pack {index} Choice',
            'Choose 1 Red Diamond player item from one of two tiers: Rare (1:5): Pages, Sanchez, Miller | '
            'Base (1:1): Smith, Wacha, Fried, Latz, Dingler.' if index == 2 else
            'Choose 1 Red Diamond player. Rare 1:5. Base 1:1.',
            'CPACK_DIAMOND_PLAYER',
            rounds=((1, players('2026 Finest', (*rare, *base))),),
            rare_rounds=((1, players('2026 Finest', rare)),))
    for index, (rare, base) in enumerate(FINEST_POOLS, 1)
)
WS_REWIND_PLAYERS = (
    ('Byron Buxton', '2026 Finest', 99), ('Bryce Harper', '2026 Finest', 99),
    ('Vladimir Guerrero', 'Milestone', 99), ('Lou Boudreau', 'Awards', 99),
    ('Terry Pendleton', 'Awards', 99), ('Aníbal Sánchez', 'Milestone', 99),
    ('Ryan Braun', 'Milestone', 99), ('Jason Varitek', 'Milestone', 99),
    ('Cody Bellinger', '2026 All-Star', 98), ('Jhoan Duran', '2026 All-Star', 98),
    ('Jorge Polanco', 'Topps Now', 96), ("Darren O'Day", 'Finest', 96),
    ('Chris Sale', 'All-Star', 94), ('Alex Bregman', 'Awards', 94),
    ('Christian Yelich', 'Awards', 92), ('Trea Turner', 'Awards', 92),
    ('Geraldo Perdomo', 'World Baseball Classic', 90), ('Clayton Kershaw', 'World Baseball Classic', 90),
)
WS_REWIND = product('World Series Reward Rewind', 'Choose 1 of 6 Diamond or 1 of 12 Red Diamond player items.',
                    'CPACK_RANKED_WS_REWIND', rounds=((1, tuple(card(*row) for row in WS_REWIND_PLAYERS)),))
EVENT_REWIND_PLAYERS = (
    ('Iván Rodríguez', 'Awards', 99), ('Andy Pettitte', 'Awards', 99), ('Bobby Grich', 'Moonshot', 99),
    ('Curtis Granderson', 'Moonshot', 99), ('Harmon Killebrew', 'Field of Dreams', 99),
    ('Robin Roberts', 'Field of Dreams', 99), ('Trevor Hoffman', 'Hall of Fame', 99),
    ('Yandy Díaz', '2026 All-Star', 97), ('Nick Castellanos', 'Awards', 96), ('Roman Anthony', 'Summer', 96),
    ('Gleyber Torres', 'Vintage', 93), ('Mike Moustakas', 'Mural', 93),
    ('Carlos Cortes', 'Spotlight', 92), ('Lourdes Gurriel Jr.', 'Mexico City', 92),
    ('Michael King', 'Mexico City', 92), ('Biz Mackey', 'The Negro Leagues', 90),
    ('Colson Montgomery', 'Egg Hunt', 89), ('Freddy Peralta', 'New Threads', 89),
    ('Leo De Vries', 'Spring Breakout', 89), ('Brice Turang', 'World Baseball Classic', 88),
)
EVENT_REWIND = product('Events Rewind Choice Pack', 'Choose 1 of 20 Diamond or Red Diamond player items.',
                       'CPACK_EVENTS_REWIND', rounds=((1, tuple(card(*row) for row in EVENT_REWIND_PLAYERS)),))
DRAFT_NAMES = ('Roch Cholowsky', 'Vahn Lackey', 'Jackson Flora', 'Derek Curiel', 'Zion Rose',
               'Drew Burress', 'AJ Gracia', 'Tyler Bell', 'Jared Grindlinger', 'Trevor Condon',
               'Jacob Lombard', 'Justin Lebron', 'Liam Peterson', 'Cameron Flukey', 'Cade Townsend',
               'Carson Bolemon', 'Kuehns', 'Logan Reddemann', 'Cole Carlon', 'Bo Lowrance',
               'Aiden Ruiz', 'Caden Sorrell', 'Strohnider', 'Brody Bumila')
DRAFT = product('2026 MLB Draft Choice Pack',
                'Choose 1 Red Diamond 2026 MLB Draft player item. Base, Mid, Rare or Variant.',
                'CPACK_MLBDRAFT_CHOOSE1',
                rounds=((1, (*players('2026 Draft', DRAFT_NAMES),
                             card('Roch Cholowsky', '2026 Draft', 99, variant=True))),))
VAULT_NAMES = (
    ('Dick Allen', 'Awards'), ('Mike Trout', 'Awards', 99), ('Larry Walker', 'Finest', 99),
    ('Ozzie Smith', 'Awards'), ('Ryan Sloan', 'Pipeline'), ('Franklin Arias', 'Pipeline'),
    ('Theo Gillen', 'Pipeline'), ('Rainiel Rodríguez', 'Pipeline'), ('Leo De Vries', 'Pipeline'),
    ('Adrián Beltré', 'Awards'), ('Billy Wagner', 'Finest', 99), ('Willie McGee', 'Awards'),
    ('Byron Buxton', '2026 Finest'), ('Geraldo Perdomo', 'Awards', 99),
    ('Roch Cholowsky', '2026 Draft'), ('Yoshinobu Yamamoto', '2026 Finest'),
    ('Vahn Lackey', '2026 Draft'), ('Jackson Flora', '2026 Draft'), ('Derek Curiel', '2026 Draft'),
    ('Zion Rose', '2026 Draft'), ('Bryce Harper', '2026 Finest'), ('Lance Berkman', 'Postseason', 97),
    ('Chris Sale', '2026 Finest'), ('Derek Jeter', 'Jolt'), ('Ted Simmons', 'Jolt'),
    ('Trey Yesavage', 'Cityscapes', 96), ('Samuel Basallo', '2026 Topps Update Series Baseball'),
    ('Carlos Santana', 'Spooky'), ('Ken Griffey Jr.', 'Finest', 99), ('Shohei Ohtani', '2026 Finest'),
)
VAULT = product('Vault Choice Pack', 'Choose 1 of 2 Diamond player items.',
                'CPACK_VAULT_CHOOSE1', rounds=((1, tuple(card(*row) for row in VAULT_NAMES)),), random_offer=2)
HEADLINER_NAMES = (
    ('Corey Kluber', 'Milestone'), ('Cool Papa Bell', 'The Negro Leagues', 99),
    ('Hank Thompson', 'The Negro Leagues'), ('Ted Radcliffe', 'The Negro Leagues'),
    ('Joe Morgan', 'Hall of Fame', 99), ('Cliff Lee', 'Awards'), ('Bobby Doerr', 'Standout', 92),
    ('Graig Nettles', 'Awards'), ('Dave Parker', 'Awards'), ('Rick Ferrell', '2nd Half Heroes', 91),
    ('Phil Rizzuto', 'Awards'), ('Jeff Suppan', 'Awards'), ('Tony Oliva', 'Awards'),
    ('Trevor Story', 'Milestone', 97), ('Gary Carter', 'Awards'), ('Matt Chapman', 'Awards'),
    ('Steve Finley', 'Awards'), ('Iván Rodríguez', 'Awards', 95), ('Andy Pettitte', 'Awards'),
    ('Adam Jones', 'Awards'), ('Jake Arrieta', '2nd Half Heroes', 93), ('Gil Hodges', 'Awards'),
    ('Tommy Edman', 'Awards', 91), ('Brian Roberts', 'Spooky'), ('Mark McGwire', 'Spooky'),
    ('Trevor Hoffman', 'Hall of Fame'),
)
HEADLINER_CHOICE = product('Headliners Choice Pack', 'Choose 1 Diamond or better from Headliner Packs 1-33.',
                           'CPACK_HEADLINERS_PLAYER_ANY',
                           rounds=((1, tuple(card(*row) for row in HEADLINER_NAMES)),))

# These existing XP Path products use the same nested pack selections.
ULTRA_OPTIONS = tuple(pack(product(f'{name} Ultra Pack', 'Contains 5 Players', f'PACK_{stem}_ULTRA',
                                  count=5, band=(0, 99), series=series))
                      for name, series, stem in zip(DELUXE_NAMES, DELUXE_SERIES, DELUXE_STEMS, strict=True)
                      if name != 'Candy Basket')
for identifier, options, description in (
    (economy.FINEST, tuple(map(pack, FINEST_PACKS)), 'Choose 1 2026 Finest Choice Pack.'),
    (economy.ULTRA_FINEST, (*map(pack, FINEST_PACKS), *ULTRA_OPTIONS), 'Choose 1 Ultra Pack or Finest Choice Pack.'),
):
    PACK_RULES[identifier] = PackRule(description, rounds=((1, options),))


@dataclass(frozen=True)
class Task:
    key: str
    name: str
    target: int
    points: int
    group: str
    stat: str = ''
    description: str = ''
    modes: tuple = ANY_MODE
    repeatable: bool = False
    selector: tuple = ()
    length: str = ''
    link_id: int = 0
    reward: Reward | None = None
    provenance: str = 'recorded'
    difficulty: str = 'Veteran'
    goals: tuple = ()
    limits: tuple = ()
    actor: str = ''
    opponent: int | None = None
    opponent_clubs: tuple = ()
    innings: int = 0
    stadium: int | None = None
    progress_label: str = ''
    action_label: str = ''

    @property
    def scale(self):
        return 3 if self.stat in ('innings', 'pxp') else 1


@dataclass(frozen=True)
class Program:
    id: int
    key: str
    name: str
    levels: tuple
    tasks: tuple
    group: int = THEMED
    subtitle: str = ''
    provenance: str = 'recorded'
    bonus: tuple = ()
    club: int | None = None
    group_descriptions: tuple = ()
    local_levels: tuple = ()


def mission(key, name, target, points, group, stat, *, description='', modes=ANY_MODE,
            repeatable=False, selector=(), reward=None, provenance='recorded'):
    return Task(key, name, target, points, group, stat, description, modes, repeatable,
                selector, reward=reward, provenance=provenance)


def moment(name, length, goals, points, group='Moments', provenance='recorded'):
    return Task(f'moment-{normalized(name)}', name, 1, points, group, 'moment',
                goals or 'Goals unread', ('Moments',), length=length,
                provenance=provenance if goals else f'{provenance}; goals unread')


def linked(key, name, target, points, category, description='', link_id=0):
    return Task(key, name, target, points, name, category, description, (category,), link_id=link_id)


def evenly(step, rewards):
    return tuple((index * step, entries) for index, entries in enumerate(rewards, 1))


def with_xp(reward, amount):
    return (reward, xp(amount))


WBC_SERIES = 'World Baseball Classic'
WBC_NAMES = ('Duque Hebbert', 'Druw Jones', 'Spencer Horwitz', 'Ezequiel Tovar', 'Sandy Alcántara',
             'Juan Soto', 'Harrison Bader', 'Mark Vientos', 'Jackson Chourio', 'Didi Gregorius')
WBC_CARDS = tuple(card(name, WBC_SERIES, rank) for rank, name in enumerate(WBC_NAMES, 80))


def wbc_card(name, rank):
    record = next(row for row in WBC_REWARDS.values()
                  if row['ovr'] == rank and normalized(row['name']) == normalized(name))
    return card(name, WBC_SERIES, rank, position=record['display_position'], catalogue_uuid=record['uuid'])


def wbc_bat(country):
    texture = 'BATSKIN_WBC_' + country.replace(' ', '').upper()
    return item(f'WBC {country} Bat', 2, texture, slot_type_id=0)


WBC_LEVELS = evenly(5, (
    (pack(WBC_UNIFORMS), pack(WBC_UNIFORMS)), (WBC_CARDS[0],), (wbc_bat('Nicaragua'),),
    with_xp(WBC_CARDS[1], 4000), (wbc_bat('Netherlands'),), (WBC_CARDS[2],),
    (wbc_bat('Israel'),), with_xp(WBC_CARDS[3], 4000), (wbc_bat('Venezuela'),),
    (WBC_CARDS[4],), (pack(WBC_PACK),), with_xp(WBC_CARDS[5], 4000), (wbc_bat('Dominican Republic'),),
    (WBC_CARDS[6],), (SHOW,), with_xp(WBC_CARDS[7], 4000), (SHOW, SHOW), (WBC_CARDS[8],), (SHOW, SHOW),
    with_xp(WBC_CARDS[9], 4000),
))
WBC_TASKS = (
    *(moment(f'{name} - {nation}', length, goals, 3) for name, (nation, length, goals) in zip(WBC_NAMES, (
        ('Nicaragua', '3 outs', 'Pitch 1 Inning. Do Not Give Up 2 Runs.'),
        ('Netherlands', '', ''), ('Israel', '1 game', 'Tally 2 TB.'),
        ('Venezuela', '1 game', 'Tally 3 TB.'),
        ('Dominican Republic', '3 outs', 'Pitch 1 Inning. Do Not Give Up 1 Run. Strike Out 1 Batter.'),
        ('Dominican Republic', '', ''), ('Israel', '1 PA', 'Tally 1 Hit. Tally 1 RBI.'),
        ('Nicaragua', '', ''), ('Venezuela', '1 game', 'Tally 1 Hit.'), ('Netherlands', '1 game', 'Tally 1 XBH.'),
    ))),
    *(mission(f'pool-{i}', f'{text} w/ {name}', count, 4, 'Pool D Player Missions', stat,
              selector=('exact', (reward.value,)))
      for i, (name, reward, (text, count, stat)) in enumerate(zip(WBC_NAMES, WBC_CARDS, (
          ('3 IP', 3, 'innings'), ('Get On Base 3 Times', 3, 'on_base'), ('2 XBH', 2, 'extra_base_hits'),
          ('3 Hits', 3, 'hits'), ('10 Ks', 10, 'strikeouts'), ('3 XBH', 3, 'extra_base_hits'),
          ('Get On Base 5 Times', 5, 'on_base'), ('3 XBH', 3, 'extra_base_hits'), ('5 Hits', 5, 'hits'),
      )))),
    *(mission(f'series-{stat}', label, count, 3, 'Series Missions', stat, selector=('series', WBC_SERIES),
              description=f'{label} with WBC series players. This mission generates progress for all four Pool programs!')
      for label, count, stat in (('30 IP', 30, 'innings'), ('60 Ks', 60, 'strikeouts'),
                                 ('50 Hits', 50, 'hits'), ('30 XBH', 30, 'extra_base_hits'),
                                 ('20 HR', 20, 'home_runs'))),
    mission('pool-pxp-1', 'REPEATABLE: Tally 2,000 PXP with Pool D Program rewards', 2000, 4,
            'Pool D PXP Missions', 'pxp', repeatable=True,
            selector=('exact', tuple(reward.value for reward in WBC_CARDS)),
            provenance='local (recorded Pool D rewards used as eligibility)'),
    mission('pool-pxp-2', 'REPEATABLE: Tally 2,000 PXP with Pool D Program rewards', 2000, 4,
            'Pool D PXP Missions', 'pxp', repeatable=True, selector=('unread',),
            provenance='recorded; eligible player list unread'),
    linked('showdown', 'Defeat the Showdown Final Boss', 1, 10, 'Showdown',
           'Face off against WBC series pitchers, including Final Boss Abner Uribe.'),
)

FINEST = '2026 Finest'
FINEST_CARDS = (
    card('Shane Baz', FINEST, 99, recorded_club='BAL', legacy_name='Paz'),
    card('Trevor Megill', FINEST, 99, recorded_club='MIL'),
    *players(FINEST, (
        ('Jake McCarthy', 99), ('Otto Lopez', 99), ('Sean Burke', 99),
        ('Adrian Morejon', 99), ('Drake Baldwin', 99), ('Jackson Merrill', 99), ('Isaac Paredes', 99),
        ('Rafael Devers', 99), ('Yoshinobu Yamamoto', 99),
    )),
)
FINEST_LEVELS = (
    *zip((5, 10, 20, 30, 40, 50, 60, 70, 80, 90), (with_xp(reward, 1000) for reward in FINEST_CARDS[:-1])),
    (95, (pack(FINEST_PACKS[1]),)), (100, with_xp(FINEST_CARDS[-1], 1000)),
)
FINEST_TASKS = (
    *(moment(f'2026 Finest {name}', length, goals, 6)
      for name, length, goals in (('McCarthy', '', ''), ('Lopez', '', ''), ('Baldwin', '1 game', 'Tally 1 XBH.'),
                                  ('Devers', '', ''), ('Yamamoto', '3 outs',
                                                      'Pitch 1 Inning. Strike Out 1. Do Not Give Up 3 Runs.'))),
    *(mission(f'program-{count}-{stat}', f'{"REPEATABLE: " if count == 4000 else ""}{count:,} {label}',
              count, 10, '2026 Finest 2 Program Missions', stat, repeatable=count == 4000,
              selector=('exact', tuple(reward.value for reward in FINEST_CARDS)))
      for count, label, stat in ((5, 'Hits', 'hits'), (5, 'IP', 'innings'), (500, 'PXP', 'pxp'),
                                 (1500, 'PXP', 'pxp'), (2500, 'PXP', 'pxp'), (4000, 'PXP', 'pxp'))),
    *(mission(f'finest-{count}-{stat}', f'{"REPEATABLE: " if count == 6000 else ""}{count:,} {label}',
              count, 10 if stat == 'pxp' else 5, '2026 Finest Series Missions', stat,
              repeatable=count == 6000, selector=('series', FINEST),
              provenance='recorded; stars uncertain' if stat in ('innings', 'strikeouts') else 'recorded')
      for count, label, stat in ((15, 'Hits', 'hits'), (8, 'XBH', 'extra_base_hits'), (10, 'IP', 'innings'),
                                 (15, 'Ks', 'strikeouts'), (5000, 'PXP', 'pxp'), (6000, 'PXP', 'pxp'))),
    *(mission(f'any-{stat}', f'26 {label}', 26, 10, 'Stat Missions', stat)
      for label, stat in (('Hits', 'hits'), ('IP', 'innings'), ('Ks', 'strikeouts'))),
    linked('finest1', 'BONUS: 2026 Finest 1 Program Collection', 1, 20, 'Collections',
           'Collect 2026 Finest Pete Crow-Armstrong. Collected will be non-sellable.', 27301),
)

TOPPS_SERIES = '2026 Topps Update Series Baseball'
TOPPS_PLAYERS = ('Kevin McGonigle', 'Chase Burns', 'Samuel Basallo', 'Paul Skenes', 'Bobby Witt Jr.')
TOPPS_TRACK = evenly(5, ((SHOW, SHOW), with_xp(card(TOPPS_PLAYERS[0], TOPPS_SERIES), 1000), (SHOW,),
                         with_xp(card(TOPPS_PLAYERS[1], TOPPS_SERIES, 99), 2000), (SHOW,) * 5,
                         with_xp(card(TOPPS_PLAYERS[2], TOPPS_SERIES, 99), 3000), (SHOW,) * 5,
                         with_xp(card(TOPPS_PLAYERS[3], TOPPS_SERIES, 99), 4000)))
TOPPS_TASKS = tuple(
    mission(f'topps-{index}', f'500 PXP w/ any {name}', 500, 10,
            '2026 Topps Update Series Baseball - Black Gold', 'pxp',
            selector=('names', (name,)), reward=pack(TOPPS_INSERT) if index == 4 else None,
            description=f'Tally 500 Parallel XP with any {name}.'
            + (' This mission generates progress for all three 2026 Topps Update Series Baseball programs.'
               if index == 4 else ''))
    for index, name in enumerate(TOPPS_PLAYERS)
)

RETRO_LEVELS = evenly(10, (
    with_xp(card('Brooks Robinson', 'Awards', 99), 1000), with_xp(card('Tom Glavine', 'Awards', 99), 1000),
    with_xp(card('Bob Gibson', 'Awards', 99), 1000), with_xp(pack(DELUXE), 1000),
    with_xp(card('David Ortiz', 'Awards', 99), 2026),
))
RETRO_TASKS = (
    *(moment(name, length, goals, 3, 'Retro World Series Moments') for name, length, goals in (
        ("Freeman's Walk-Off Slam", '1 PA', 'Hit 1 HR. Tally 4 RBI.'),
        ('Springer Leads Astros to First Championship', '1 PA', 'Hit 1 HR.'),
        ('Seager Wins World Series MVP Twice', '1 PA', 'Hit 1 HR.'),
        ('Robinson Dominates Reds in 1970', '1 game', 'Tally 4 TB.'),
        ('Yamamoto Secures Dodgers Repeat', '3 outs', 'Pitch 1 Inning. Do Not Give Up 1 Run.'),
        ("Glavine Gives Atlanta its 90's Title", '3 outs', 'Pitch 1 Inning. Do Not Give Up 1 Run. Strike Out 1.'),
        ('Pujols Ties MLB Postseason Record', '', ''),
        ('Gibson Goes 3-0 in 1967', '3 outs', 'Pitch 1 Inning. Strike Out 1. Do Not Give Up 1 Run.'),
        ("Cardinals Can't Get Ortiz Out in 2013", '', ''),
        ("Mazeroski's Game 7 Walk-Off", '1 PA', 'Hit 1 HR.'),
    )),
    *(mission(f'retro-{team}', f'{count:,} PXP w/ {name}', count, 5,
              f'{year} World Series Missions', 'pxp', selector=('club', team))
      for team, name, count, year in (('NYY', 'Yankees', 270, 'Retro'), ('STL', 'Cardinals', 110, 'Retro'),
                                      ('TB', 'Rays', 2026, '2026'), ('MIL', 'Brewers', 2026, '2026'))),
)

SPOOKY_NAMES = ('Randy Johnson', 'Jorge Polanco', 'Carlos Santana', 'Sammy Sosa', 'Willie Mays', 'Bo Bichette',
                'Kerry Wood', 'Clay Buchholz', 'Gary Sheffield', 'Mark McGwire', 'J.R. Richard', 'Andrew Miller',
                'Brian Roberts')
SPOOKY_TRACK = evenly(5, (
    (item('Spider Web Banner', texture_name_sm='PROFILEBANNER_SPIDER_SM', sub_category_id=10006),),
    (pack(RANDOM_DELUXE),), (item('Mummy Icon', texture_name_lg='ICON_MUMMY_LG', sub_category_id=10005),),
    with_xp(card('J.R. Richard', 'Spooky', 99), 4000),
    (item('Werewolf Icon', texture_name_lg='ICON_WEREWOLF_LG', sub_category_id=10005),), (pack(RANDOM_DELUXE),),
    (pack(DRAFT),), with_xp(card('Mark McGwire', 'Spooky', 99), 4000),
    (item('Werewolf Howl', texture='UNLOCKABLE_STADIUMSOUNDS', sub_category_id=10001),),
    (pack(RANDOM_DELUXE),), (pack(PREMIER),), with_xp(card('Sammy Sosa', 'Spooky', 99), 4000),
    (item('Goat Scream', texture='UNLOCKABLE_STADIUMSOUNDS', sub_category_id=10001),),
    (pack(RANDOM_DELUXE),), (pack(VAULT),),
    with_xp(card('Andrew Miller', 'Spooky', 99), 4000),
    (item('Happy Halloween Bat', 2, 'BATSKIN_HAPPYHALLOWEEN', slot_type_id=0),),
    (pack(DELUXE),), (pack(HEADLINER_CHOICE),),
    with_xp(card('Jorge Polanco', 'Spooky', 99, recorded_club='MIN'), 4000),
))
SPOOKY_TASKS = (
    *(moment(label, length, goals, 4, 'Spooky Moments') for label, length, goals in (
        ('Spooky Velocity (J.R. Richard)', '3 outs', 'Pitch 1 Inning. Strike Out 1. Do Not Give Up 2 Runs.'),
        ('Spooky Exit Velocity (Mark McGwire)', '1 game', 'Tally 1 XBH.'),
        ('Spooky Pop (Sammy Sosa)', '1 game', 'Tally 4 TB.'),
        ('Spooky Break (Andrew Miller)', '3 outs', 'Pitch 1 Inning. Strike Out 1. Do Not Give Up 3 Runs.'),
        ('Spooky Tools', '', ''),
    )),
    *(mission(f'spooky-{count}', f'{count:,} PXP w/ {label}', count, 4, 'Spooky Missions', 'pxp',
              selector=selector) for label, count, selector in (
        ('Live Series', 1026, ('series', 'Live')), ('Moonshot Series', 1027, ('series', 'Moonshot')),
        ('Topps Now Series', 1028, ('series', 'Topps Now')), ('2B', 1029, ('position', '2B')),
        ('Switch-Hitters', 1030, ('hand', 'S')),
    )),
    linked('diamond-quest', 'Spooky Diamond Quest Collection!', 1, 20, 'Collections',
           'Collect Spooky Kerry Wood or Spooky Bo Bichette.', 27302),
    linked('mini-seasons', 'Spooky Mini Seasons Collection!', 1, 20, 'Collections',
           'Collect Spooky Clay Buchholz.', 27303),
    *(Task(f'variant-{index}', f'Collect {name} and his Variant Voucher', 2, 1,
           'Spooky Series Variant Exchanges and Collection', 'Collections',
           f'Collect Spooky {name} and his Variant Voucher to unlock the Variant art.',
           ('Collections',), link_id=27310 + index) for index, name in enumerate(SPOOKY_NAMES)),
    linked('conquest', 'Spooky Conquest', 1, 20, 'Conquest', 'Complete all Repeatable Spooky Map goals.'),
)

CAPTAIN_TRACK = evenly(5, (
    with_xp(card('Rafael Palmeiro', 'Captain', 99, 'TEX'), 4000), (BALLIN,),
    with_xp(card('Carlos Correa', 'Captain', 99, 'HOU'), 4000), (pack(DELUXE),),
    with_xp(card('Ketel Marte', 'Captain', 99, 'ARI'), 4000),
))
CAPTAIN_TASKS = tuple(mission(f'captain-{index}', label, count, 5, 'Drop 1 Missions', stat,
                              selector=selector, description=description)
                      for index, (label, count, stat, selector, description) in enumerate((
    ('1,000 PXP w/ Captains', 1000, 'pxp', ('series_any', ('Captain', 'Jolt')),
     'Tally 1,000 Parallel XP with Captain Series and/or Jolt Series players.'),
    ('10 Hits w/ Left-Handed Hitters', 10, 'hits', ('hand', 'L'), 'Tally 10 Hits with any left-handed hitters.'),
    ('10 Hits w/ Right-Handed Hitters', 10, 'hits', ('hand', 'R'), 'Tally 10 Hits with any right-handed hitters.'),
    ('5 XBH w/ ALCS/NLCS MVP Hitters', 5, 'extra_base_hits',
     ('names', ('Albert Pujols', 'David Ortiz', 'Ryan Howard', 'Jose Altuve', 'Vladimir Guerrero Jr.')),
     'Tally 5 XBH with hitters who won an ALCS or NLCS MVP Award.'),
    ('3 IP w/ ALCS/NLCS MVP Pitchers', 3, 'innings',
     ('names', ('Roy Oswalt', 'CC Sabathia', 'Michael Wacha', 'Andrew Miller', 'Freddy Peralta')),
     'Pitch 3 Innings with pitchers who won an ALCS or NLCS MVP Award.'),
)))

MOONSHOT_TRACK = evenly(10, tuple(
    () if index == 1 else (pack(FINEST_PACKS[index // 5 - 1]),) if index in (5, 10, 15)
    else (pack(EVENT_REWIND),) * (2 if index in (17, 20) else 1) for index in range(1, 21)
))


def counting(group, stat, noun, verb, targets, points, where, modes):
    return tuple(mission(f'{stat}-{count}', f'{group} Part {part}', count, credit, f'{group} Missions', stat,
                         description=f'{verb} {count:,} {noun} {where}.', modes=modes)
                 for part, count, credit in zip(NUMERALS, targets, points))


MOONSHOT_WHERE = 'in the Forever Moonshot Event'
MOONSHOT_TASKS = (
    mission('pxp-repeat', f'REPEATABLE: Tally 15,000 Parallel XP {MOONSHOT_WHERE}', 15000, 5,
            'Repeatable Mission', 'pxp', modes=('Events',), repeatable=True),
    *counting('Hits', 'hits', 'hits', 'Tally', (25, 50, 75, 100, 150), (10, 10, 10, 10, 15),
              MOONSHOT_WHERE, ('Events',)),
    *counting('Runs', 'runs', 'runs', 'Score', (25, 50, 75, 100, 150), (10,) * 5, MOONSHOT_WHERE, ('Events',)),
    *counting('Home Run', 'home_runs', 'home runs', 'Tally', (5, 15, 25, 35, 50), (10, 15, 15, 15, 20),
              MOONSHOT_WHERE, ('Events',)),
)

FOREVER_CARDS = {
    2: ('Ketel Marte', WBC_SERIES, 85), 3: ('Raidel Martínez', WBC_SERIES, 86),
    4: ('Xander Bogaerts', WBC_SERIES, 87), 5: ('Willi Castro', WBC_SERIES, 88),
    6: ('Kazuma Okamoto', WBC_SERIES, 88), 7: ('Nolan McLean', WBC_SERIES, 89),
    8: ('Ceddanne Rafaela', WBC_SERIES, 89), 9: ('Will Smith', WBC_SERIES, 90),
    12: ('Craig Kimbrel', 'All-Star', 90), 13: ('Gerrit Cole', 'All-Star', 90),
    14: ('Eddie Murray', 'All-Star', 91), 15: ('José Altuve', 'Postseason', 91),
    16: ('Anthony Santander', 'Awards', 92), 19: ('Anthony Volpe', 'Awards', 92),
    20: ('Nico Hoerner', 'Awards', 92), 21: ('Max Fried', 'Awards', 93),
    22: ('Freddie Freeman', 'Standout', 93), 23: ('Bryce Harper', '2nd Half Heroes', 94),
    26: ('Billy Williams', 'Awards', 94), 27: ('Jonathan Broxton', 'Standout', 94),
    28: ('Wally Joyner', 'Standout', 95), 29: ('Jazz Chisholm Jr.', 'Milestone', 95),
    30: ('Nolan Ryan', 'Standout', 96),
    33: ('Andy Pages', '2026 All-Star', 96), 34: ('Travis Bazzana', '2026 All-Star', 96),
    35: ('Shea Langeliers', '2026 All-Star', 97), 36: ('CJ Abrams', '2026 All-Star', 97),
    37: ('Paul Skenes', '2026 All-Star', 98), 40: ('Ian Kinsler', 'Awards', 98),
    41: ('Jim Johnson', 'Milestone', 98), 42: ('Roy Oswalt', 'Finest', 99),
    43: ('Shawn Green', 'Awards', 99), 44: ('Honus Wagner', 'Milestone', 99),
    47: ('Dontrelle Willis', 'Milestone', 99), 48: ('Tony Fernández', 'Awards', 99),
    49: ('Johnny Bench', 'Hall of Fame', 99), 50: ('Ron Santo', 'Hall of Fame', 99),
    51: ('Alfonso Soriano', 'Signature', 99), 54: ('Pop Lloyd', 'The Negro Leagues', 99),
    55: ('Peanut Johnson', 'The Negro Leagues', 99), 56: ('Fred McGriff', 'Hall of Fame', 99),
    57: ('Rollie Fingers', 'Awards', 99), 58: ('Bernie Williams', 'Milestone', 99),
    61: ('Hank Greenberg', 'Awards', 99), 62: ('Pete Hill', 'The Negro Leagues', 99),
    63: ('Josh Gibson', 'The Negro Leagues', 99), 64: ('Garrett Crochet', 'Milestone', 99),
    65: ('George Brett', 'Milestone', 99),
}
FOREVER_BATS = {
    1: ('Comic Powers', 'BATSKIN_COMICPOWERS'),
    10: ('Crayon', 'BATSKIN_CRAYON'),
    17: ('Ivy', 'BATSKIN_IVY'),
    24: ('Dragon Fire', 'BATSKIN_DRAGONFIRE'),
    31: ('Kaboom!', 'BATSKIN_KABOOM'),
    38: ('Vintage Wood', 'BATSKIN_VINTAGEWOOD'),
    45: ('Ice Cream', 'BATSKIN_ICECREAM'),
    52: ('Bear Attack', 'BATSKIN_BEARATTACK'),
    59: ('Goose on the Loose', 'BATSKIN_GOOSE'),
    66: ('Victus Warhawk', 'BATSKIN_VICTUSWARHAWK'),
}
FOREVER_RECORDED_CLUBS = {
    12: ('CHC', '2021 Cubs All-Star (name unread)'),
    23: ('PHI', '2021 Phillies 2nd Half (name unread)'),
    30: ('TEX', '1991 Rangers Standout pitcher (name unread)'),
}


def forever_level(index):
    if index in FOREVER_BATS:
        name, texture = FOREVER_BATS[index]
        return (item(f'{name} Bat', 2, texture),)
    if index not in FOREVER_CARDS:
        return (pack(WS_REWIND),) * (2 if index in (67, 70) else 1)
    club, old_name = FOREVER_RECORDED_CLUBS.get(index, ('', ''))
    reward = replace(card(*FOREVER_CARDS[index], recorded_club=club, legacy_name=old_name), no_sell=False)
    return with_xp(reward, 10000) if index + 1 in FOREVER_BATS else (reward,)


FOREVER_TRACK = tuple((2500 if i == 1 else (i - 1) * 5000, forever_level(i)) for i in range(1, 72))
MP_WHERE = 'in any multiplayer mode'
EARLY_POINTS = (5000,) * 4
FOREVER_TASKS = (
    mission('pxp-repeat', 'REPEATABLE: Tally 26,000 Parallel XP in any multiplayer mode', 26000, 10000, 'THE WHEEL!',
            'pxp', modes=MP_MODES, repeatable=True),
    *counting('Hits', 'hits', 'hits', 'Tally', (*range(25, 101, 25), *range(150, 501, 50)),
              EARLY_POINTS + (10000,) * 8, MP_WHERE, MP_MODES),
    *counting('Ks', 'strikeouts', 'batters', 'Strike out', (*range(25, 101, 25), *range(150, 301, 50)),
              EARLY_POINTS + (10000,) * 4, MP_WHERE, MP_MODES),
    *counting('Home Run', 'home_runs', 'home runs', 'Tally', (5, 15, 25, 35, 50),
              (5000, 10000, 10000, 10000, 15000), MP_WHERE, MP_MODES),
    *counting('Runs', 'runs', 'runs', 'Score', (*range(25, 101, 25), *range(150, 301, 50)),
              EARLY_POINTS + (10000,) * 4, MP_WHERE, MP_MODES),
    *counting('Stolen Base', 'stolen_bases', 'bases', 'Steal', range(10, 51, 10), (10000,) * 5, MP_WHERE, MP_MODES),
)

from dd_programs_015 import build_programs

_NEW_PROGRAMS = build_programs()
PROGRAMS = {program.id: program for program in (
    Program(MOONSHOT, 'moonshot', 'Forever Moonshot Event', MOONSHOT_TRACK, MOONSHOT_TASKS,
            subtitle='Earn Events Rewind Choice Packs!'),
    Program(CAPTAINS, 'captains', 'Captain Blizzard Drop 1', CAPTAIN_TRACK, CAPTAIN_TASKS, subtitle='Drop 1!'),
    *_NEW_PROGRAMS[:2],
    Program(FINEST2, 'finest2', '2026 Finest 2', FINEST_LEVELS, FINEST_TASKS, subtitle='Earn Yoshinobu Yamamoto!'),
    Program(SPOOKY, 'spooky', 'Spooky', SPOOKY_TRACK, SPOOKY_TASKS, subtitle='Earn Jorge Polanco!'),
    Program(RETRO, 'retro', 'Retro World Series', RETRO_LEVELS, RETRO_TASKS, subtitle='Earn David Ortiz!'),
    Program(TOPPS, 'topps', '2026 Topps Update Series Baseball - Black Gold', TOPPS_TRACK, TOPPS_TASKS,
            subtitle='Earn Paul Skenes!'),
    *_NEW_PROGRAMS[2:],
    Program(WBC, 'wbc', 'World Baseball Classic Pool D', WBC_LEVELS, WBC_TASKS, subtitle='Earn Didi Gregorius!'),
    Program(FOREVER, 'multiplayer', 'Multiplayer Forever', FOREVER_TRACK, FOREVER_TASKS, MULTIPLAYER,
            bonus=(stubs(500), SHOW, pack(PREMIER_RANDOM), pack(economy.LIVE88), pack(VAULT))),
)}


def blank_pack(dd, node, parent, product_id, *, tag='item', count=1, no_sell=True, preview=False):
    definition = {'product': product_id, 'no_sell': no_sell}
    row = economy.pack_row(node, parent, product_id, definition, count)
    row.tag = tag
    rule = PACK_RULES.get(product_id)
    if rule:
        row.set('description', rule.description)
        if preview:
            exclusives = row.find('item_exclusives')
            for option in (*rule.draws, *rule.contents, *(option for _, options in rule.rounds for option in options)):
                reward_face(dd, node, exclusives, option, tag='item_exclusive', preview=option.kind == 'pack')
    return row


def reward_face(dd, node, parent, reward, *, tag='item', quantity=1, preview=False):
    if reward.kind == 'pack':
        return blank_pack(dd, node, parent, reward.value, tag=tag, count=quantity,
                          no_sell=reward.no_sell, preview=preview)
    identifier = resolve(dd, reward.value) if reward.kind == 'card' else reward.value
    face = economy.profile_item(node, parent, economy.item_fields(dd, identifier), quantity, reward.no_sell)
    face.set(economy.ITEM_LABEL_FIELD, face.get('name'))
    face.tag = tag
    node(face, 'item_exclusives')
    return face


def tier_row(dd, node, parent, level, threshold, rewards, points, claimed):
    items = [reward for reward in rewards if reward.kind not in ('xp', 'stubs')]
    extras = [reward for reward in rewards if reward.kind in ('xp', 'stubs')]
    primary = items[0] if items else None
    visible = node(parent, 'reward', level=level, tickets_required=threshold, cur_val=points,
                   no_sell=int(primary.no_sell) if primary else 0,
                   is_claimed=int(claimed), status_index=int(claimed),
                   stage_level_9irt____=level, reward_status_aafaaa9agx_5=threshold,
                   label_index=1 if primary else 2,
                   display_index=3 if primary and extras else 1 if primary else 2)
    if primary:
        face = reward_face(dd, node, visible, primary, quantity=items.count(primary), preview=True)
        for field in ('id', 'type_id', 'name'):
            visible.set(field, face.get(field))
        if primary.kind == 'pack':
            visible.set('texture_name', face.get('texture_name'))
        if not primary.no_sell:
            # The native card widget treats zero as a populated No Sell marker.
            visible.set('no_sell', '-1')
            face.set('no_sell', '-1')
    else:
        name = 'XP' if not extras or extras[0].kind == 'xp' else 'Stubs'
        visible.attrib.update(id='0', type_id='-1', name=name)
        node(visible, 'item', id=0, item_id=0, type_id=-1, name=name, quantity=0)
    group = node(visible, 'extras')
    for reward in extras:
        node(group, 'extra', amount=reward.value, type_index=TRACK_EXTRA_TYPES[reward.kind],
             label='XP' if reward.kind == 'xp' else 'Stubs')
    if not extras:
        node(group, 'extra', amount=0, type_index=0, label='XP' if not primary else '')
    if not rewards:
        visible.set('provenance', 'XP amount unread')
    return visible


def saved_program(state, program):
    saved = state.get('dd_programs', {}).get(str(program.id), {})
    if saved and program.club is not None and not saved.get('affinity_v2'):
        from dd_affinity import upgrade_progress
        return upgrade_progress(program, saved)
    return saved


def task_row(dd, node, parent, program, task, units, *, tag='goal'):
    total = units.get(task.key, 0) // task.scale
    progress = total % task.target if task.repeatable else min(total, task.target)
    kind = {'moment': 1, 'Collections': 3, 'Exchange': 4, 'Showdown': 5, 'Conquest': 6}.get(task.stat, 2)
    moments = MOMENTS
    if program.club is not None:
        from dd_affinity import MOMENTS as affinity_moments
        moments = affinity_moments
    moment = next((m for m in moments if m.program.id == program.id and m.task.key == task.key), None)
    row = node(parent, tag, id=moment.id if moment else local_id('task', f'{program.id}:{task.key}'),
               type=kind, type_tab=0, name=task.name, description=task.description or task.name,
               tickets=task.points, mode_name=', '.join(task.modes), progress_current=progress,
               progress_max=task.target, is_complete=int(progress == task.target),
               repeatable=int(task.repeatable), stat=STAT_LABELS.get(task.stat, task.stat),
               difficulty=task.difficulty if kind == 1 else '',
               length=task.length, collection_id=task.link_id if task.stat == 'Collections' else 0,
               mission_criteria_id=0, preview_count=0, provenance=task.provenance)
    node(row, 'items')
    if task.link_id and task.stat in ('Conquest', 'Showdown'):
        field = 'challenge_id' if task.stat == 'Conquest' else 'raid_id'
        row.set(field, str(task.link_id))
        if task.progress_label:
            row.set('progress_label', task.progress_label)
        if task.action_label:
            row.set('action_label', task.action_label)
    if task.goals:
        goals = node(row, 'criteria')
        mode = goal_mode(task)
        for key, target in task.goals:
            node(goals, 'criterion', field=key, target=target, mode=mode)
        for key, target in task.limits:
            node(goals, 'criterion', field=key, target=target, mode=mode, negative=1)
    if moment:
        row.set('moment_id', str(moment.id))
        row.set('is_available', str(int(moment_available(dd, moment))))
    where = node(row, 'where_to_play')
    for mode in task.modes:
        node(where, 'mode', name=mode)


def emit_program(dd, node, parent, program, *, detail=False, background=''):
    saved = saved_program(dd.state or {}, program)
    value = saved.get('points', 0)
    maximum = program.levels[-1][0]
    visible = min(value, maximum)
    reached = sum(visible >= threshold for threshold, _ in program.levels)
    upcoming = min(reached, len(program.levels) - 1)
    final = next((reward for reward in program.levels[-1][1] if reward.kind in ('card', 'pack', 'item')), None)
    fields = economy.item_fields(dd, resolve(dd, final.value)) if final and final.kind == 'card' else {}
    color = TILE_BACKGROUNDS.get(program.id)
    tile = background or (f'ANN_WIDEHALF_{color}' if color else '')
    points_display = program.club is not None or program.group == MULTIPLAYER
    short_name = 'Captain Blizzard' if program.id == CAPTAINS else program.name
    row = node(parent, 'program', id=program.id, name=program.name if detail else short_name, name_short=short_name,
               program_group_id=program.group, subtitle=program.subtitle, description=program.subtitle,
               team_id=program.club if program.club is not None else -1,
               featured_label_rtay_8i_=program.subtitle, texture_name=tile,
               actionshot_id=fields.get('actionshot_id', 0), tickets_earned=visible, ticket_earned=visible,
               max_program_tickets=maximum, total_program_tickets=maximum, max_tickets=maximum,
               total_tickets=maximum, xp_earned=value, xp_earned_apao34n_=visible,
               reward_unlocks_aaaa0aaa_yvx=reached, current_level=max(reached, 1),
               next_level=upcoming + 1, xp_to_next_level=program.levels[upcoming][0] - visible,
               percent_complete=100 * visible // maximum, is_complete=int(visible == maximum), current_stage=0,
               has_unlimited_reward='False', max_bonus_tickets=30000 if program.bonus else 0,
               program_type='POINTS' if points_display else 'STARS', ui_type=2 if points_display else 1,
               provenance=program.provenance,
               **{TRACK_CURRENCY: CURRENCY_AFFINITY if program.club is not None else CURRENCY_STARS})
    featured = node(row, 'featured_items')
    if final:
        reward_face(dd, node, featured, final, tag='featured_item')
    if detail:
        stage = node(node(row, 'stages'), 'stage', stage=0, is_unlocked=1)
        groups = defaultdict(list)
        for task in program.tasks:
            groups[task.group].append(task)
        units = saved.get('units', {})
        descriptions = dict(program.group_descriptions)
        for group, tasks in groups.items():
            container = node(stage, 'goals', id=local_id('group', f'{program.id}:{group}'),
                             name=group, type=2, is_group=1, type_tab=0,
                             mode_name=', '.join(tasks[0].modes), is_complete=0)
            if group in descriptions:
                container.set('description', descriptions[group])
            for task in tasks:
                task_row(dd, node, container, program, task, units)
        rewards = node(row, 'rewards')
        for index, (threshold, entries) in enumerate(program.levels, 1):
            tier = tier_row(dd, node, rewards, index, threshold, entries, visible,
                            threshold in saved.get('tiers', ()))
            if 'provenance' not in tier.attrib:
                tier.set('provenance', 'local (unread in recording)' if index in program.local_levels
                         else program.provenance)
        if program.bonus:
            unlimited = node(row, 'unlimited_rewards')
            for reward in program.bonus:
                item = economy.PACKS[reward.value] if reward.kind == 'pack' else None
                node(unlimited, 'unlimited_reward', name=item.name if item else 'Stubs',
                     texture_name=item.texture if item else 'icon_stub_256x256',
                     amount=0 if item else reward.value, type_id=4 if item else -1)
            node(row, 'bonus_loop', interval=30000, start_xp=maximum,
                 progress_current=max(0, value - maximum) % 30000, claimed=saved.get('bonus', 0))
    return row


def grant(dd, state, reward, count=1, *, no_sell=None):
    if no_sell is None:
        no_sell = reward.no_sell
    if reward.kind == 'pack':
        identifier = economy.give_packs(state, reward.value, count, no_sell=no_sell)
        return int(identifier), count
    if reward.kind == 'stubs':
        state['program_stubs'] = state.get('program_stubs', 0) + reward.value
    elif reward.kind == 'xp':
        from dd_progression import advance
        advance(state, reward.value)
    else:
        identifier = resolve(dd, reward.value) if reward.kind == 'card' else reward.value
        if dd is not None and identifier in LOCAL_EDITION_ITEMS and identifier not in dd.cards:
            # Add only granted editions to this account. Previews must not expand pack pools.
            local = dd.make_local_edition(LOCAL_EDITION_ITEMS[identifier])
            if local is None:
                raise economy.DDRequestError('Missing roster identity for this local reward.')
            dd.cards = dd.cards | {identifier: local}
            dd.__dict__.pop('_dd_program_card_index', None)
        quantity = economy.give_item(state, identifier, no_sell=no_sell)
        return identifier, quantity + int(dd is not None and identifier in dd.base_owned(state))
    return 0, 0


def credit(dd, state, program, receipt, increments):
    """Apply trusted task deltas in the same save as the gameplay or collection receipt."""
    effective = {key: count for key, count in increments.items() if count > 0}
    saved = saved_program(state, program)
    if not effective or receipt in saved.get('receipts', ()):
        return False
    from dd_progression import mutable_inventory
    mutable_inventory(state)
    points = saved.get('points', 0)
    units = dict(saved.get('units', {}))
    claimed = set(saved.get('tiers', ()))
    for task in program.tasks:
        count = effective.get(task.key, 0)
        if not count:
            continue
        before = units.get(task.key, 0)
        target = task.target * task.scale
        after = before + count if task.repeatable else min(target, before + count)
        units[task.key] = after
        crossed = after // target - before // target
        points += crossed * task.points
        if task.reward:
            for _ in range(crossed):
                grant(dd, state, task.reward)
    for threshold, rewards in program.levels:
        if threshold <= points and threshold not in claimed:
            for reward in rewards:
                grant(dd, state, reward)
            claimed.add(threshold)
    cycles = saved.get('bonus', 0)
    if program.bonus:
        next_cycle = max(0, points - program.levels[-1][0]) // 30000
        for cycle in range(cycles, next_cycle):
            grant(dd, state, program.bonus[cycle % len(program.bonus)])
        cycles = max(cycles, next_cycle)
    state['dd_programs'] = {**state.get('dd_programs', {}), str(program.id): dict(
        points=points, tiers=sorted(claimed), units=units, bonus=cycles,
        receipts=[*saved.get('receipts', ()), receipt])}
    if program.club is not None:
        state['dd_programs'][str(program.id)]['affinity_v2'] = True
    return True


def matches(dd, card, selector):
    kind, criterion = selector
    source = card.imported or {}
    if kind == 'exact':
        return any(card.item == resolve(dd, spec) for spec in criterion)
    if kind == 'names':
        return normalized(source.get('name', f'{card.first} {card.last}')) in map(normalized, criterion)
    if kind == 'series':
        return source.get('series', 'Live') == criterion
    if kind == 'series_any':
        return source.get('series', 'Live') in criterion
    if kind == 'club':
        return source.get('team_short_name') == criterion or card.team == criterion
    if kind == 'editions':
        return (normalized(source.get('name', '')) == normalized(criterion[0])
                and source.get('series') == criterion[1] and card.rank in criterion[2])
    if kind == 'clubs':
        return card.team in criterion
    if kind == 'legend':
        name = normalized(source.get('name', f'{card.first} {card.last}'))
        is_legend = source.get('series', 'Live') != 'Live' and (
            name in criterion[1] or not any((entry.imported or {}).get('series') == 'Live'
                                            for entry in card_index(dd).get(name, ())))
        return is_legend == criterion[0]
    if kind == 'all_star':
        return (source.get('series') == '2026 All-Star'
                and source.get('name') not in ('Michael Wacha', 'Raisel Iglesias', 'Justin Wrobleski', 'Ceddanne Rafaela'))
    if kind == 'position':
        return card.fields()['display_position'] == criterion
    if kind == 'hand':
        return (source.get('bat_hand') or card.lineup_text(card.position)['bat_hand']) == criterion
    return False


def record_game(dd, state, report, side, mode, *, extra_programs=(), allowed_items=()):
    """Use validated aggregates and verified card-level lines where the decoder supplies them."""
    other = 'away' if side == 'home' else 'home'
    aggregate = dict(report.get('progress_stats', {}).get(side, {}))
    totals = report['totals']
    aggregate.update(hits=totals[side]['hits'], runs=totals[side]['runs'],
                     wins=int(totals[side]['runs'] > totals[other]['runs']),
                     strikeouts=report.get('progress_stats', {}).get(other, {}).get('batter_strikeouts', 0))
    appearances = {int(item): stats for item, stats in report.get('card_stats', {}).get(side, {}).items()}
    for program in (*PROGRAMS.values(), *extra_programs):
        saved = saved_program(state, program).get('units', {})
        increments = {}
        for task in program.tasks:
            if mode not in task.modes or not task.repeatable and saved.get(task.key, 0) >= task.target * task.scale:
                continue
            stat = 'pitching_outs' if task.stat == 'innings' else task.stat
            if task.selector:
                if dd is None or task.selector[0] == 'unread':
                    continue
                amount = sum(appearance_units(line, stat) for item_id, line in appearances.items()
                             if item_id in allowed_items and item_id in dd.cards
                             and matches(dd, dd.cards[item_id], task.selector))
            else:
                amount = (sum(parallel_units(line) for item, line in appearances.items() if item in allowed_items)
                          if stat == 'pxp' else aggregate.get(stat, 0))
            # Innings are accumulated as outs and shown as whole innings.
            increments[task.key] = amount
        credit(dd, state, program, report.get('game_uuid') or report['uuid'], increments)


HISTORICAL_AGGREGATE_PROGRAMS = (WBC99, PACK_PALOOZA, HOME_RUN_DERBY)


def backfill_program_aggregates(dd, state):
    from dd_progression import current

    totals = dict(current(state).get('stats', {}))
    if not totals:
        return False
    starter_moments = sum(receipt.get('won', False)
                          for receipt in state.get('moment', {}).get('receipts', {}).values())
    for stat in ('strikeouts', 'pitching_outs'):
        totals[stat] = max(0, totals.get(stat, 0) - starter_moments)
    changed = False
    for identifier in HISTORICAL_AGGREGATE_PROGRAMS:
        program = PROGRAMS[identifier]
        if saved_program(state, program):
            continue
        increments = {task.key: totals.get('pitching_outs' if task.stat == 'innings' else task.stat, 0)
                      for task in program.tasks if task.modes == ANY_MODE and not task.selector
                      and task.stat in ('hits', 'innings', 'strikeouts', 'wins', 'home_runs', 'total_bases')}
        changed |= credit(dd, state, program, '0.1.5-prior-game-aggregates', increments)
    return changed


def sync_prior_progress(dd):
    if dd.has_team:
        state = dict(dd.state)
        if backfill_program_aggregates(dd, state):
            dd.save(state)


def filter_reply(node, response):
    filters = node(response, 'filters')
    tabs = node(filters, 'program_groups')
    for category, name in ((THEMED, 'Themed'), (PLAYER, 'Player'), (SPOTLIGHT, 'Spotlight'), (LEGACY, 'My Legacy')):
        node(tabs, 'program_group', id=category, name=name, program_group_id=category)
    node(response, 'filter', id=THEMED, name='Themed')


def program_reply(dd, node, response, route, params, *, extra_programs=()):
    content = {**PROGRAMS, **{program.id: program for program in extra_programs}}
    if route == 'program.find_active' and str(params.get('program_group_name', '')).casefold() == 'multiplayer':
        emit_program(dd, node, response, PROGRAMS[FOREVER])
        return True
    if route == 'program.get_filter':
        filter_reply(node, response)
        return True
    requested = int(params.get('program_id', 0) or 0)
    if requested:
        program = content.get(requested)
        if program is None:
            return False
        if requested in HISTORICAL_AGGREGATE_PROGRAMS:
            sync_prior_progress(dd)
        if route in ('program.view', 'program.overview'):
            emit_program(dd, node, response, program, detail=True)
        elif route in ('program.mission_details', 'mission.view_client'):
            units = saved_program(dd.state or {}, program).get('units', {})
            parent = node(response, 'missions', id=program.id)
            for task in program.tasks:
                task_row(dd, node, parent, program, task, units, tag='mission')
        else:
            return False
        return True
    return False


def list_programs(dd, node, response, route, params, *, extra_programs=(), legacy):
    requested_group = params.get('program_group_id', params.get('filter_id', params.get('program_category', 0)))
    group = GROUP_ALIASES.get(str(requested_group).casefold())
    if group is None:
        group = int(requested_group) if str(requested_group).isdigit() else 0
    entries = [program for program in (*PROGRAMS.values(), *extra_programs)
               if (program.group == group if group else program.club is None)]
    if group in (0, THEMED):
        sync_prior_progress(dd)
    if route == 'program.all_progress':
        parent = response
    else:
        first = entries[0] if entries else None
        node(response, 'active_program', id=first.id if first else 0, name_short=first.name if first else '')
        parent = node(response, 'programs', display_mode=0, has_new_programs=int(bool(entries)))
    for program in entries:
        emit_program(dd, node, parent, program, detail=route == 'program.all_progress')
    if group in (0, 10000):
        legacy(parent, (26026, 26027))
    elif group == THEMED:
        legacy(parent, (26027,))
    return True


GROUP_ALIASES = {'themed': THEMED, 'player': PLAYER, 'spotlight': SPOTLIGHT, 'my legacy': LEGACY,
                 'multiplayer': MULTIPLAYER, 'assorted programs': THEMED}


def pack_card_fields(dd, node, parent, grant_data, *, previous=False):
    fields = dict(grant_data)
    reward_kind = fields.pop('kind')
    item_id = fields.pop('item')
    no_sell = fields.pop('no_sell')
    if reward_kind == 'pack':
        row = blank_pack(dd, node, parent, item_id, count=fields.pop('quantity'), no_sell=no_sell)
        if previous:
            row.set('granted_pack_id', str(fields.pop('granted_pack_id')))
    else:
        row = economy.profile_item(node, parent, economy.item_fields(dd, item_id), fields.pop('quantity'), no_sell)
    for key, value in fields.items():
        row.set(key, str(value))
    row.set('pick_index', str(int(previous)))
    return row


def option_data(dd, option, no_sell):
    return dict(item=resolve(dd, option.value) if option.kind == 'card' else option.value,
                kind=option.kind, no_sell=no_sell, quantity=1)


def drawn_options(dd, rule):
    if rule.contents:
        return rule.contents
    if rule.draws:
        return [choice(rule.draws)]
    low, high = rule.band
    cards = [card for card in dd.cards.values() if card.imported and low <= card.rank <= high
             and (not rule.series or card.imported['series'] == rule.series)
             and (rule.club is None or card.team == rule.club)]
    if not cards:
        cards = [card for card in dd.cards.values() if low <= card.rank <= high
                 and (rule.club is None or card.team == rule.club)
                 and (rule.series != 'Live' or not card.imported or card.imported['series'] == 'Live')]
    if not cards:
        raise economy.DDRequestError('No local cards are available for this pack.')
    return [Reward('catalogue', card.item) for card in SystemRandom().sample(cards, min(len(cards), rule.count))]


def pack_route(dd, node, response, route, params):
    if route not in PACK_ROUTES or dd.state is None:
        return False
    identifier = str(params.get('item_draft_pack_id', params.get('item_id', params.get('id', 0))))
    owned = dd.state.get('packs', {}).get(identifier)
    previous = dd.state.get('dd_program_packs', {}).get(identifier)
    product_id = owned['product'] if owned else previous['product'] if previous else 0
    rule = PACK_RULES.get(product_id)
    if rule is None:
        return False
    state = deepcopy(dd.state)
    receipts = state.setdefault('dd_program_packs', {})
    receipt = receipts.get(identifier)
    if route in economy.PACK_OPEN:
        if rule.rounds:
            if owned:
                node(response, 'items', item_draft_pack_id=identifier)
                return True
            raise economy.DDRequestError('This pack is unavailable.')
        if receipt is None:
            no_sell = owned['no_sell']
            output = []
            for option in drawn_options(dd, rule):
                data = option_data(dd, option, no_sell)
                output.append(save_pick(dd, state, data))
            receipt = receipts[identifier] = dict(product=product_id, revealed=output)
            del state['packs'][identifier]
            dd.save(state)
        parent = node(response, 'items')
        for output in receipt['revealed']:
            pack_card_fields(dd, node, parent, output, previous=True)
        return True
    if not rule.rounds:
        raise economy.DDRequestError('This reward opens as a standard pack.')
    if receipt is None:
        if route != 'inventory.draft_pack_open':
            raise economy.DDRequestError('Open the choice pack before selecting items.')
        rounds = rule.rounds
        if rule.rare_rounds:
            if randbelow(5) == 0:
                rounds = rule.rare_rounds
            else:
                limit = len(rule.rare_rounds[0][1])
                rounds = tuple((picks, choices[limit:]) for picks, choices in rounds)
        if rule.random_offer:
            rounds = tuple((picks, tuple(SystemRandom().sample(options, rule.random_offer))) for picks, options in rounds)
        receipt = receipts[identifier] = dict(product=product_id, selected=[],
                                             rounds=[dict(picks=picks, options=[option_data(dd, opt, owned['no_sell'])
                                                                             for opt in options])
                                                     for picks, options in rounds])
        dd.save(state)
    if route == 'inventory.draft_pack_submit_picks':
        submit_pick(dd, state, identifier, receipt, params)
    index = len(receipt['selected'])
    complete = index == len(receipt['rounds'])
    current = receipt['rounds'][index] if not complete else None
    section = node(response, 'draft', round_current=min(index + 1, len(receipt['rounds'])),
                   round_total=len(receipt['rounds']), picks_total=current['picks'] if current else 0)
    picks = node(section, 'picks_current')
    prec = node(section, 'picks_previous')
    if current:
        for option in current['options']:
            pack_card_fields(dd, node, picks, option)
    for selection in receipt['selected']:
        for option in selection['grants']:
            pack_card_fields(dd, node, prec, option, previous=True)
    return True


def save_pick(dd, state, data):
    if data['kind'] == 'pack':
        identifier, count = grant(dd, state, pack(data['item']), no_sell=data['no_sell'])
        return dict(data, granted_pack_id=identifier, quantity=count)
    quantity = economy.give_item(state, data['item'], no_sell=data['no_sell'])
    quantity += int(data['item'] in dd.base_owned(state))
    return dict(data, quantity=quantity, is_new=int(quantity == 1))


def submit_pick(dd, state, identifier, receipt, params):
    round_index = int(params.get('current_round', -1))
    rounds = receipt['rounds']
    selected = receipt['selected']
    picks = sorted(int(value) for value in str(params.get('item_pick_ids', '')).removesuffix(',').split(','))
    if 0 <= round_index < len(selected):
        if picks == selected[round_index]['items']:
            return
        raise economy.DDRequestError('This choice round was already submitted.')
    if round_index != len(selected) or round_index >= len(rounds):
        raise economy.DDRequestError('Select items for the current choice round.')
    current = rounds[round_index]
    options = {option['item']: option for option in current['options']}
    if len(picks) != current['picks'] or len(set(picks)) != len(picks) or any(pick not in options for pick in picks):
        raise economy.DDRequestError('Select the required number of offered items.')
    selected.append(dict(items=picks, grants=[save_pick(dd, state, options[pick]) for pick in picks]))
    if len(selected) == len(rounds):
        del state['packs'][identifier]
    dd.save(state)


def decorate_packs(response, route, state):
    if route not in economy.PACK_LIST or state is None:
        return
    for row in response.findall('items/item'):
        owned = state.get('packs', {}).get(row.get('id'))
        rule = PACK_RULES.get(owned['product']) if owned else None
        if rule:
            row.set('description', rule.description)


# Version 12 keeps the Show 23 display boxes and compact stats. Its game
# metadata adds 10 fixed bytes and two strings; its card header adds one byte.
BATTING_FIELDS = {'hits': 5, 'total_bases': 11, 'home_runs': 24, 'doubles': 22, 'triples': 23,
                  'rbi': 9, 'runs': 8, 'walks': 36, 'stolen_bases': 44, 'plate_appearances': 13}
BATTING_AGGREGATE = {'hits': 0, 'total_bases': 2, 'home_runs': 3, 'doubles': 4, 'triples': 5,
                     'rbi': 6, 'runs': 7, 'walks': 8, 'stolen_bases': 13}
PITCHING_FIELDS = {'pitching_outs': 19, 'strikeouts': 12, 'wins': 29, 'pitched': 22}


def box_count(reader, limit=64):
    size = reader.u32()
    if size > limit:
        raise ValueError('oversized game stat vector')
    return size


def discard_stat_array(reader, size):
    if reader.u8() != size:
        raise ValueError('unexpected count in game stat array')
    reader.take(4 * size)


def skip_stat_box(reader):
    reader.string(check_length=True)
    reader.take(12)
    for _ in range(3):
        discard_stat_array(reader, 9)
    for _ in range(box_count(reader)):
        reader.string(check_length=True)
        reader.take(25 * 4)
    reader.take(24)
    for _ in range(2):
        for _ in range(box_count(reader)):
            reader.string(check_length=True)
    for _ in range(box_count(reader)):
        reader.string(check_length=True)
        reader.string(check_length=True)
        reader.take(18 * 4)
    reader.string(check_length=True)
    reader.take(20)
    for _ in range(box_count(reader)):
        reader.string(check_length=True)
        reader.string(check_length=True)


def decode_game_card_stats(reader, teams, aggregates):
    """Read optional v12 player rows and reconcile supported lanes with the team report."""
    import struct

    if not 0 < reader.left() <= 1 << 20:
        return {}
    try:
        for _ in teams:
            reader.take(8)
            for size in (5, 7):
                discard_stat_array(reader, size)
            reader.take(4)
        for _ in range(3):
            reader.string(check_length=True)
            reader.take(12)
        for _ in teams:
            skip_stat_box(reader)
        reader.take(49)
        for _ in range(2):
            reader.string(check_length=True)
        result = {}
        for side, team_id in teams.items():
            cards = {}
            count = box_count(reader)
            for _ in range(count):
                item_id, _, declared, lookup = struct.unpack('<iiQi', reader.take(20))
                if item_id <= 0 or item_id != lookup or declared != team_id or item_id in cards:
                    raise ValueError('ambiguous game stat card or team')
                reader.take(36)
                reader.string(check_length=True)
                batting = struct.unpack('<17h29B', reader.take(63))
                pitching = struct.unpack('<22h22B', reader.take(66))
                reader.string(check_length=True)
                cards[item_id] = {key: batting[index] for key, index in BATTING_FIELDS.items()}
                cards[item_id].update({key: pitching[index] for key, index in PITCHING_FIELDS.items()})
            if not cards:
                raise ValueError('missing player stat vector')
            other = 'away' if side == 'home' else 'home'
            expected = {key: aggregates[side][index] for key, index in BATTING_AGGREGATE.items()}
            expected.update(pitching_outs=aggregates[side][15], strikeouts=aggregates[other][12])
            for key, target in expected.items():
                counts = [line[key] for line in cards.values()]
                if min(counts) < 0 or sum(counts) != target:
                    for line in cards.values():
                        line.pop(key)
            if (aggregates[side][7] <= aggregates[other][7]
                    or sum(line['wins'] for line in cards.values()) != 1
                    or any(line['wins'] not in (0, 1) or line['wins'] and line['pitched'] != 1
                           for line in cards.values())):
                for line in cards.values():
                    line.pop('wins')
            result[side] = cards
        return {} if reader.left() else result
    except (ValueError, struct.error):
        return {}


def parallel_units(line):
    """Use the local Show 23 base rates and carry fractional innings in thirds."""
    batting_rates = {'plate_appearances': 10, 'singles': 5, 'doubles': 10, 'triples': 20, 'home_runs': 20,
                     'runs': 5, 'rbi': 5, 'stolen_bases': 5, 'walks': 5}
    batting = 0
    if set(batting_rates) - {'singles'} <= line.keys() and 'hits' in line:
        singles = line['hits'] - sum(line[key] for key in ('doubles', 'triples', 'home_runs'))
        if singles >= 0 and line['hits'] + line['walks'] <= line['plate_appearances']:
            events = dict(line, singles=singles)
            batting = sum(events[key] * rate for key, rate in batting_rates.items())
    return 3 * batting + 40 * line.get('pitching_outs', 0) + 30 * line.get('strikeouts', 0) + 60 * line.get('wins', 0)


def appearance_units(line, stat):
    if stat == 'pxp':
        return parallel_units(line)
    if stat == 'extra_base_hits':
        lanes = ('doubles', 'triples', 'home_runs')
        return sum(line[key] for key in lanes) if all(key in line for key in lanes) else 0
    if stat == 'on_base':
        return line['hits'] + line['walks'] if 'hits' in line and 'walks' in line else 0
    return line.get(stat, 0)


@dataclass(frozen=True)
class Moment:
    program: Program
    task: Task
    id: int
    group_id: int
    team_id: int
    group_name: str
    actor: str
    club: int | None = None

    @property
    def set_id(self):
        return self.group_id + 200

    @property
    def situation_id(self):
        return self.id + 3000


MOMENT_ACTORS = {
    FINEST2: ('Jake McCarthy', 'Otto Lopez', 'Drake Baldwin', 'Rafael Devers', 'Yoshinobu Yamamoto'),
    RETRO: ('Freddie Freeman', 'George Springer', 'Corey Seager', 'Brooks Robinson', 'Yoshinobu Yamamoto',
            'Tom Glavine', 'Albert Pujols', 'Bob Gibson', 'David Ortiz', 'Bill Mazeroski'),
    SPOOKY: ('J.R. Richard', 'Mark McGwire', 'Sammy Sosa', 'Andrew Miller', ''),
    WBC: WBC_NAMES,
}
MOMENTS = tuple(
    Moment(PROGRAMS[identifier], task, 28000 + 32 * slot + index, 26700 + slot, 31000 + 32 * slot + index,
           PROGRAMS[identifier].name, actor)
    for slot, (identifier, actors) in enumerate(MOMENT_ACTORS.items())
    for index, (task, actor) in enumerate(zip((task for task in PROGRAMS[identifier].tasks if task.stat == 'moment'),
                                              actors, strict=True))
)


MOMENTS += tuple(
    Moment(program, task, 28900 + 64 * slot + index, 26710 + 10 * slot + group_index,
           31900 + 64 * slot + index, task.group, task.actor)
    for slot, identifier in enumerate((ALL_TIME, FIELD_DREAMS, PACK_PALOOZA, ALL_STAR_GAME))
    for program in (PROGRAMS[identifier],)
    for groups in (tuple(dict.fromkeys(task.group for task in program.tasks if task.stat == 'moment')),)
    for index, task in enumerate(task for task in program.tasks if task.stat == 'moment')
    for group_index in (groups.index(task.group),)
)


def moment_available(dd, moment):
    return bool(moment.task.goals and not moment.actor) or moment_actor(dd, moment) is not None


def goal_mode(task):
    if task.innings:
        return 'game'
    if task.goals[0][0] == 'IP' or task.actor == 'Bryan Baker':
        return 'pitching'
    return 'batting'


def moment_requirements(moment):
    import re

    if moment.task.goals:
        return goal_mode(moment.task), moment.task.goals, moment.task.limits
    text = moment.task.description
    pitcher = 'Pitch 1' in text
    wins = []
    if pitcher:
        wins.append(('IP', 1))
    for pattern, key in ((r'Strike Out (\d+)', 'K'), (r'Tally (\d+) Hit', 'H'),
                         (r'Tally (\d+) (?:Run Batted In|RBI)', 'RBI'),
                         (r'Tally (\d+) TB', 'TB'), (r'Tally (\d+) XBH', 'XBH'), (r'Hit (\d+) HR', 'HR')):
        if match := re.search(pattern, text):
            wins.append((key, int(match[1])))
    loss = re.search(r'Do Not Give Up (\d+) (Run|Hit)', text)
    limits = (({'Run': 'RUNS', 'Hit': 'H'}[loss[2]], int(loss[1])),) if loss else ()
    return ('pitching' if pitcher else 'batting', tuple(wins), limits)


def moment_actor(dd, moment):
    if not moment.actor:
        return None
    if not hasattr(dd, '_dd_moment_actors'):
        dd._dd_moment_actors = defaultdict(list)
        for card in dd.cards.values():
            name = card.imported['name'] if card.imported else f'{card.first} {card.last}'
            dd._dd_moment_actors[normalized(name)].append(card)
    mode, wins, _ = moment_requirements(moment)
    if not wins:
        return None
    pitchers = mode == 'pitching'
    options = [card for card in dd._dd_moment_actors.get(normalized(moment.actor), ())
               if bool(card.position == 0) == pitchers]
    return max(options, key=lambda card: (
        card.team == moment.club, (card.imported or {}).get('series') == 'Jolt' if moment.club is not None else False,
        card.rank, card.item), default=None)


def moment_status(dd, moment):
    if saved_program(dd.state, moment.program).get('units', {}).get(moment.task.key):
        return 4
    return 2 if moment_available(dd, moment) else 1


def situation_info(node, response, moment):
    """Inning, half, outs and score at the start. Who is on base stands in the options of the Moment (moment_info)."""
    import json
    import unicodedata

    # The game's reader stops at an escaped letter, and then the whole page stays empty. The name shown is the Moment's own.
    name = unicodedata.normalize('NFKD', moment.task.name.replace('–', '-')).encode('ascii', 'ignore').decode()
    mode, wins, _ = moment_requirements(moment)
    pitcher = mode == 'pitching'
    baker = moment.task.actor == 'Bryan Baker'
    loaded = ('RBI', 2) in wins or ('RBI', 4) in wins
    grand_slam = ('RBI', 4) in wins
    situation = dict(version=1, name=name, inning=9 if pitcher or grand_slam else 1,
                     inningIsTop=pitcher or mode == 'game', scoreCPU=3 if grand_slam else 0,
                     scoreUser=4 if baker else int(pitcher and not moment.task.goals),
                     userIsHome=True, balls=0, strikes=0, outs=2 if baker else 0,
                     runnerOnFirst=loaded, runnerOnSecond=loaded,
                     runnerOnThird=loaded or ('RBI', 1) in wins)
    node(response, 'Situation', id=moment.situation_id, data=json.dumps(situation))


def append_situations(dd, node, response):
    """For the game's own request, which names no Moment: those it was shown last. It keeps them by their number."""
    known = {row.get('id') for row in response.findall('Situation')}
    for moment in getattr(dd, '_program_moments_shown', ()):
        if str(moment.situation_id) not in known:
            situation_info(node, response, moment)


def moment_info(dd, node, parent, moment, actor):
    import json
    from dd_moments import options

    mode, wins, losses = moment_requirements(moment)
    pitcher = mode == 'pitching'
    task = moment.task
    opponent = task.opponent if task.opponent is not None else 1 if moment.club == 0 else 0
    criteria_actor = actor.item if actor else -1

    def criteria(requirements, actor_id):
        return json.dumps(dict(stat_binder=0, stat_conditions=[
            dict(mode='game' if field == 'WIN' else mode, field=field, condition='>=', value=target,
                 id=-1 if field == 'WIN' else actor_id,
                 pre='Reach ', post=f' {field}', post_singular=f' {field}')
            for field, target in requirements]))

    option = json.loads(options(moment.team_id, situation_id=moment.situation_id))
    game = option['OptionsList'][0]
    skill = '6' if task.difficulty == 'All-Star' else '5'     # the game's own row: 1 is Dynamic, 4 Rookie, 5 Veteran
    game['GameplaySetupData'].update(HittingDifficulty=skill, PitchingDifficulty=skill,
                                     Stadium=str(task.stadium if task.stadium is not None else opponent),
                                     NumInnings=task.innings or 9)
    game['OpponentTeamData']['TeamId'] = opponent
    game['DurationData'] = (dict(Type='innings', Value=task.innings) if task.innings else
                            dict(Type='outs', Value=1 if task.actor == 'Bryan Baker' or task.length == '1 PA'
                                 else 3 if pitcher or task.length == '3 OUTS' else 27))
    if ('RBI', 4) in wins:
        game['StartingSituationData'].update(firstBase=8, secondBase=7, thirdBase=6)    # who bats before the first man
    elif ('RBI', 2) in wins and task.length == '1 PA':
        game['StartingSituationData'].update(firstBase=8, secondBase=7, thirdBase=6)    # who bats before the first man
    elif ('RBI', 1) in wins and moment.task.length == '1 PA':
        game['StartingSituationData']['thirdBase'] = 6
    node(parent, 'SinglesMission', Id=moment.id, GroupId=moment.group_id, SetsId=moment.set_id,
         Name=moment.task.name, Description=moment.task.description, Large_Texture='MOM_PLAYER_MENU_BKG',
         Order=0, StartDate=0, EndDate=0, Timed='false', TimeText='', Repeatable='true',
         NumGames=1, RewardsXp=0, RewardsStubs=0, RewardsItem=0, UnlockCriteriaInitialState=moment_status(dd, moment),
         UnlockCriteriaType=0, UnlockCriteriaDesc='', UnlockCriteriaDetail='{}', WinningCriteriaType=0,
         WinningCriteriaDetail=criteria(wins, criteria_actor), LosingCriteriaType=0,
         LosingCriteriaDetail=criteria(losses, -1), PerGameOptions=json.dumps(option),
         UserJerseyTeamId=moment.club if moment.club is not None else actor.team if actor else 0,
         OppJerseyTeamId=opponent, UserAbbreviation='LOC', OppAbbreviation='CPU',
         provenance=f'{moment.task.provenance}; local scenario')


def launch_moment(dd, node, response, moment):
    actor = moment_actor(dd, moment)
    if not moment_available(dd, moment):
        raise economy.DDRequestError('The Moment scenario or its featured player is unavailable locally.')
    state = dd.state.get('dd_program_moments', {})
    if state.get('pending') != moment.id:
        dd.save(dict(dd.state, dd_program_moments={**state, 'pending': moment.id}))
    if actor is None:
        dd.view_team(response, team_overrides={'id': moment.team_id, 'use_dh': 'true'})
        return
    squad = deepcopy(dd.state['squad'])
    if actor.position:
        first = next(i for i, (_, position) in enumerate(squad['lineup']) if position == actor.position)
        active = 'lineup'
    else:
        first, active = 0, 'starters'
    # Exclude any other edition of the featured player from the one-game loan squad.
    used = {actor.player_id}
    for role in ('lineup', 'bench', 'starters', 'relief'):
        for index, entry in enumerate(squad[role]):
            item_id, position = entry if role == 'lineup' else (entry, None)
            original = dd.cards[item_id]
            if (role, index) == (active, first):
                replacement = actor
            elif original.player_id not in used:
                replacement = original
            else:
                existing = {dd.cards[item].player_id for item in (
                    *(item for item, _ in squad['lineup']), *squad['bench'], *squad['starters'], *squad['relief'])}
                replacement = next((card for card in dd.local_cards.values() if card.player_id not in used | existing
                                    and card.position == original.position and card.starter == original.starter), None)
                if replacement is None:
                    raise economy.DDRequestError('A complete local Moment roster is unavailable.')
            squad[role][index] = (replacement.item, position) if role == 'lineup' else replacement.item
            used.add(replacement.player_id)
    if active == 'lineup':
        squad['lineup'].insert(0, squad['lineup'].pop(first))
    dd.view_team(response, squad_override=squad, team_overrides={'id': moment.team_id})
    jersey = moment.club if moment.club is not None else actor.team
    response.find('arena_team').attrib.update(use_dh='true', jersey_team_id=str(jersey))


def all_time_opponent(dd, response, club):
    pending = dd.state.get('dd_program_moments', {}).get('pending')
    moment = next((entry for entry in MOMENTS if entry.id == pending), None)
    if moment is None or moment.task.opponent != club or not moment.task.opponent_clubs:
        return False
    _, stock, squad = dd.clubs[club]
    squad = deepcopy(squad)
    cards = dict(stock)
    available = sorted((entry for entry in dd.cards.values() if entry.team in moment.task.opponent_clubs),
                       key=lambda entry: (-entry.rank, entry.item))
    occupied = {stock[item].player_id for item in (
        *(item for item, _ in squad['lineup']), *squad['bench'], *squad['starters'], *squad['relief'])}
    for role in ('lineup', 'starters', 'relief', 'bench'):
        for index, entry in enumerate(squad[role]):
            identifier, slot = entry if role == 'lineup' else (entry, None)
            original = stock[identifier]
            occupied.remove(original.player_id)
            replacement = next((candidate for candidate in available
                                if candidate.player_id not in occupied and candidate.rank >= original.rank
                                and (slot == 9 and candidate.position or candidate.position == original.position)
                                and candidate.starter == original.starter), original)
            cards[replacement.item] = replacement
            occupied.add(replacement.player_id)
            squad[role][index] = (replacement.item, slot) if slot is not None else replacement.item
    dd.view_team(response, club, squad_override=squad, cards_override=cards)
    return True


def moment_result_won(data, requirements, limits, actor):
    winning = data['winning_totals']
    losing = data['losing_totals']
    return (len(winning) == len(requirements)
            and all((row['id'] == (actor.item if actor and field != 'WIN' else -1))
                    and row['success'] and row['value'] >= goal
                    for row, (field, goal) in zip(winning, requirements))
            and len(losing) == len(limits)
            and all(row['id'] == -1 and not row['success'] and row['value'] < goal
                    for row, (_, goal) in zip(losing, limits)))


def moment_submit(dd, moment, params):
    import hashlib
    import json
    import uuid
    from dd_moments import totals

    game_uuid = str(params.get('game_uuid', ''))
    if (str(uuid.UUID(game_uuid)) != game_uuid or int(params.get('game_id', -2)) not in (-1, 0)
            or params.get('game_state') not in ('FINISHED', 'QUIT', 'QUIT_ON')):
        raise economy.DDRequestError('Invalid Moment result.')
    data = totals(params)
    outcome = params['game_state']
    digest = hashlib.sha256(json.dumps([moment.id, outcome, data], sort_keys=True).encode()).hexdigest()
    ledger = dd.state.get('dd_program_moments', {})
    receipt = ledger.get('receipts', {}).get(game_uuid)
    if receipt is not None:
        if receipt['digest'] != digest:
            raise economy.DDRequestError('Conflicting Moment result.')
        return receipt
    if ledger.get('pending') != moment.id:
        raise economy.DDRequestError('Launch this Moment before submitting a result.')
    actor = moment_actor(dd, moment)
    _, requirements, limits = moment_requirements(moment)
    won = (outcome == 'FINISHED' and moment_available(dd, moment)
           and moment_result_won(data, requirements, limits, actor))
    receipt = dict(digest=digest, won=won, data=data)
    state = dict(dd.state, dd_program_moments={'pending': None, 'receipts': {
        **ledger.get('receipts', {}), game_uuid: receipt}})
    if won:
        if moment.program.id in HISTORICAL_AGGREGATE_PROGRAMS:
            backfill_program_aggregates(dd, state)
        credit(dd, state, moment.program, game_uuid, {moment.task.key: 1})
    dd.save(state)
    return receipt


def ids_param(params, *names):
    raw = next((params[name] for name in names if name in params), '')
    if not raw:
        return set()
    return {int(value) for value in str(raw).removesuffix(',').split(',') if value}


def moment_reply(dd, node, response, route, params, team_id, *, affinity_moments=()):
    import hashlib
    import json
    import dd_moments as starter

    # The existing local Moment keeps its existing IDs and save format.
    moments = (*MOMENTS, *affinity_moments)
    method = route.rsplit('.', 1)[-1]
    by_id = {moment.id: moment for moment in moments}
    all_groups = {moment.group_id: moment for moment in moments}
    if method in ('get_checksum', 'get_groups_list', 'view_groups', 'view_group_progress',
                  'view_set_progress', 'view_sets'):
        starter.reply(dd, response, route, params, node, team_id)
        requested = ids_param(params, 'group_ids')
        selected = [moment for key, moment in all_groups.items() if not requested or key in requested]
        if method == 'get_checksum':
            checksum = response.find('Checksum')
            if checksum is not None:
                details = repr(tuple((moment.id, moment.task) for moment in moments))
                checksum.set('value', hashlib.sha256((checksum.get('value') + details).encode()).hexdigest())
        elif method == 'get_groups_list':
            groups = response.find('SinglesMissionGroups')
            groups.set('ids', ','.join((groups.get('ids'), *map(str, all_groups))))
        elif method == 'view_groups':
            groups = response.find('SinglesMissionGroups')
            for moment in selected:
                node(groups, 'Group', id=moment.group_id, name=moment.group_name,
                     Description=f'Play Moments to earn progress in {moment.group_name}.',
                     textureLarge='MOM_PLAYER_MENU_BKG', textureSmall='MOM_PLAYER_MENU_BKG', order=1,
                     unlockCriteriaInitialState=2, unlockCriteriaType=0, unlockCriteriaDesc='',
                     unlockCriteriaDetail='{}', TimeText='', EndDate=0)
        elif method in ('view_group_progress', 'view_set_progress'):
            group = method == 'view_group_progress'
            progress = response.find('SinglesGroupProgress' if group else 'SinglesSetProgress')
            for moment in selected:
                if group:
                    node(progress, 'Group', group_id=moment.group_id, state=2)
                else:
                    node(progress, 'Set', set_id=moment.set_id, state=2)
        elif method == 'view_sets':
            sets = response.find('SinglesMissionGroup')
            if sets is None:
                sets = node(response, 'SinglesMissionGroup')
            for moment in selected:
                node(sets, 'Set', Id=moment.set_id, GroupId=moment.group_id, Name=moment.group_name,
                     Description=moment.group_name, TextureLarge='MOM_PLAYER_MENU_BKG',
                     TextureSmall='MOM_PLAYER_MENU_BKG', Order=0,
                     NumGames=sum(other.group_id == moment.group_id for other in moments),
                     UnlockCriteriaInitialState=2, UnlockCriteriaType=0, UnlockCriteriaDesc='',
                     UnlockCriteriaDetail='{}', TimeText='', EndDate=0)
        return True
    if method in ('view_missions', 'view_missions_by_ids'):
        selectors = ids_param(params, 'set_ids') if method == 'view_missions' else ids_param(params, 'moment_ids', 'mission_ids')
        selected = [moment for moment in moments if (moment.set_id if method == 'view_missions' else moment.id) in selectors]
        if not selected:
            return False
        starter.reply(dd, response, route, params, node, team_id)
        dd._program_moments_shown = tuple(selected)
        parent = node(response, 'SinglesMissionSet', set_id=selected[0].set_id)
        for moment in selected:
            moment_info(dd, node, parent, moment, moment_actor(dd, moment))
        return True
    if method == 'view_progress':
        requested = ids_param(params, 'mission_ids')
        if not requested & by_id.keys():
            return False
        starter.reply(dd, response, route, params, node, team_id)
        parent = response.find('SinglesMissionProgress')
        for number in sorted(requested & by_id.keys()):
            moment = by_id[number]
            status = moment_status(dd, moment)
            node(parent, 'Mission', mission_id=number, state=status, games_completed=int(status == 4),
                 data=json.dumps(starter.EMPTY_RESULT))
        return True
    if method == 'view_situations':
        selected = [moment for moment in moments if moment.situation_id in ids_param(params, 'situation_ids')]
        if not selected:
            return False
        starter.reply(dd, response, route, params, node, team_id)
        for moment in selected:
            situation_info(node, response, moment)
        return True
    if method == 'view_teams' and 'raid_team_id' not in params:
        requested = ids_param(params, 'team_ids')
        for moment in moments:
            if moment.team_id in requested:
                launch_moment(dd, node, response, moment)
                return True
    if route == 'raids.start_node' and not params and dd.state.get('dd_program_moments', {}).get('pending'):
        node(response, 'raid', started=1)
        return True
    if method in ('score_post', 'reset_mission'):
        moment = by_id.get(int(params.get('mission_id', 0)))
        if moment is None:
            return False
        if method == 'reset_mission':
            saved = dd.state.get('dd_program_moments', {})
            if saved.get('pending') == moment.id:
                dd.save(dict(dd.state, dd_program_moments={**saved, 'pending': None}))
        else:
            receipt = moment_submit(dd, moment, params)
            node(response, 'SinglesMissionProgress', state=4 if receipt['won'] else 0,
                 games_completed=int(receipt['won']), data=json.dumps(receipt['data']), result_bzyyv77=0)
        return True
    return False
