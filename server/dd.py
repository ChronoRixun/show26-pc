"""Small dump-backed roster and transactional local Diamond Dynasty profile."""

import json
import os
import re
import struct
import tempfile
import unicodedata
import uuid
import xml.etree.ElementTree as ET
from collections import defaultdict
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from card_import26 import CARD_ROOT, ITEMS_FILE, RARITIES
import dd_affinity
import dd_conquest
import dd_economy
import dd_equipment
import dd_exchanges
import dd_mini
import dd_moments_catalog
import dd_programs
import dd_progression
import dd_quest
import dd_showdown
from dd_economy import DDRequestError, GURRIEL, rarity
from dd_moments import OPPONENT as MOMENT_OPPONENT, reply as moment_reply
from dd_shop_local import LOCAL_EDITION_ITEMS, WBC_REWARDS

TEAM_ID = 10001
LOCAL_ACCOUNT_ID = 0x0123456789abcdef
CPU_PROGRAM_ID = 26001
CPU_GAME_XP = 50
CPU_MISSION_XP = 50
CPU_TIER_XP = CPU_GAME_XP + CPU_MISSION_XP
CPU_TIER_STUBS = 100
STARTER_GROUP_ID = 26010
STARTER_COLLECTION_ID = 26101
STARTER_COLLECTION_STUBS = 100
POSITIONS = ('P', 'C', '1B', '2B', '3B', 'SS', 'LF', 'CF', 'RF', 'DH')
GROUPS = ('lineup', 'bench', 'starters', 'relief')
RATINGS = {
    'contact_left': 4, 'contact_right': 5, 'power_left': 6, 'power_right': 7,
    'batting_clutch': 8, 'bunting_ability': 9, 'drag_bunting_ability': 10,
    'plate_vision': 11, 'plate_discipline': 12, 'potential': 13,
    'hitting_durability': 14, 'fielding_durability': 14, 'speed': 15,
    'baserunning_ability': 16, 'baserunning_aggression': 17, 'arm_strength': 18,
    'arm_accuracy': 19, 'fielding_ability': 20, 'reaction_time': 21, 'blocking': 25,
    'stamina': 40, 'pitching_clutch': 41, 'hits_per_bf': 42, 'hr_per_bf': 44,
    'k_per_bf': 46, 'bb_per_bf': 47, 'pitch_control': 48, 'pitch_velocity': 54,
    'pitch_movement': 60,
}
APPEARANCE_NAMES = (
    'PACKED_U32', 'FACE_HAIR_STYLE', 'SKIN_U', 'SKIN_V', 'WEIGHT_ADJUST',
    'HEAD_SCALE', 'NECK_SCALE', 'SHOULDERS_SCALE', 'SLEEVES_SCALE', 'SPINE_SCALE',
    'COLLARBONE_SCALE', 'HIPS_SCALE', 'THIGHS_SCALE', 'GLUTES_SCALE', 'ARMS_SCALE',
    'BROW_COLOR_U', 'BROW_COLOR_V', 'FACIAL_H_COLOR_U', 'FACIAL_H_COLOR_V', 'HAIR_COLOR_U',
    'HAIR_COLOR_V', 'COLOR_CONTRAST', 'HAIR_ROUGHNESS', 'HEAD_SHAPE', 'HAIR_STYLE',
    'PIMPLES', 'MOLES', 'HC_STRAND_U', 'HC_STRAND_V', 'HC_STRAND_TYPE', 'HC_STRAND_SLIDER',
    'HC_STRAND_ALPHA', 'APPEAR_VALUES', 'CURR_SKIN_EFF',
)
DIVISIONS = ('AL East', 'AL Central', 'AL West', 'NL East', 'NL Central', 'NL West')
NATIVE_ATTRIBUTES = (
    'BAT_PRC_FLY_GB', 'BAT_PRC_L_FIELD', 'BAT_PRC_R_FIELD', 'RANK', 'CONTACT_LEFT',
    'CONTACT_RIGHT', 'POWER_LEFT', 'POWER_RIGHT', 'BATTING_CLUTCH', 'BUNTING_ABILITY',
    'DRG_BUNTING_ABLT', 'PLATE_VISION', 'PLATE_DISCIPLINE', 'POTENTIAL', 'DURABILITY',
    'SPEED', 'BASE_STEALING', 'BASERUNNING_AGG', 'ARM_STRENGTH', 'ARM_ACCURACY',
    'FIELDING_ABILITY', 'REACTION_TIME', 'REACTION_RIGHT', 'REACTION_FORWARD',
    'REACTION_BACK', 'BLOCKING', 'POP_TIME', 'WAR_MOD_RANK', 'hit_zones', 'STAMINA',
    'PITCHING_CLUTCH', 'HITS_PER_BF', 'HITS_PER_BF_RGHT', 'HR_PER_BF',
    'K_PER_BF_LEFT', 'K_PER_BF_RIGHT', 'BB_PER_BF',
    *(f'{name}_{i}' for name in ('CCONTROL', 'VELOCITY', 'PITCH_MOVEMENT',
                                 'PITCH_USAGE', 'PITCH_TYPE') for i in range(6)),
)
PITCH_TYPES = {
    name: index for index, name in enumerate((
        '4-Seam Fastball', 'Sinker', 'Curveball', 'Slider', 'Slurve', 'Splitter',
        'Changeup', 'Knuckle', '2-Seam Fastball', 'Cutter', 'Circle Change',
        None, 'Forkball', 'Knuckle-curve', 'Screwball', '12-6 Curve',
        'Sweeping Curve', 'Sweeper', 'Vulcan Change',
    )) if name is not None
}
TEAM_ALIASES = {'ARI': 'AZ', 'OAK': 'ATH', 'WAS': 'WSH'}
PITCH_POSITIONS = ('SP', 'RP', 'CP')


@dataclass(frozen=True)
class Card:
    player_id: int
    team: int
    first: str
    last: str
    position: int
    attributes: bytes
    looks: bytes
    profile: bytes
    imported: dict | None = None
    art: tuple[str, int, int] | None = None

    @property
    def item(self):
        if self.imported is not None:
            return 0x40000000 | (int(self.imported['uuid'][:8], 16) & 0x3fffffff)
        return self.player_id + 100000

    @property
    def rank(self):
        return self.attributes[3]

    @property
    def starter(self):
        if self.imported is not None:
            return self.imported['display_position'] == 'SP'
        return self.position == 0 and self.attributes[40] >= 60

    def fields(self):
        ratings = {name: self.attributes[index] for name, index in RATINGS.items()}
        fields = dict(ratings, id=self.item, item_id=self.item, item_mlb_player_id=self.item,
                    uuid=str(uuid.uuid5(uuid.NAMESPACE_URL, f'PPSA30630/LE90/{self.player_id}')),
                    team_id=self.team, roster_player_id=self.player_id, rarity_id=rarity(self.rank),
                    rank=self.rank, original_rank=self.rank, new_rank=self.rank,
                    first_name=self.first, last_name=self.last, name=f'{self.first} {self.last}',
                    display_position=POSITIONS[self.position] if self.position else 'SP' if self.starter else 'RP',
                    position=self.position, role=7 if self.position else int(not self.starter),
                    series='Live', series_name='Live Series', series_year=2026, type_id=0,
                    quantity=1, actionshot_handle='ACTIONGENERIC', actionshot_id=self.item,
                    is_live_set=1, seq_level=0, quick_sell_value=5 if self.rank < 65 else 0)
        if self.imported is not None:
            source = self.imported
            fields.update({name: source[name] for name in RATINGS if name in source})
            fields.update(uuid=source['uuid'], name=source['name'], rarity_id=RARITIES.index(source['rarity']),
                          display_position=source['display_position'], series=source['series'],
                          series_name=source['series'], series_id=source['series_id'],
                          series_year=source.get('series_year') or 2026,
                          series_texture_name=source.get('series_texture_name') or '',
                          set_name=source.get('set_name') or '', is_live_set=int(source['series'] == 'Live'),
                          team=source['team'], team_short_name=source['team_short_name'],
                          display_secondary_positions=', '.join(source.get('secondary_positions', ())),
                          ui_anim_index=source.get('ui_anim_index') or 0)
        if self.art is not None:
            handle, identifier, border = self.art
            fields.update(actionshot_handle=handle, actionshot_id=identifier, border_style=border)
        return fields

    def lineup_text(self, slot):
        body, = struct.unpack_from('<I', self.profile)
        team, = struct.unpack_from('<I', self.profile, 28)
        label = POSITIONS[slot] if slot else ('SP' if self.starter else 'RP')
        if not slot and self.imported is not None:
            label = self.imported['display_position']
        return dict(display_new_position=label, bat_hand=('R', 'L', 'S', 'R')[(body >> 23) & 3],
                    throw_hand=('R', 'L', 'R', 'R')[(team >> 30) & 3])

    def game_fields(self):
        ratings = attribute_text(self.attributes)
        looks = (struct.unpack_from('<3I', self.looks), self.looks[12:16],
                 *((value,) for value in self.looks[16:46]), self.looks[46:240], self.looks[240:])
        join = lambda groups: '|'.join(','.join(map(str, group)) for group in groups)
        return dict(self.fields(), ovr=self.rank, is_active='true', player_attributes=ratings,
                    player_appearances=join(looks), player_stats='255', **self.biography())

    def biography(self):
        body, tenure, uniform, origin, team = struct.unpack_from('<QQQII', self.profile)
        first_id, last_id = struct.unpack_from('<HH', self.profile, 34)
        batting_style, home_run_celeb, pitching_style, home_run_left, home_run_right = (
            struct.unpack_from('<HHHBB', self.profile, 140))
        # The in-game reader requires the full field set before it writes the primary position.
        fields = dict(first_name_id=first_id, last_name_id=last_id, age=(body >> 16) & 127,
                      height=(body >> 9) & 127, weight=body & 511, bat_hand=(body >> 23) & 3,
                      throw_hand=team >> 30, ethnicity=(body >> 25) & 7,
                      jersey_number=uniform & 127, original_jersey_number=(uniform >> 7) & 127,
                      player_icon=(tenure >> 37) & 31, has_actionshot='false',
                      birthplace=(origin >> 14) & 127, anim_follow_through=(tenure >> 13) & 15,
                      anim_batting_style=batting_style, anim_home_run_celeb=home_run_celeb,
                      anim_pitching_style=pitching_style, anim_homerun_left=home_run_left,
                      anim_homerun_right=home_run_right, years_pro=(tenure >> 26) & 63,
                      mlb_service_years=(body >> 42) & 63, mlb_service_days=self.profile[77],
                      i_am_legend='false')
        for index, name in enumerate(('walkup', 'take_pitch_strike', 'practice_swing',
                                      'stride', 'take_pitch', 'miss')):
            fields[f'anim_{name}'] = (uniform >> (32 + 4 * index)) & 15
        for first_bit, names in ((21, POSITIONS[1:9]), (56, PITCH_POSITIONS)):
            for index, name in enumerate(names):
                enabled = (name in self.imported.get('secondary_positions', ()) if self.imported is not None
                           else uniform & (1 << (first_bit + index)))
                fields[f'secondary_pos_{name.lower()}'] = 'true' if enabled else 'false'
        return fields


def table(data, offset, name, width, expected=None):
    actual, count = struct.unpack_from('<16sI', data, offset)
    if actual.rstrip(b'\0') != name or (expected is not None and count != expected):
        raise ValueError(f'unexpected LE90 table {name!r}')
    start = offset + 20
    end = start + count * width
    if end > len(data):
        raise ValueError(f'truncated LE90 table {name!r}')
    return start, end, count


def load_players(source, *, include_non_mlb=False):
    data = (source / 'PLAYERS_LIVE.BIN').read_bytes()
    marker = 8 + struct.unpack_from('<I', data, 4)[0]
    if data[:4] != b'LE90' or data[8:14] != b'[DESC]' or data[marker:marker + 6] != b'[DATA]':
        raise ValueError('expected LE90 player data')
    profile, tail, count = table(data, marker + 6, b'PLR_PROFS', 261)
    _, tail, _ = table(data, tail, b'D_PLAYER_ACC', 86, count)
    looks, tail, _ = table(data, tail, b'D_PLAYER_APP', 241, count)
    attrs, tail, _ = table(data, tail, b'PLR_ATT', 78, count)
    table(data, tail, b'D_COACH_PROF', 0)
    players = {}
    for index in range(count):
        raw = data[profile + index * 261:profile + (index + 1) * 261]
        player_id = struct.unpack_from('<H', raw, 32)[0]
        team = struct.unpack_from('<I', raw, 28)[0] & 511
        position = raw[88]
        first, last = (raw[offset:offset + 16].split(b'\0', 1)[0].decode('latin-1').strip()
                       for offset in (38, 54))
        if (0 < player_id < 65535 and (include_non_mlb or team < 30 or player_id + 100000 == GURRIEL)
                and position < 10 and first and last):
            card = Card(player_id, team, first, last, position,
                        data[attrs + index * 78:attrs + (index + 1) * 78],
                        data[looks + index * 241:looks + (index + 1) * 241], raw)
            players.setdefault(card.item, card)
    return players


def name_key(name):
    return ''.join(char for char in unicodedata.normalize('NFKD', name.casefold()) if char.isalnum())


def name_without_initials_or_suffix(name):
    return name_key(' '.join(part for index, part in enumerate(name.split())
                             if index == 0 or (len(name_key(part)) > 1
                                               and name_key(part) not in ('jr', 'sr', 'ii', 'iii', 'iv'))))


def choose_roster_card(source, candidates, team):
    if not candidates:
        return None, 'no LE90 name match'
    position = source['display_position']
    height = re.fullmatch(r"(\d+)'(\d+)\"", str(source.get('height')))
    inches = 12 * int(height[1]) + int(height[2]) if height else None
    plausible = [(card, card.biography()) for card in candidates]
    plausible = [(card, bio) for card, bio in plausible
                 if inches is None or abs(inches - bio['height']) <= 3]
    if not plausible:
        return None, 'conflicting LE90 height'
    if len(candidates) == 1:
        return plausible[0][0], None

    weight = str(source.get('weight') or '').partition(' ')[0]
    weight = int(weight) if weight.isdecimal() else None
    age = source.get('age')
    scored = []
    for card, bio in plausible:
        native = card.lineup_text(card.position)
        if any(source.get(hand) in ('R', 'L', 'S') and source[hand] != native[hand]
               for hand in ('bat_hand', 'throw_hand')):
            continue
        score = (4 if card.team == team and team != 511 else 0)
        score += 3 if native['display_new_position'] == position else 0
        score += 3 if inches == bio['height'] else 0
        score += 2 if weight is not None and abs(weight - bio['weight']) <= 5 else 0
        score += 1 if str(source.get('jersey_number')) == str(bio['jersey_number']) else 0
        age_distance = abs(age - bio['age']) if type(age) is int else 0
        scored.append(((score, -age_distance), card))
    if not scored:
        return None, 'conflicting LE90 handedness'
    best = max(score for score, _ in scored)
    winners = [card for score, card in scored if score == best]
    return (winners[0], None) if len(winners) == 1 else (None, 'ambiguous LE90 name')


def attribute_text(a):
    zones = ','.join(map(str, struct.unpack_from('<3I', a, 28)))
    return '|'.join(map(str, (a[3], *a[:28], zones, *a[40:], max(0, 100 - a[1] - a[2]))))


def imported_attributes(card, source):
    attributes = bytearray(card.attributes if card is not None else bytes(78))
    attributes[3] = source['ovr']
    ratings = RATINGS | {
        'base_stealing': 16, 'reaction_left': 21, 'reaction_right': 22,
        'reaction_forward': 23, 'reaction_back': 24, 'pop_time': 26,
        'hits_per_bf_left': 42, 'hits_per_bf_right': 43, 'k_per_bf_left': 45, 'k_per_bf_right': 46,
    }
    for field, index in ratings.items():
        if field in source:
            attributes[index] = source[field]
    if 'hitting_durability' in source:
        attributes[14] = source['hitting_durability']
    pitches = source.get('pitches')
    if isinstance(pitches, dict) and isinstance(pitches.get('pitches'), list):
        repertoire = pitches['pitches']
        if (0 < len(repertoire) <= 6 and all(isinstance(pitch, dict) and pitch.get('name') in PITCH_TYPES and
                all(type(pitch.get(key)) is int and 0 <= pitch[key] <= 255
                    for key in ('control', 'velocity', 'movement', 'usage')) for pitch in repertoire)):
            for offset, key in ((48, 'control'), (54, 'velocity'), (60, 'movement'), (66, 'usage')):
                attributes[offset:offset + 6] = bytes([pitch[key] for pitch in repertoire] + [0] * (6 - len(repertoire)))
            attributes[72:78] = bytes([PITCH_TYPES[pitch['name']] for pitch in repertoire] + [255] * (6 - len(repertoire)))
    return bytes(attributes)


def map_imported_cards(source, records):
    by_name, by_alias = defaultdict(list), defaultdict(list)
    players = load_players(source, include_non_mlb=True)
    for card in players.values():
        name = f'{card.first} {card.last}'
        by_name[name_key(name)].append(card)
        by_alias[name_without_initials_or_suffix(name)].append(card)
    clubs = {club['abbreviation']: team for team, club in load_club_metadata(source).items()}
    imported, missed = {}, {}
    for record in records:
        name = record['name']
        candidates = by_name.get(name_key(name)) or by_alias.get(name_without_initials_or_suffix(name), [])
        abbreviation = record['team_short_name']
        team = clubs.get(TEAM_ALIASES.get(abbreviation, abbreviation), 511)
        native, reason = choose_roster_card(record, candidates, team)
        if native is None:
            missed[record['uuid']] = reason
            continue
        position = record['display_position']
        card = replace(native, team=team, position=0 if position in PITCH_POSITIONS else POSITIONS.index(position),
                       attributes=imported_attributes(native, record), imported=record)
        if card.item in imported:
            raise ValueError(f'local card ID collision for {name}: {record["uuid"]}')
        imported[card.item] = card
    return imported, missed


def load_card_records(path=CARD_ROOT / ITEMS_FILE):
    try:
        return json.loads(Path(path).read_bytes())
    except FileNotFoundError:
        return []


def load_catalogue(source, *, players=None, imported_path=CARD_ROOT / ITEMS_FILE, records=None):
    cards, squad, reward = starter_catalogue((load_players(source) if players is None else players).values())
    records = load_card_records(imported_path) if records is None else records
    if not records:
        return cards, squad, reward
    imported, _ = map_imported_cards(source, records)
    return cards | imported, squad, reward


def starter_catalogue(players, club=None):
    players = tuple(players)
    if club is not None:
        return club_catalogue((card for card in players if card.team < 30), club)
    cards = {card.item: card for card in players}
    gurriel = cards[GURRIEL]
    cards[GURRIEL] = replace(gurriel, attributes=gurriel.attributes[:3] + bytes((75,)) + gurriel.attributes[4:])
    selected = {GURRIEL}
    candidates = [card for card in cards.values() if card.item != GURRIEL and 59 <= card.rank < 75]

    def take(target, predicate):
        card = min((card for card in candidates if card.item not in selected and predicate(card)),
                   key=lambda card: (abs(card.rank - target), card.rank, card.player_id))
        selected.add(card.item)
        return card.item

    lineup = [[GURRIEL if position == 6 else take(68, lambda card: card.position == position), position]
              for position in range(1, 9)]
    lineup.append([take(68, lambda card: card.position > 0), 9])
    bench = [take(rank, lambda card: card.position > 0) for rank in (61, 63, 65, 67)]
    starters = [take(rank, lambda card: card.starter) for rank in (64, 65, 67, 68, 69)]
    relief = [take(rank, lambda card: card.position == 0 and not card.starter)
              for rank in (64, 65, 66, 67, 68, 68, 69, 70)]
    legacy_reward = max((card for card in players if card.position == 1),
                        key=lambda card: (card.rank, -card.player_id)).item
    return cards, dict(lineup=lineup, bench=bench, starters=starters, relief=relief), legacy_reward


def club_catalogue(players, club=None):
    pool = sorted(players, key=lambda card: (club is not None and card.team != club, -card.rank, card.player_id))
    reward = next(card for card in pool if card.position == 1) if club is None else None
    picked = {reward.item: reward} if reward else {}

    def eligible(card):
        return club is not None or card.rank <= 85

    def take(predicate, count):
        fits = [card for card in pool if card.item not in picked and eligible(card) and predicate(card)]
        if len(fits) < count:
            raise ValueError('LE90 catalogue lacks enough players for the starter squad')
        choices = fits[:count]
        picked.update((card.item, card) for card in choices)
        return [card.item for card in choices]

    lineup = [[take(lambda card: card.position == position, 1)[0], position]
              for position in range(1, 9)]
    lineup.append([take(lambda card: card.position > 0, 1)[0], 9])
    bench = take(lambda card: card.position > 0, 4)
    starters = take(lambda card: card.starter, 5)
    relief = take(lambda card: card.position == 0 and not card.starter, 8)
    return picked, dict(lineup=lineup, bench=bench, starters=starters, relief=relief), reward.item if reward else None


def load_club_metadata(source):
    data = (source / 'ROSTERS_LIVE.BIN').read_bytes()
    marker = 8 + struct.unpack_from('<I', data, 4)[0]
    if data[:4] != b'LE90' or data[8:14] != b'[DESC]' or data[marker:marker + 6] != b'[DATA]':
        raise ValueError('expected LE90 club data')
    begin, _, count = table(data, marker + 6, b'D_TEAM_PROF', 96)
    if count < 30:
        raise ValueError('missing MLB clubs in LE90')
    clubs = {}
    for index in range(30):
        row = data[begin + 96 * index:begin + 96 * (index + 1)]
        team_id = struct.unpack_from('<I', row, 47)[0]
        if team_id != index or row[46] >= len(DIVISIONS):
            raise ValueError('unexpected LE90 MLB club ordering')
        location, name, abbreviation = (part.split(b'\0', 1)[0].decode('latin-1')
                                        for part in (row[:20], row[20:40], row[40:45]))
        clubs[index] = dict(id=index, name=name, location=location, abbreviation=abbreviation,
                            division=DIVISIONS[row[46]])
    return clubs


def load_clubs(source, players):
    clubs = {}
    for index, metadata in load_club_metadata(source).items():
        cards, squad, _ = starter_catalogue(players.values(), club=index)
        clubs[index] = metadata, cards, squad
    return clubs


def node(parent, tag, **attrs):
    return ET.SubElement(parent, tag, {key: str(value) for key, value in attrs.items()})


def ids(squad):
    return [row[0] for row in squad['lineup']] + [item for group in GROUPS[1:] for item in squad[group]]


def read_unlock_setting(path):
    """Read the Show 23 profile flag once at the start of Play."""
    if path is None:
        return False
    try:
        with path.open('rb') as file:
            raw = file.read(4097)
        if len(raw) > 4096:
            return False
        setting = json.loads(raw.decode('utf-8'), object_pairs_hook=tuple)
    except (OSError, ValueError, RecursionError):
        return False
    return (isinstance(setting, tuple) and len(setting) == 1
            and setting[0][0] == 'unlock_all_cards' and setting[0][1] is True)


class DiamondDynasty:
    def __init__(self, path, catalogue, clubs=None, *, unlock_setting=None, unlock_all_cards=None, read_only=False,
                 equipment=None):
        self.path = path
        self.read_only = read_only
        self.equipment = equipment
        self.cards, self.initial, self.reward = catalogue
        self.reward_catalogue = defaultdict(list)
        self.reward_roster = defaultdict(list)
        self.reward_art = {}
        self.mounted_reward_art = None
        self.showdown_cover_names = set()
        self.unlock_all_cards = (read_unlock_setting(unlock_setting) if unlock_all_cards is None
                                 else unlock_all_cards)
        self.unlocked_squad = None
        self.local_cards = {item: card for item, card in self.cards.items() if card.imported is None}
        self.imported_pack_items = tuple(card.item for card in self.cards.values() if card.imported is not None
                                         and 'THE SHOW PACK' in (card.imported.get('locations') or ()))
        self.clubs = clubs or {}
        self.state = None
        if path.exists():
            self.state = json.loads(path.read_text(encoding='utf-8'))
            if self.state['version'] != 1:
                raise ValueError('unknown local Diamond Dynasty save version')
            self.cards = self.cards.copy()
            for item, saved in self.state.get('imported_cards', {}).items():
                item = int(item)
                current = self.cards.get(item)
                if current is not None and (current.imported is None or
                        current.imported['uuid'] != saved['imported']['uuid']):
                    raise ValueError(f'different cards share item ID {item} in catalogue and saved inventory')
                if current is None or current.imported is None or current.position != saved['position'] or (
                        current.imported['display_position'] != saved['imported']['display_position']):
                    restored = dict(saved)
                    for field in ('attributes', 'looks', 'profile'):
                        restored[field] = bytes.fromhex(saved[field])
                    card = Card(**restored)
                    if card.item != item:
                        raise ValueError('invalid imported card ID in local Diamond Dynasty save')
                    self.cards[item] = card
            if self.has_team and 'starter_ids' not in self.state:
                _, self.initial, _ = club_catalogue(card for card in self.local_cards.values() if card.team < 30)
            if self.has_team and not self.legal(self.state['squad'], self.state):
                raise ValueError('invalid local Diamond Dynasty save')

    def bind_card_art(self, bindings, roster_bindings=None):
        roster_bindings = roster_bindings or {}
        for item, card in self.cards.items():
            if card.imported is None or card.item in LOCAL_EDITION_ITEMS:
                binding = roster_bindings.get(card.player_id)
            else:
                binding = bindings.get(card.imported['uuid'])
            if binding is not None:
                self.cards[item] = replace(card, art=(binding.handle, binding.id or card.item, binding.border_style))

    def with_local_edition_art(self, card):
        if self.mounted_reward_art:
            binding = self.mounted_reward_art.binding(f'{card.first} {card.last}', card.imported['series'],
                                                      card.imported['team_short_name'], exact=True)
            if binding:
                return replace(card, art=(binding.handle, binding.id or card.item, binding.border_style))
        return card

    def make_local_edition(self, edition):
        roster_item, record = edition.roster_item, edition.record
        existing = self.cards.get(edition.item)
        if existing is not None:
            return existing if existing.imported and existing.imported['uuid'] == record['uuid'] else None
        native = self.cards.get(roster_item)
        if native is None:
            # Some WBC players are in the full LE90 roster but outside MLB clubs.
            identities = self.reward_roster.get(dd_programs.normalized(record['name']), ())
            native = next((row for row in identities if row.item == roster_item), None)
        if native is None or native.imported is not None:
            return None
        card = replace(native, imported=record, attributes=imported_attributes(native, record))
        return self.with_local_edition_art(card)

    def bind_reward_metadata(self, records, identities, roster_bindings, display_bindings, *, mounted_art=None):
        self.reward_art = display_bindings
        self.mounted_reward_art = mounted_art
        # Restored editions already received their roster fallback in bind_card_art.
        for item in LOCAL_EDITION_ITEMS.keys() & self.cards.keys():
            self.cards[item] = self.with_local_edition_art(self.cards[item])
        for row in records:
            self.reward_catalogue[dd_programs.normalized(row['name'])].append(row)
        for card in identities:
            binding = roster_bindings.get(card.player_id)
            if binding is not None:
                card = replace(card, art=(binding.handle, binding.id or card.item, binding.border_style))
            self.reward_roster[dd_programs.normalized(f'{card.first} {card.last}')].append(card)

    def reward_card_fields(self, item):
        spec = dd_programs.STANDIN_CARDS.get(item)
        if spec is not None:
            return dd_programs.standin_fields(self, spec)
        # Original XP path reward faces have their club in the authored texture stem.
        texture = dd_economy.REWARD_CARDS[item][3]
        prefix = texture.split('_')
        club = 'NYY' if item == 542001 else prefix[2]
        team = dd_affinity.CLUB_IDS.get(club, 511)
        return dict(team_id=team, team_short_name=club if team < 30 else 'FA')

    def reward_art_fields(self, name, series, club, item):
        binding = self.mounted_reward_art.binding(name, series, club) if self.mounted_reward_art else None
        return (dict(actionshot_handle=binding.handle, actionshot_id=binding.id or item,
                     border_style=binding.border_style) if binding else {})

    @property
    def has_team(self):
        return self.state is not None and 'team' in self.state

    def save(self, state):
        existing = state.get('imported_cards', {})
        saved = existing.copy()
        referenced = set(map(int, state.get('owned_items', ())))
        referenced.update(pack['card_item'] for pack in state.get('packs', {}).values() if 'card_item' in pack)
        for key in ('showdown', 'showdown_derby'):
            showdown = state.get(key, {}).get('run') or {}
            referenced.update(showdown.get('offers', ()))
        for entry in state.get('showdown_local', {}).values():
            referenced.update((entry.get('run') or {}).get('offers', ()))
        for item in sorted(referenced):
            card = self.cards.get(item)
            if card is None or card.imported is None or str(item) in saved:
                continue
            snapshot = asdict(card)
            snapshot.pop('art')
            for field in ('attributes', 'looks', 'profile'):
                snapshot[field] = snapshot[field].hex()
            saved[str(item)] = snapshot
        if len(saved) != len(existing):
            state = dict(state, imported_cards=saved)
        if self.read_only:
            self.state = state
            return
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                         prefix='.dd-state-', delete=False) as file:
            scratch = file.name
            try:
                json.dump(state, file, indent=2)
                file.flush()
                os.fsync(file.fileno())
            except BaseException:
                file.close()
                os.unlink(scratch)
                raise
        try:
            os.replace(scratch, self.path)
        finally:
            if os.path.exists(scratch):
                os.unlink(scratch)
        self.state = state

    def team_state(self, response):
        flags = dict(has_team=int(self.has_team), needs_draft=0, season_locked=0,
                     new_season=0, has_rewards=0, onramp_done=int(self.has_team), show_content_szn_intro=0)
        flags.update({name.upper(): value for name, value in list(flags.items())})
        flags = {key: str(value) for key, value in flags.items()}
        response.attrib.update(flags)
        node(node(response, 'container', **flags), 'hash', **flags)
        node(response, 'hash', **flags)

    def team_attrs(self):
        return dict(self.state['team'], id=TEAM_ID, is_logo_approved='true', has_dh=1,
                    onramp_step=1, is_competent=1, wins=0, losses=0,
                    home_uniform_team_id=0, away_uniform_team_id=0)

    def update_uniform(self, response, params):
        state = deepcopy(self.state)
        team = state['team']
        for key, value in params.items():
            if key in ('home_uniform_id', 'away_uniform_id'):
                if int(value) >= 0:
                    team[key] = int(value)
            elif key.startswith('uniform_') and re.fullmatch(r'[a-z_0-9]{1,80}', key):
                if isinstance(value, list):
                    value = ','.join(str(part) for part in value)
                if type(value) in (int, str) and len(str(value)) <= 1500:
                    team[key] = value
        if state != self.state:
            self.save(state)
        node(response, 'arena_team', id=TEAM_ID)
        node(response, 'uniforms', home_uniform_id=team.get('home_uniform_id', TEAM_ID),
             away_uniform_id=team.get('away_uniform_id', TEAM_ID))

    def create(self, response, params):
        if not self.has_team:
            team = {key: value for key, value in params.items()
                    if re.fullmatch(r'[a-z][a-z_0-9]{0,80}', key) and type(value) in (str, int, float)
                    and len(str(value)) <= 400 and all(ord(ch) >= 32 for ch in str(value))}
            for key, default in [('name', 'Local Nine'), ('location', 'Local'), ('abbreviation', 'LOC')]:
                team[key] = str(team.get(key) or default)
            state = self.state if self.state is not None else dd_economy.new_profile()
            self.save(dict(state, team=team, squad=deepcopy(self.initial), starter_ids=ids(self.initial)))
        node(response, 'arena_team', id=TEAM_ID)

    def base_owned(self, state):
        initial = ids(self.initial) if 'team' in state else ()
        owned = set(state.get('starter_ids', initial))
        if state.get('opened'):
            owned.add(self.reward)
        if state.get('welcome_claimed'):
            owned.add(GURRIEL)
        return owned

    def owned(self, state):
        return self.base_owned(state) | {int(item) for item, count in state.get('owned_items', {}).items()
                                         if count > 0 and int(item) in self.cards}

    def playable(self, state):
        return self.cards.keys() if self.unlock_all_cards else self.owned(state)

    def active_squad(self, state=None):
        state = self.state if state is None else state
        return self.unlocked_squad if self.unlock_all_cards and self.unlocked_squad is not None else state['squad']

    def legal(self, squad, state, *, unlocked=False):
        cards = ids(squad)
        available = self.playable(state) if unlocked else self.owned(state)
        if len(cards) != 26 or len(set(cards)) != 26 or not set(cards) <= available:
            return False
        if len({self.cards[item].player_id for item in cards}) != 26:
            return False
        if [len(squad[group]) for group in GROUPS] != [9, 4, 5, 8]:
            return False
        if sorted(position for _, position in squad['lineup']) != list(range(1, 10)):
            return False
        return all(self.cards[item].position == pos or (pos == 9 and self.cards[item].position > 0)
                   for item, pos in squad['lineup']) and all(self.cards[item].position > 0 for item in squad['bench']) and all(
                   self.cards[item].starter for item in squad['starters']) and all(
                   self.cards[item].position == 0 and not self.cards[item].starter for item in squad['relief'])

    def lineup(self, response, *, squad_override=None, cards_override=None):
        squad = self.active_squad() if squad_override is None else squad_override
        cards = self.cards if cards_override is None else cards_override
        parent = node(response, 'arena_lineups', name=self.state['team']['name'], is_dd=1,
                      is_season_squad=0, has_dh=1, curr_season_eligible=1, capt_pos=0, capt_pit=0,
                      coachs_run_eligible=1)
        node(parent, 'season', name='Live Series', short_name='1')
        hitters = [cards[item] for item, _ in squad['lineup']]
        pitchers = [cards[item] for group in ('starters', 'relief') for item in squad[group]]

        def average_attributes(*ratings):
            total = sum(card.attributes[RATINGS[rating]] for card in hitters for rating in ratings)
            return total // (len(hitters) * len(ratings))

        node(parent, 'stats', ovr=sum(cards[item].rank for item in ids(squad)) // 26,
             con=average_attributes('contact_left', 'contact_right'),
             pwr=average_attributes('power_left', 'power_right'),
             spd=average_attributes('speed'), pit=sum(card.rank for card in pitchers) // len(pitchers),
             **{'def': average_attributes('fielding_ability')})
        for group in GROUPS:
            container = node(parent, group)
            for index, row in enumerate(squad[group]):
                item, pos = row if group == 'lineup' else (row, cards[row].position)
                node(container, 'position', **cards[item].fields(), new_position=pos, group=group,
                     order=index + 1, display_order=index + 1, out_of_season=0, in_squad=1,
                     **cards[item].lineup_text(pos))

    def edit(self, route, params, *, squad_override=None):
        state = self.state
        squad = deepcopy(self.active_squad() if squad_override is None else squad_override)
        allow_loans = self.unlock_all_cards and squad_override is None

        def slot(group, index):
            index = int(index)
            if group not in GROUPS or not 0 <= index < len(squad[group]):
                raise DDRequestError('Invalid squad slot.')
            return squad[group], index

        def get(group, row):
            return row[0] if group == 'lineup' else row

        def replace(group, target, index, item):
            target[index] = [item, target[index][1]] if group == 'lineup' else item

        if route.endswith('assign_player'):
            group = params.get('type', 'lineup')
            rows, ix = slot(group, params.get('slot', -1))
            item = int(params.get('item_mlb_player_id', 0))
            available = self.playable(state) if allow_loans else self.owned(state)
            if item not in available:
                raise DDRequestError('Player is not owned.')
            old = get(group, rows[ix])
            for current in GROUPS:
                for index, row in enumerate(squad[current]):
                    if get(current, row) == item:
                        replace(current, squad[current], index, old)
            replace(group, rows, ix, item)
        else:
            first = params.get('type1', 'lineup')
            second = params.get('type2', first)
            left, first_index = slot(first, params.get('slot_from', -1))
            right, second_index = slot(second, params.get('slot_to', -1))
            if first == second == 'lineup':
                left[first_index], right[second_index] = right[second_index], left[first_index]
            else:
                a, b = get(first, left[first_index]), get(second, right[second_index])
                replace(first, left, first_index, b)
                replace(second, right, second_index, a)
        if not self.legal(squad, state, unlocked=allow_loans):
            raise DDRequestError('This edit would make the squad ineligible.')
        if squad_override is not None:
            return squad
        if allow_loans:
            self.unlocked_squad = squad
        elif squad != state['squad']:
            self.save(dict(state, squad=squad))

    def view_team(self, response, club=None, *, squad_override=None, cards_override=None, team_overrides=None,
                  team_equipment=None):
        if club is None:
            team, cards, squad = self.team_attrs(), self.cards, self.active_squad()
        else:
            team, cards, squad = self.clubs[club]
            team = dict(team, has_dh=1, home_uniform_team_id=club, away_uniform_team_id=club)
        if squad_override is not None:
            squad = squad_override
        if cards_override is not None:
            cards = cards_override
        # The native reader requires audio, HSV, and record fields before it
        # installs the team identity and uniforms into the matchup.
        fields = dict(wins=0, losses=0, rating=0, rating_coop=0, draft_state=0, logo_version=0,
                      is_logo_approved='true', audio_comm_location=0, audio_comm_name=0,
                      primary_hue=0, primary_saturation=0, primary_brightness=60,
                      secondary_hue=0, secondary_saturation=0, secondary_brightness=255,
                      tertiary_hue=0, tertiary_saturation=0, tertiary_brightness=0)
        fields.update(team)
        fields.update(team_overrides or {})
        player_equipment = None
        if team_equipment:
            # The matchup reader takes the bat model from the team slot and
            # also parses the position-indexed item IDs on each player's row.
            fields.update({f'item_slot_{slot}': item for slot, item in team_equipment.items()})
            player_equipment = ','.join(str(team_equipment.get(slot, 0))
                                        for slot in range(dd_equipment.TEAM_SLOT_COUNT))
        node(response, 'arena_team', **fields)
        players = node(response, 'arena_players', total=26, appearance_names='|'.join(APPEARANCE_NAMES),
                       attribute_names='|'.join(('ovr', *NATIVE_ATTRIBUTES, 'bat_prc_c_field')),
                       stat_names='ENERGY')
        batting_without_dh = 0
        for group in GROUPS:
            for index, row in enumerate(squad[group]):
                item, pos = row if group == 'lineup' else (row, cards[row].position)
                fields = cards[item].game_fields()
                if player_equipment is not None:
                    fields['item_equips'] = player_equipment
                fields.update(pitching_role=0, pitching_position=0)
                if group == 'lineup':
                    fields.update(rwdh_pos=pos, rwdh_ord=index, lwdh_pos=pos, lwdh_ord=index)
                    if pos != 9:
                        fields.update(rwodh_pos=pos, rwodh_ord=batting_without_dh,
                                      lwodh_pos=pos, lwodh_ord=batting_without_dh)
                        batting_without_dh += 1
                elif group == 'starters':
                    fields.update(pitching_role=1, pitching_position=index)
                    if index == 0:
                        fields.update(rwodh_pos=0, rwodh_ord=8, lwodh_pos=0, lwodh_ord=8)
                elif group == 'relief':
                    role, place = ((2, 0), (3, 0), (3, 1), (4, 0), (4, 1), (4, 2), (4, 3), (5, 0))[index]
                    fields.update(pitching_role=role, pitching_position=place)
                node(players, 'arena_player', **fields)

    def view_cpu_teams(self, response):
        parent = node(response, 'vscpu_value')
        for difficulty, weights in dd_economy.CPU_ODDS.items():
            level = node(parent, 'skill_level', name=difficulty)
            odds = {name: f'{points / 100:.2f}' for name, points in zip(dd_economy.CPU_GRADES, weights, strict=True)}
            for club, (team, cards, squad) in self.clubs.items():
                batting = [cards[item] for item, _ in squad['lineup']]
                pitchers = [cards[item] for group in ('starters', 'relief') for item in squad[group]]
                avg = lambda pool, attr: sum(c.attributes[attr] for c in pool) // len(pool)
                node(level, 'team', team_id=club, division=team['division'],
                     ovr_val=avg(batting + pitchers, 3), con_val=avg(batting, 5), pwr_val=avg(batting, 7),
                     pit_val=avg(pitchers, 3), def_val=avg(batting, 20), spd_val=avg(batting, 15),
                     record='0-0', team_avg='.000', team_era='0.00', **odds)

    def cpu_loading_screen(self, response, params):
        if 'home_team_id' not in params or 'away_team_id' not in params:
            return
        teams = {side: int(params[f'{side}_team_id']) for side in ('home', 'away')}
        if TEAM_ID not in teams.values() or not any(club in self.clubs for club in teams.values()):
            return
        local_cards = ids(self.active_squad())
        if self.state.get('cpu_setup') != teams or self.state.get('cpu_setup_cards') != local_cards:
            self.save(dict(self.state, cpu_setup=teams, cpu_setup_cards=local_cards))

        node(response, 'tourncheck', home=0, away=0)
        cards = node(response, 'cards')
        # The title looks up rows by roster ID within the two 26-player sides.
        for side, club in teams.items():
            if club == TEAM_ID:
                squad = (self.cards[item] for item in local_cards)
            else:
                _, roster, lineup = self.clubs[club]
                squad = (replace(roster[item], art=self.cards[item].art) if item in self.cards else roster[item]
                         for item in ids(lineup))
            for card in squad:
                hands = card.lineup_text(card.position)
                node(cards, 'player', **card.fields(), bat_hand='RLS'.index(hands['bat_hand']),
                     throw_hand='RL'.index(hands['throw_hand']), captain=0, captained=0)
            node(response, f'captains_{side}', has_pitcher=0, has_position=0)

    def record_cpu_report(self, report, digest, account_id, account_name, created_at):
        if self.state is None:
            raise ValueError('no local Diamond Dynasty team')
        if (report['game_type'], report['sub_mode']) == ('ARENA', dd_quest.SUB_MODE):
            return dd_quest.record_result(self, report, digest, account_id, account_name, created_at, TEAM_ID)
        if (report['game_type'], report['sub_mode']) == ('ARENA', dd_conquest.SUB_MODE):
            return dd_conquest.record_result(self, report, digest, account_id, account_name, created_at, TEAM_ID)
        if report['game_type'] == 'ARENA' and report['sub_mode'] in dd_mini.SUB_MODES:
            return dd_mini.record_result(self, report, digest, account_id, account_name, created_at, TEAM_ID)
        if (report['game_type'], report['sub_mode']) != ('ARENA', 3):
            raise ValueError('report is outside Play vs CPU')
        if report['outcome'] not in ('FINISHED', 'QUIT', 'QUIT_ON'):
            raise ValueError('unknown CPU outcome')
        game_uuid = report['game_uuid']
        if str(uuid.UUID(game_uuid)) != game_uuid:
            raise ValueError('invalid CPU game UUID')
        receipts = self.state.get('cpu_receipts', {})
        if game_uuid in receipts:
            if receipts[game_uuid]['digest'] != digest:
                raise ValueError('conflicting CPU report for a recorded UUID')
            return 'duplicate'
        if report['teams'] != self.state.get('cpu_setup'):
            raise ValueError('report does not match the selected CPU matchup')
        teams = {}
        for side, team_id in report['teams'].items():
            if team_id == TEAM_ID:
                team = self.team_attrs()
                owner_id, owner_name = account_id, account_name
                player_ids = (account_id,)
            else:
                team = self.clubs[team_id][0]
                owner_id, owner_name = 0, 'CPU'
                # The v12 report can use the CPU club ID as its participant ID.
                player_ids = (0, team_id)
            if report['players'][side] not in player_ids:
                raise ValueError('report player does not match the selected team')
            teams[side] = dict(id=team_id, name=team['name'], location=team['location'],
                               owner_id=owner_id, owner_name=owner_name)
        retained = {key: report[key] for key in ('outcome', 'scheduled', 'totals', 'line_score')}
        receipt = dict(retained, digest=digest, teams=teams, created_at=created_at)
        state = dict(self.state, cpu_receipts={**receipts, game_uuid: receipt}, cpu_setup=None,
                     last_cpu_game=game_uuid)
        side = 'home' if report['teams']['home'] == TEAM_ID else 'away'
        earned = dd_progression.record_game(state, report, side, dd=self,
                                            card_ids=self.state.get('cpu_setup_cards', ids(state['squad'])))
        receipt.update(xp=earned, aligned_progress=dd_progression.current(state))
        other = 'away' if side == 'home' else 'home'
        if report['outcome'] == 'FINISHED' and report['totals'][side]['runs'] > report['totals'][other]['runs']:
            skill = dd_quest.reported_skill(report, dd_quest.ROOKIE_SKILL)
            difficulty = dd_quest.DIFFICULTIES[skill - dd_quest.ROOKIE_SKILL]
            # Keep the existing receipt key so old saves use the same postgame path.
            receipt['rookie_reward'] = dd_economy.cpu_reward(self, state, difficulty)
        receipt['postgame_grants'] = dd_progression.game_grants(self.state, state)
        self.save(state)
        return 'accepted'

    def cpu_summary(self, response, game_uuid):
        record = self.state.get('cpu_receipts', {}).get(game_uuid) or dd_quest.report_receipt(self.state, game_uuid)
        if record is None:
            record = (self.state.get('conquest', {}).get('receipts', {}).get(game_uuid)
                      or self.state.get('conquest_field', {}).get('receipts', {}).get(game_uuid)
                      or dd_conquest.local.report_receipt(self.state, game_uuid)
                      or dd_mini.report_receipt(self.state, game_uuid))
            if record is None:
                return
        totals = record['totals']
        teams = record['teams']
        mode = record.get('mode', 'Play vs. CPU')
        if mode == 'Mini Seasons':
            teams = {side: dd_mini.summary_team(team) for side, team in teams.items()}
        scores = record['line_score']
        winner = None
        if record['outcome'] == 'FINISHED' and totals['home']['runs'] != totals['away']['runs']:
            winner = 'home' if totals['home']['runs'] > totals['away']['runs'] else 'away'
        won = bool(winner and teams[winner]['id'] == TEAM_ID)
        fallback_innings = record.get('scheduled', 0) if record['outcome'] == 'FINISHED' else 0
        innings = max((int(n) for line in scores.values() for n in line), default=fallback_innings)
        if record['outcome'] != 'FINISHED':
            mode += ' (Quit)'
        sub_mode = record.get('sub_mode', 3)
        summary = node(response, 'arena_game_summary', uuid=game_uuid, game_type=mode,
                       created_at=record['created_at'], sub_mode=sub_mode, sub_mode_id=sub_mode,
                       is_ai_game='true', is_winning_team=str(won).lower(), home_won=int(winner == 'home'),
                       winning_team=teams[winner]['name'] if winner else '', wins=int(won),
                       losses=int(bool(winner and not won)), skill_level_name=record.get('skill_name', 'Rookie'),
                       skill_level_id=record.get('skill_level', 0),
                       tickets_earned=record.get('xp', 0), display_index=0, cum_wins=int(won),
                       outcome=record['outcome'])
        stats = dict(innings=innings, s_____99z9vvcviz_3='')
        for inning in range(1, max(9, innings) + 1):
            stats[f'inning_{inning}'] = inning
        for side, team in teams.items():
            stats.update({f'{side}_name': team['name'], f'{side}_full_id': team['owner_name'],
                          f'{side}_player_id': team['owner_id']})
            stats.update({f'{side}_{stat}': value for stat, value in totals[side].items()})
            stats.update({f'{side}_runs_{i}': scores[side].get(str(i), '-')
                          for i in range(1, max(9, innings) + 1)})
            ratings = {f'rating_{part}{suffix}': 0 for suffix in ('', '2', '3')
                       for part in ('init', 'change', 'end')}
            node(summary, f'{side}_team', **team, **ratings)
        node(summary, 'game', **stats)

    def cpu_mission(self, parent, complete, tag='mission'):
        return node(parent, tag, id=1, name='Finish a Play vs. CPU game', type=10,
                    description='Complete a Diamond Dynasty Play vs. CPU game.',
                    tickets=CPU_MISSION_XP, progress_current=int(complete), progress_max=1,
                    is_complete=int(complete))

    def cpu_program(self, parent, xp, complete):
        earned = min(xp, CPU_TIER_XP)
        return node(parent, 'program', id=CPU_PROGRAM_ID, xp_program_id=CPU_PROGRAM_ID,
                    name='Local Diamond Dynasty', name_short='Local DD', description='Finish a Play vs. CPU game.',
                    ticket_earned=earned, tickets_earned=earned, total_tickets=CPU_TIER_XP,
                    max_program_tickets=CPU_TIER_XP, total_program_tickets=CPU_TIER_XP,
                    xp_earned=xp, xp_to_next_level=CPU_TIER_XP - earned, current_level=int(complete),
                    next_level=1, is_complete=int(complete), current_stage=0,
                    percent_complete=100 * earned // CPU_TIER_XP)

    def cpu_progress_reply(self, response, route, params):
        progress = self.state.get('cpu_progress', {})
        xp = progress.get('xp', 0)
        complete = progress.get('mission_complete', False)
        if route == 'arena.active_xp_program':
            node(response, 'program', xp_program_id=CPU_PROGRAM_ID)
        elif route in ('mission.view_client', 'program.mission_details'):
            self.cpu_mission(node(response, 'missions'), complete)
        elif route in ('program.all_progress', 'program.view', 'program.list_filtered'):
            if route == 'program.view' and int(params.get('program_id', CPU_PROGRAM_ID)) not in (0, CPU_PROGRAM_ID):
                return
            parent = node(response, 'programs', has_new_programs=0) if route == 'program.list_filtered' else response
            program = self.cpu_program(parent, xp, complete)
            stage = node(node(program, 'stages'), 'stage', stage=0, is_unlocked=1)
            self.cpu_mission(node(stage, 'goals', is_group=0, type_tab=0), complete, 'goal')
            tier = node(node(program, 'rewards'), 'reward', level=1, name='Stubs',
                        tickets_required=CPU_TIER_XP, cur_val=min(xp, CPU_TIER_XP), type_id=-1,
                        is_claimed=int(progress.get('tier_claimed', False)))
            node(node(tier, 'extras'), 'extra', amount=CPU_TIER_STUBS, type_index=1, label='Stubs')
        else:
            game_uuid = params.get('uuid', self.state.get('last_cpu_game'))
            receipt = (self.state.get('cpu_receipts', {}).get(game_uuid)
                       or dd_quest.report_receipt(self.state, game_uuid)
                       or self.state.get('diamond_quest_moment_receipts', {}).get(game_uuid)
                       or dd_mini.report_receipt(self.state, game_uuid)
                       or {})
            if not receipt or 'aligned_progress' in receipt:
                dd_progression.post_game(self, node, response, receipt, dd_progression.current(self.state))
                return
            post = node(response, 'post_game', earned_tickets=receipt.get('xp', 0))
            node(post, 'rewards')
            earned = receipt.get('xp_total', xp)
            program = self.cpu_program(post, earned, earned >= CPU_TIER_XP)
            node(program, 'reward_data', level=1, tickets_required=CPU_TIER_XP)
            if receipt.get('mission_awarded'):
                self.cpu_mission(node(post, 'missions'), True)
            if receipt.get('tier_awarded'):
                tier = node(program, 'xp_reward', level=1, name='Stubs', tickets_required=CPU_TIER_XP)
                node(node(tier, 'extra_reward'), 'reward', amount=CPU_TIER_STUBS, type_index=1, label='Stubs')

    def collection_groups(self, response):
        groups = node(response, 'collection_groups')
        saved = self.state.get('starter_collection', {})
        node(groups, 'collection_group', id=STARTER_GROUP_ID, name='Starter Collections',
             texture_name='COLLECT_STARTER', description='Collect three players from your starter squad.',
             num_complete_collections=int(bool(saved.get('claimed'))), total_collections=1,
             progress_current=len(saved.get('locked', ())), progress_max=3)
        dd_exchanges.groups_reply(self, node, groups)

    def starter_collection(self, response, route, params):
        tile = dict(id=STARTER_COLLECTION_ID, name='Starter Infield', texture_name='COLLECT_STARTER_INFIELD',
                    description='Collect three players from your starter squad.')
        saved = self.state.get('starter_collection', {})
        if route == 'collection.view_collections':
            tiles = node(response, 'collections')
            if int(params.get('collection_group_id', 0)) == STARTER_GROUP_ID:
                node(tiles, 'collection', **tile, is_complete=str(bool(saved.get('claimed'))).lower())
            return
        if int(params.get('collection_id', 0)) != STARTER_COLLECTION_ID:
            raise DDRequestError('Unknown local collection.')
        members = {item: self.cards[item] for item, _ in self.initial['lineup'][1:4]}
        owned = self.owned(self.state)
        locked = set(saved.get('locked', ()))

        if route == 'collection.view_collect_all':
            available = node(node(response, 'items'), 'available')
            for item, card in members.items():
                if item in owned and card.fields()['uuid'] not in locked:
                    node(available, 'item', **card.fields())
            return
        if route == 'collection.advance':
            selection = params.get('item_ids')
            if not isinstance(selection, str) or not selection or len(selection) > 11 * len(members):
                raise DDRequestError('Select cards to collect.')
            try:
                selected = [int(part) for part in selection.split(',')]
            except ValueError as exc:
                raise DDRequestError('Invalid collection selection.') from exc
            if len(set(selected)) != len(selected) or any(item not in members or item not in owned for item in selected):
                raise DDRequestError('You must own every selected card in this set.')
            new = {members[item].fields()['uuid'] for item in selected} - locked
            if new:
                locked.update(new)
                complete = len(locked) == len(members)
                awarded = complete and not saved.get('claimed')
                saved = dict(locked=sorted(locked), claimed=complete)
                stubs = self.state.get('solo_stubs', 0) + (STARTER_COLLECTION_STUBS if awarded else 0)
                self.save(dict(self.state, starter_collection=saved, solo_stubs=stubs))

        complete = bool(saved.get('claimed'))
        claimed = str(complete).lower()
        detail = node(response, 'collection', **tile, is_complete=claimed, complete=int(complete), page=1, total_pages=1)
        items = node(detail, 'items')
        for item, card in members.items():
            fields = card.fields()
            collected = fields['uuid'] in locked
            fields.update(quantity=int(item in owned), collection_index=int(collected), no_sell=int(collected),
                          is_collectable=int(item in owned and not collected),
                          slot_type_id=0, sub_category_id=0)
            node(items, 'item', **fields)
        rewards = node(detail, 'rewards', progress_current=len(locked), progress_max=len(members))
        node(rewards, 'reward', name='Stubs', item_id=0, qty_required=len(members), has_collected=claimed,
             stubs=STARTER_COLLECTION_STUBS, xp=0)

    def inventory(self, response, params, *, squad_override=None, allowed=lambda card: True):
        squad = self.active_squad() if squad_override is None else squad_override
        allow_loans = self.unlock_all_cards and squad_override is None
        players = self.playable(self.state) if allow_loans else self.owned(self.state)
        available = [item for item in players - set(ids(squad)) if allowed(self.cards[item])]
        pos = int(params.get('filt_pos', -1))
        if pos >= 0:
            available = [item for item in available if self.cards[item].position == pos or
                         (pos == 9 and self.cards[item].position > 0)]
        role = int(params.get('filt_role', -1))
        if pos == 0 and role in (0, 1):     # the game asks for starters or for relievers
            available = [item for item in available if self.cards[item].starter == (role == 0)]
        available.sort(key=lambda item: (-self.cards[item].rank, self.cards[item].last, item))
        # The picker's cursor stops at the seventh card, so everything behind it needs a page of its own.
        per_page = 7
        pages = max(1, (len(available) + per_page - 1) // per_page)
        page = max(0, min(int(params.get('page') or 0), pages - 1))
        total = len(available)
        start = page * per_page
        available = available[start:start + per_page]
        cards = node(response, 'arena_cards', count=len(available), total=total)
        for index, item in enumerate(available, start + 1):
            node(cards, 'arena_card', **self.cards[item].fields(), new_position=max(0, pos),
                 order=index, display_order=index, out_of_season=0, in_squad=0,
                 **self.cards[item].lineup_text(self.cards[item].position if pos < 0 else pos))
        node(response, 'page_stats', cur_page=page + 1, max_page=pages, total=total, per_page=per_page)

    @staticmethod
    def card_filter(parent, tag, name, label, values, selected, *, read_only=False):
        options = ','.join(values)
        node(parent, tag, opt_type='enum', name=name, display_name=label, values=options,
             display_values=options, default_value=selected, tool_tip='', min_length=0, max_length=0,
             step=1, read_only=str(read_only).lower())

    def card_inventory(self, response, params, route):
        if params.get('filter_type', 'Mlb Player') != 'Mlb Player':
            return
        series = ['All Series', 'Live Series', *sorted({card.imported['series']
                  for card in self.cards.values() if card.imported is not None and card.imported['series'] != 'Live'})]
        if route == 'inventory.get_filter':
            self.card_filter(node(response, 'search_filters'), 'search_filter', 'filter_series',
                             'Series', series, 'All Series')
            return
        search = route == 'inventory.search_collection'
        default = 'All Series' if search else 'Live Series'
        selected = params.get('filter_series') or default
        if selected == 'Default Series':
            selected = default
        if selected not in series and isinstance(selected, str) and selected.endswith(' Series'):
            selected = selected[:-7]
        wanted = 'Live' if selected == 'Live Series' else selected
        pool = [card for card in self.cards.values() if wanted == 'All Series' or
                (card.imported['series'] if card.imported else 'Live') == wanted]
        playable = self.playable(self.state)
        cards = sorted((card for card in pool if card.item in playable),
                       key=lambda card: (-card.rank, card.last, card.first, card.item))
        collected = len(cards)
        page, pages = 0, 1
        if search:
            pages = max(1, (collected + 24) // 25)
            page = max(0, min(int(params.get('page') or 0), pages - 1))
            cards = cards[page * 25:(page + 1) * 25]
            node(response, 'page_stats', cur_page=page + 1, max_page=pages, total=collected, per_page=25)
        items = node(response, 'items', count=len(cards), total=collected, page=page + 1, pages=pages,
                     items_collected=collected, items_total=len(pool))
        base = self.base_owned(self.state)
        for index, card in enumerate(cards, 1):
            fields = card.fields()
            fields.update(self.card_ownership(card.item, base), order=index, captain=0, captained=0)
            node(items, 'item', **fields)
        if not search and selected in series:
            filters = node(response, 'dynamic_filters')
            self.card_filter(filters, 'filter_special', 'filter_special', 'Special', ['All Players'],
                             'All Players', read_only=True)
            self.card_filter(filters, 'filter_type', 'filter_type', 'Type', ['Mlb Player'],
                             'Mlb Player', read_only=True)
            self.card_filter(filters, 'filter_series', 'filter_series', 'Series', series, selected)

    def card_ownership(self, item, base):
        key = str(item)
        quantity = int(item in base) + self.state.get('owned_items', {}).get(key, 0)
        loaned = self.unlock_all_cards and quantity == 0
        return dict(quantity=1 if loaned else quantity,
                    no_sell=int(loaned or item in base or self.state.get('no_sell_items', {}).get(key, 0) > 0))

    def standin_detail(self, spec, rank):
        key = dd_programs.normalized(spec.name)
        key = dd_programs.NAME_ALIASES.get(key, key)
        donor = next(iter(dd_programs.card_index(self).get(key, ())), None)
        if donor is None:
            donor = next(iter(self.reward_roster.get(key, ())), None)
        if donor is not None:
            biography = donor.biography()
            appearances = donor.game_fields()['player_appearances']
        else:
            biography = dict(
                first_name_id=0, last_name_id=0, age=0, height=0, weight=0, bat_hand=0,
                throw_hand=0, ethnicity=0, jersey_number=0, original_jersey_number=0,
                player_icon=0, has_actionshot='false', birthplace=0, anim_follow_through=0,
                anim_batting_style=0, anim_home_run_celeb=0, anim_pitching_style=0,
                anim_homerun_left=0, anim_homerun_right=0, years_pro=0, mlb_service_years=0,
                mlb_service_days=0, i_am_legend='false',
                **{f'anim_{name}': 0 for name in ('walkup', 'take_pitch_strike', 'practice_swing',
                                                  'stride', 'take_pitch', 'miss')},
                **{f'secondary_pos_{name.lower()}': 'false'
                   for name in POSITIONS[1:9] + PITCH_POSITIONS})
            appearances = '|'.join(','.join('0' for _ in range(size))
                                  for size in (3, 4, *(1,) * 30, 194, 1))
        if spec.position in PITCH_POSITIONS:
            position = dict(display_position=spec.position, position=0,
                            role=PITCH_POSITIONS.index(spec.position))
        elif spec.position in POSITIONS:
            position = dict(display_position=spec.position, position=POSITIONS.index(spec.position), role=7)
        elif donor is not None:
            donor_fields = donor.fields()
            position = {name: donor_fields[name] for name in ('display_position', 'position', 'role')
                        if name in donor_fields}
        else:
            position = {}
        first, _, last = spec.name.partition(' ')
        attributes = '|'.join((str(rank), *(('0',) * 28), '0,0,0', *(('0',) * 38), '0'))
        if record := WBC_REWARDS.get(spec.catalogue_uuid):
            attributes = attribute_text(imported_attributes(None, record))
            biography.update(jersey_number=record['jersey_number'], original_jersey_number=record['jersey_number'],
                             bat_hand='RLS'.index(record['bat_hand']), throw_hand='RL'.index(record['throw_hand']))
            for secondary in record['secondary_positions']:
                biography[f'secondary_pos_{secondary.lower()}'] = 'true'
        # The biography reader checks roster_player_id before reading either name.
        return dict(roster_player_id=donor.player_id if donor is not None else 0,
                    first_name=first, last_name=last, name=spec.name, **position,
                    player_attributes=attributes, player_appearances=appearances,
                    player_stats='255', **biography)

    def card_detail(self, response, params):
        item = int(params.get('item_id', 0))
        card = self.cards.get(item)
        if card is None and item in LOCAL_EDITION_ITEMS:
            edition = LOCAL_EDITION_ITEMS[item]
            card = self.make_local_edition(edition)
        if card is None:
            if item in dd_programs.STANDIN_CARDS:
                fields = dd_economy.item_fields(self, item)
                fields.setdefault('series_id', 0)
                fields.update(self.standin_detail(dd_programs.STANDIN_CARDS[item], fields['rank']),
                              ovr=fields['rank'])
                fields.update(self.card_ownership(item, self.base_owned(self.state)))
                fields.update(appearance_names='|'.join(APPEARANCE_NAMES),
                              attribute_names='|'.join(('ovr', *NATIVE_ATTRIBUTES, 'bat_prc_c_field')),
                              stat_names='ENERGY', remaining_time=0)
                node(response, 'player', **fields)
            return
        fields = card.game_fields()
        if card.imported is not None and card.art is None:
            name = f'{card.first} {card.last}' if card.item in LOCAL_EDITION_ITEMS else fields['name']
            fields.update(self.reward_art_fields(name, fields['series'],
                                                 fields['team_short_name'], item))
        fields.setdefault('series_id', 0)
        fields.update(self.card_ownership(card.item, self.base_owned(self.state)))
        fields.update(appearance_names='|'.join(APPEARANCE_NAMES),
                      attribute_names='|'.join(('ovr', *NATIVE_ATTRIBUTES, 'bat_prc_c_field')),
                      stat_names='ENERGY', remaining_time=0)
        node(response, 'player', **fields)

    def reply(self, route, params, *, report=None):
        if self.equipment is not None:
            if route == 'inventory.client':
                return self.equipment.template_reply(params)
            if route == 'inventory.view2':
                return self.equipment.quantity_reply((self.state or {}).get('owned_items', {}))
        response = ET.Element('response')
        showdown = self.state.get('showdown', {}).get('run') if self.state else None
        if route == 'arena_team.check_arena_state':
            self.team_state(response)
        elif route == 'arena_team.create':
            self.create(response, params)
        elif route in dd_economy.ROUTES:
            if not dd_programs.pack_route(self, node, response, route, params):
                dd_economy.reply(self, node, response, route, params)
                dd_programs.decorate_packs(response, route, self.state)
                if route == 'arena.enter' and self.has_team:
                    self.collection_groups(response)
        elif route == 'arena_tutorial.check_y2y':
            node(response, 'y2y_tutorial', complete=1)
        elif route == 'arena_tutorial.get_user_progress':
            tasks = node(response, 'dd_tutorial_tasks', current_step=1, mission_group=0, moment_group=0, moment_set=0)
            node(tasks, 'task', id=1, moment_id=0, reward_item_id=0, complete=1)
        elif route in dd_progression.ROUTES | dd_programs.ROUTES:
            handled = (dd_affinity.reply(self, node, response, route, params)
                       or dd_programs.program_reply(self, node, response, route, params)
                       or dd_progression.reply(self, node, response, route, params))
            if not handled:
                if self.has_team and int(params.get('program_id', 0)) == CPU_PROGRAM_ID and route in (
                        'program.view', 'program.mission_details'):
                    self.cpu_progress_reply(response, route, params)
        elif dd_moments_catalog.scoped(self, route, params):
            dd_moments_catalog.reply(self, node, response, route, params)
        elif route == 'inventory.view_collection' and params.get('filter_type') == 'Equipment':
            dd_equipment.view_team_collection(self, node, response, params)
        elif not self.has_team:
            return None
        elif route in ('arena_team.team_items', 'arena_team.equip'):
            dd_equipment.team_items_reply(self, node, response, params, equip=route == 'arena_team.equip')
        elif route in ('inventory.get_filter', 'inventory.view_collection', 'inventory.search_collection'):
            self.card_inventory(response, params, route)
        elif route == 'inventory.view_item':
            self.card_detail(response, params)
        elif ((route.startswith('raids.') and (route != 'raids.start_node' or 'team_id' in params))
              or dd_showdown.handles(route, params, self.state, showdown)):
            if not dd_showdown.reply(self, response, route, params, node, TEAM_ID, LOCAL_ACCOUNT_ID, report):
                return None
        elif (route.startswith('arena_mini_season.')
              or (route == 'arena_team.view' or route.startswith('arena_squad.')) and dd_mini.scoped(params)):
            if not dd_mini.reply(self, response, route, params, node, TEAM_ID, LOCAL_ACCOUNT_ID):
                return None
        elif route == 'online.universal_profile_stats':
            node(response, 'squad_stats', ovr=sum(self.cards[item].rank for item in ids(self.active_squad())) // 26)
        elif dd_quest.moment_scoped(route, params):
            dd_quest.moment_reply(self, response, route, params, node)
        elif route.startswith('singles_mission.') or route in ('raids.start_node',
                                                              'arena_tutorial.singles_mission.view_situations'):
            if not (dd_programs.moment_reply(self, node, response, route, params, TEAM_ID,
                                             affinity_moments=dd_affinity.MOMENTS)
                    or moment_reply(self, response, route, params, node, TEAM_ID)):
                return None
            if route == 'singles_mission.view_situations' and not params.get('situation_ids'):
                dd_quest.moment_reply(self, response, route, params, node)
        elif route.startswith('arena_quests.') or (route == 'game_option.view' and params.get('game_type') == 'ARENACONQ'):
            if not dd_conquest.reply(self, response, route, params, node, TEAM_ID):
                return None
        elif route.startswith('coachs_run.'):
            if not dd_quest.reply(self, response, route, params, node):
                return None
        elif route == 'arena_squad.content_season_check':
            node(response, 'info', current_szn=1, is_squad_eligible=1)
            node(node(response, 'squads'), 'squad', index=0, name=self.state['team']['name'], is_szn_squad=1)
        elif route in ('arena_team.update_uniform', 'arena_team.update_uniform_id'):
            self.update_uniform(response, params)
        elif route in ('arena_squad.assign_player', 'arena_squad.swap_position', 'arena_squad.swap_player'):
            self.edit(route, params)
            self.lineup(response)
        elif route in ('arena_squad.view_lineup', 'arena_squad.generate_lineup', 'arena_squad.view_inventory'):
            if route == 'arena_squad.view_lineup' and 'coachs_run_id' in params:
                dd_quest.note_squad_selection(self, params)
            self.lineup(response)
        elif route == 'arena_team.view':
            field_battle = (dd_conquest.local.active_battle(self.state)
                            or self.state.get('conquest_field', {}).get('pending') or {})
            pending = (self.state.get('moment', {}).get('pending') or self.state.get('conquest', {}).get('pending')
                       or field_battle or (showdown and showdown['pending']))
            opponent = field_battle.get('club', MOMENT_OPPONENT)
            local_battle = dd_showdown.local.active_battle(self.state)
            if local_battle and str(params.get('team_id')) == str(local_battle.club):
                pending, opponent = True, local_battle.club
            club = (opponent if pending and 'player_id' not in params
                    and str(params.get('team_id')) == str(opponent) and opponent in self.clubs else None)
            team_equipment = None
            if (club is None and str(params.get('squad_type', 0)) == '0'
                    # The PS5 sends tournament_team in a normal game against the CPU too: only a real ID counts.
                    and all(str(params.get(key)).lower() in ('none', '', '0', '-1', 'false')
                            for key in ('custom_team_id', 'tournament_team', 'raid_team_id', 'event_id'))
                    and str(params.get('player_id', LOCAL_ACCOUNT_ID)) == str(LOCAL_ACCOUNT_ID)
                    and all(str(params.get(key, TEAM_ID)) == str(TEAM_ID) for key in ('team_id', 'arena_team_id'))):
                team_equipment = dd_equipment.equipped_team_items(self.state, dd_equipment.owned_team_slots(self))
            self.view_team(response, club, team_equipment=team_equipment)
        elif route == 'arena_team.view_cpu_teams':
            self.view_cpu_teams(response)
        elif route == 'arena_team.view_by_team':
            club = int(params.get('team_id', 0))
            if club not in self.clubs:
                raise DDRequestError('Unknown CPU club.')
            if not (dd_programs.all_time_opponent(self, response, club)
                    or dd_showdown.derby.boss_roster(self, response, club)
                    or dd_quest.boss_roster(self, response, club)):
                self.view_team(response, club)
        elif route == 'arena_squad.get_loading_screen':
            self.cpu_loading_screen(response, params)
        elif route == 'arena_game.summary':
            self.cpu_summary(response, params.get('uuid'))
        elif route == 'collection.view_groups':
            self.collection_groups(response)
        elif route in ('collection.view_collections', 'collection.view',
                       'collection.view_collect_all', 'collection.advance', 'collection.view_live_series'):
            if not dd_exchanges.collection_reply(self, node, response, route, params):
                self.starter_collection(response, route, params)
        elif route in ('mission.view_groups', 'mission.view_group', 'mission.view_exchange', 'mission.advance'):
            if not dd_exchanges.exchange_reply(self, node, response, route, params):
                return None
        elif route in ('mlb_game.view_post_game', 'mlb_game.view_post_game2'):
            self.cpu_progress_reply(response, route, params)
        elif route == 'game_option.view' and params.get('game_type') in (
                'ARENA', 'ARENAMINIS', 'ARENAMINIS9', dd_quest.GAME_OPTIONS_TYPE):
            skill, innings = 'Rookie', 1
            if params.get('game_type') == dd_quest.GAME_OPTIONS_TYPE:
                skill, innings = dd_quest.game_options(self, params)
            elif params.get('game_type') in ('ARENAMINIS', 'ARENAMINIS9'):
                skill, innings = dd_mini.game_options(self, params)
            node(response, 'game_options', innings=innings, hitting_difficulty=skill, pitching_difficulty=skill,
                 guess_pitch='Off', quick_counts='Off', strike_zone='On', hot_zones='Off', balks='Off',
                 umpire_accuracy='Perfect', umpire_close_plays='Perfect', ejections='Off', injuries='Off',
                 presentation_mode='Fast Play', extra_innings_runner='On')
        elif route == 'game_player.create_game_and_join_server_cpu':
            number = self.state.get('cpu_sequence', 0) + 1
            self.save(dict(self.state, cpu_sequence=number, pending_cpu=dict(id=number, setup=params)))
            node(response, 'game', id=number)
        elif route == 'arena_squad.filter_inventory':
            self.inventory(response, params)
        else:
            return None
        if route.removeprefix('arena_tutorial.') == 'singles_mission.view_situations' and not params.get('situation_ids'):
            dd_programs.append_situations(self, node, response)
            dd_moments_catalog.append_situations(self, response, node)
        return ET.tostring(response, encoding='unicode')
