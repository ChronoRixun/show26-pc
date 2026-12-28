"""Local shop cosmetics and pack contents for the November and December reference shelves."""

from dataclasses import dataclass

TURKEY, TOPPS_BATS, PIT_CITY, TEX_CITY, CITY_CHOICE, HOLIDAY = range(510032, 510038)
TURNER_UUID = '605f2fb785790ebee42abf95949dcca3'
# Stable UUID for the local edition so installing the optional catalogue cannot change an owned card.
LOCAL_TURNER_UUID = 'c008146b2b005369990ada0fbb90e474'
LOCAL_TURNER_ITEM = 0x4008146B  # Imported-card item ID derived from the local UUID.
LOCAL_TURNER_ROSTER_ITEM = 115887
LOCAL_TURNER = dict(
    uuid=LOCAL_TURNER_UUID, name='Local Trea Turner', series='Milestone', series_id=10022,
    series_year=2025, set_name='CORE', rarity='Red Diamond', ovr=99, team='Phillies',
    team_short_name='PHI', display_position='SS', secondary_positions=('2B', 'CF'),
    contact_left=125, contact_right=125, power_left=100, power_right=100, batting_clutch=123,
    speed=99, base_stealing=99, baserunning_aggression=99,
)
LOCAL_TURKEY_DESCRIPTION = '99 OVR Local Trea Turner (Milestone) plus a local autumn bat skin, icon and banner.'
# December 2026 Holiday Bundle (PS5 recording 2026-12-20). The public card list carries the
# Milestone card; without the optional card import a local edition with the same ratings stands in.
ACUNA_UUID = '1a18ac753846ab290b1631297e2c44d7'
LOCAL_ACUNA_UUID = 'f07f9b5541dd59f6a3aab9a40a1b0ebd'
LOCAL_ACUNA_ITEM = 0x707F9B55  # Imported-card item ID derived from the local UUID.
LOCAL_ACUNA_ROSTER_ITEM = 116644
LOCAL_ACUNA = dict(
    uuid=LOCAL_ACUNA_UUID, name='Local Ronald Acuna Jr.', series='Milestone', series_id=10022,
    series_year=2023, set_name='CORE', rarity='Red Diamond', ovr=99, team='Braves',
    team_short_name='ATL', display_position='RF', secondary_positions=(),
    contact_left=117, contact_right=125, power_left=106, power_right=107, plate_vision=111,
    plate_discipline=96, batting_clutch=117, bunting_ability=35, drag_bunting_ability=25,
    hitting_durability=97, fielding_ability=80, arm_strength=99, arm_accuracy=99, speed=91,
    base_stealing=99, baserunning_aggression=99, reaction_left=83, reaction_right=83,
    reaction_forward=80, reaction_back=90,
)
HOLIDAY_DESCRIPTION = 'Contains Milestone Ronald Acuna Jr. plus holiday-themed bat-skin items and unlockable items.'
LOCAL_HOLIDAY_DESCRIPTION = ('Contains 99 OVR Local Ronald Acuna Jr. (Milestone) plus holiday-themed '
                             'bat-skin items and unlockable items.')
WITT_UUID = 'd65d49940d286531a8dc19b84a93581d'
RANDY_UUID = '902c6d7bcbf36b07cf43562eb3d62a2b'

ITEMS = {}
PRESENTATION = {}


def cosmetic(identifier, name, kind, art='', *, grade=4, **presentation):
    ITEMS[identifier] = (name, kind, grade, art, 0, 'DD')
    PRESENTATION[identifier] = presentation
    return identifier


def bat(identifier, name, art):
    return cosmetic(identifier, name, 2, art, slot_type_id=0)


def icon(identifier, name, art):
    return cosmetic(identifier, name, 7, texture_name_lg=art, sub_category_id=10005)


def banner(identifier, name, art, *, grade=4):
    return cosmetic(identifier, name, 7, grade=grade, texture_name_sm=art, sub_category_id=10006)


def uniform_fields(art, club, kit):
    return dict(sub_category_id=10007, sub_texture_name=art, unlock_id=club, unlock_id2=kit,
                description='Equip this uniform in Diamond Dynasty.')


TURKEY_ITEMS = (
    bat(541020, 'Local Autumn Bat Skin', 'BATSKIN_THANKSGIVING'),
    icon(541021, 'Local Autumn Icon', 'ICON_THANKSGIVING_LG'),
    banner(541022, 'Local Autumn Banner', 'PROFILEBANNER_THANKSGIVING_SM'),
)
HOLIDAY_ITEMS = (
    bat(541075, 'Happy Holidays!', 'BATSKIN_HAPPYHOLIDAYS'),
    bat(541076, 'Holiday Sweater', 'BATSKIN_CHRISTMASSWEATER'),
    bat(541077, 'Happy New Year!', 'BATSKIN_HAPPYNEWYEAR'),
    icon(541078, 'Ho-Ho-Home Plate Icon', 'ICON_COACH_CATCHER_LG'),
    icon(541079, 'Snowman Icon', 'ICON_SNOWMAN_LG'),
    icon(541080, 'Coach Caught Stealing Icon', 'ICON_COACH_COOKIES_LG'),
    banner(541081, 'Holiday Sweater Banner', 'PROFILEBANNER_HOLIDAYSWEATER_SM', grade=3),
    banner(541082, 'Winter Wonderland Banner', 'PROFILEBANNER_WINTER_SM', grade=3),
)
TOPPS_CHOICES = (
    bat(541023, 'Local Topps Classic Bat Skin', 'BATSKIN_TOPPS'),
    bat(541024, 'Local Topps Anniversary Bat Skin', 'BATSKIN_TOPPS75TH'),
    bat(541025, 'Local Topps Hardwood Bat Skin', 'BATSKIN_VINTAGEWOOD'),
)
BATSKIN_CHOICES = (
    541006, 541007,
    bat(541026, 'Local Flame Bat Skin', 'BATSKIN_FLAMES'),
    bat(541027, 'Local Gear Bat Skin', 'BATSKIN_GEARS'),
    bat(541028, 'Local Honeycomb Bat Skin', 'BATSKIN_HONEYCOMB'),
    bat(541029, 'Local Galaxy Bat Skin', 'BATSKIN_GALAXY'),
)
AUDIO_CALLS = (
    cosmetic(541032, 'Local Home Run Call', 7, 'UNLOCKABLE_HOMERUN', grade=3, sub_category_id=10002),
    cosmetic(541033, 'Local No Doubt Home Run Call', 7, 'UNLOCKABLE_NODOUBT', grade=3, sub_category_id=10003),
    cosmetic(541034, 'Local Diamond Home Run Call', 7, 'UNLOCKABLE_HOMERUN', sub_category_id=10002),
)
AUDIO_SOUNDS = (
    cosmetic(541030, 'Local Stadium Chime', 7, 'UNLOCKABLE_STADIUMSOUNDS', grade=3, sub_category_id=10001),
    cosmetic(541031, 'Local Stadium Horn', 7, 'UNLOCKABLE_STADIUMSOUNDS', grade=3, sub_category_id=10001),
)

CITY_TEAMS = (
    ('BAL', 'Baltimore Orioles', 0, 1643), ('KC', 'Kansas City Royals', 8, 1637),
    ('SD', 'San Diego Padres', 28, 1667), ('ATL', 'Atlanta Braves', 15, 1604),
    ('CIN', 'Cincinnati Reds', 21, 1619), ('MIL', 'Milwaukee Brewers', 22, 1649),
    ('PIT', 'Pittsburgh Pirates', 23, 1664), ('TEX', 'Texas Rangers', 14, 1682),
)


def city_set(first, club, name, club_id, kit):
    label = f'{name} 2026 City Connect'
    art = f'UNI_{club}-CC2H'
    return (
        cosmetic(first, f'{label} Uniform', 7, art, **uniform_fields(art, club_id, kit)),
        bat(first + 1, f'{label} Bat Skin', f'BATSKIN_CITYCONNECT{club}2026'),
        icon(first + 2, f'{label} Icon', f'ICON_{club}_CITYCONNECT26_LG'),
        banner(first + 3, f'{label} Banner', f'PROFILEBANNER_{club}_CITYCONNECT26_SM'),
    )


CITY_SETS = {team[0]: city_set(541040 + index * 4, *team) for index, team in enumerate(CITY_TEAMS)}
CITY_ROUNDS = tuple(zip(*(CITY_SETS[team[0]] for team in CITY_TEAMS[:6]), strict=True))
SHOW_ASSORTMENT = (
    cosmetic(541072, 'Local New York Mets Alternate Home Uniform', 7, 'UNI_NYM-ALTH', grade=2,
             **uniform_fields('UNI_NYM-ALTH', 17, 172)),
    cosmetic(541073, 'Local Stadium Clap', 7, 'UNLOCKABLE_STADIUMSOUNDS', grade=2, sub_category_id=10001),
    cosmetic(541074, 'Local Checkered Bat Skin', 2, 'BATSKIN_CHECKEREDFLAG', grade=2, slot_type_id=0),
)


@dataclass(frozen=True)
class LocalEdition:
    roster_item: int
    record: dict
    description: str

    @property
    def item(self):
        return 0x40000000 | (int(self.record['uuid'][:8], 16) & 0x3fffffff)


# Catalogue UUID of a shop reward -> the local edition offered when the optional import lacks it.
LOCAL_EDITIONS = {
    TURNER_UUID: LocalEdition(LOCAL_TURNER_ROSTER_ITEM, LOCAL_TURNER, LOCAL_TURKEY_DESCRIPTION),
    ACUNA_UUID: LocalEdition(LOCAL_ACUNA_ROSTER_ITEM, LOCAL_ACUNA, LOCAL_HOLIDAY_DESCRIPTION),
}


# Supported ratings from the public 2026 WBC list. Only players with LE90 identities
# get playable local editions. Other rows supply the display-only reward details.
WBC_REWARDS = {}


def wbc_reward(uuid, name, ovr, position, secondary, team, abbreviation, number, bats, throws,
               *, roster_item=None, local_uuid=None, repertoire=(), **ratings):
    record = dict(uuid=uuid, name=name, ovr=ovr, display_position=position, secondary_positions=secondary,
                  team=team, team_short_name=abbreviation, jersey_number=number, bat_hand=bats, throw_hand=throws,
                  series='World Baseball Classic', series_id=10028, series_year=2026, set_name='CORE',
                  rarity='Red Diamond' if ovr == 99 else 'Diamond', **ratings)
    if repertoire:
        record['pitches'] = dict(pitches=[dict(name=pitch, control=c, velocity=v, movement=m, usage=u)
                                          for pitch, c, v, m, u in repertoire])
    WBC_REWARDS[uuid] = record
    if roster_item:
        LOCAL_EDITIONS[uuid] = LocalEdition(roster_item, dict(record, uuid=local_uuid),
                                           f'{ovr} OVR {name} (World Baseball Classic, local edition)')


wbc_reward('d99f788d6e97683e14f0841b485198ef', 'Alex Bregman', 88, '3B', ('2B', 'SS'),
           'Cubs', 'CHC', '2', 'R', 'R',
           roster_item=115983, local_uuid='2374780aded555f3b1c502a4d5994424',
           contact_left=109, contact_right=80, power_left=65, power_right=80, batting_clutch=80,
           bunting_ability=35, drag_bunting_ability=25, plate_vision=93, plate_discipline=73,
           hitting_durability=84, fielding_durability=0, speed=40, baserunning_ability=0, baserunning_aggression=4,
           arm_strength=61, arm_accuracy=66, fielding_ability=79, blocking=0, stamina=0, pitching_clutch=0,
           hr_per_bf=0, bb_per_bf=0, pitch_control=0, pitch_velocity=0, pitch_movement=10, base_stealing=3,
           reaction_left=51, reaction_right=75, reaction_forward=99, reaction_back=61, pop_time=0,
           hits_per_bf_left=0, hits_per_bf_right=0, k_per_bf_left=0, k_per_bf_right=0)
wbc_reward('55e414e982fc946ee955eb3fd7e318a2', 'Bobby Witt Jr.', 85, 'SS', (),
           'Royals', 'KC', '7', 'R', 'R',
           roster_item=118935, local_uuid='15f167fbeb1755dd9f638db4ad09cafa',
           contact_left=97, contact_right=78, power_left=32, power_right=62, batting_clutch=90, bunting_ability=35,
           drag_bunting_ability=25, plate_vision=74, plate_discipline=53, hitting_durability=97,
           fielding_durability=0, speed=95, baserunning_ability=0, baserunning_aggression=83, arm_strength=70,
           arm_accuracy=78, fielding_ability=95, blocking=0, stamina=0, pitching_clutch=0, hr_per_bf=0,
           bb_per_bf=0, pitch_control=10, pitch_velocity=0, pitch_movement=10, base_stealing=73, reaction_left=50,
           reaction_right=90, reaction_forward=90, reaction_back=81, pop_time=0, hits_per_bf_left=0,
           hits_per_bf_right=0, k_per_bf_left=0, k_per_bf_right=0)
wbc_reward('587d2fd1656db8af3d2ff70f22d8b737', 'Cal Raleigh', 85, 'C', (),
           'Mariners', 'SEA', '29', 'S', 'R',
           roster_item=118526, local_uuid='25dbf5e274c7560ea0a9b0d75bc7d725',
           contact_left=74, contact_right=57, power_left=100, power_right=100, batting_clutch=60,
           bunting_ability=35, drag_bunting_ability=25, plate_vision=48, plate_discipline=94,
           hitting_durability=98, fielding_durability=0, speed=33, baserunning_ability=0,
           baserunning_aggression=36, arm_strength=68, arm_accuracy=65, fielding_ability=76, blocking=53,
           stamina=0, pitching_clutch=0, hr_per_bf=0, bb_per_bf=0, pitch_control=10, pitch_velocity=0,
           pitch_movement=10, base_stealing=42, reaction_left=0, reaction_right=0, reaction_forward=0,
           reaction_back=0, pop_time=60, hits_per_bf_left=0, hits_per_bf_right=0, k_per_bf_left=0,
           k_per_bf_right=0)
wbc_reward('e7a9bb268dcbb64765240325fd5dd220', 'Eddie Rosario', 99, 'LF', ('RF',),
           'Free Agents', 'FA', '17', 'L', 'R',
           roster_item=115365, local_uuid='b6a2b923ba5c5a008e359c46b623f5f1',
           contact_left=120, contact_right=117, power_left=103, power_right=119, batting_clutch=117,
           bunting_ability=35, drag_bunting_ability=25, plate_vision=109, plate_discipline=78,
           hitting_durability=78, fielding_durability=0, speed=74, baserunning_ability=0,
           baserunning_aggression=62, arm_strength=93, arm_accuracy=79, fielding_ability=82, blocking=0, stamina=0,
           pitching_clutch=0, hr_per_bf=0, bb_per_bf=0, pitch_control=0, pitch_velocity=0, pitch_movement=10,
           base_stealing=41, reaction_left=83, reaction_right=87, reaction_forward=85, reaction_back=80,
           pop_time=0, hits_per_bf_left=0, hits_per_bf_right=0, k_per_bf_left=0, k_per_bf_right=0)
wbc_reward('5ecadf2bba8bf9c2f4787dd9f7287f98', 'Hyun-Jin Ryu', 86, 'SP', (),
           'Free Agents', 'FA', '99', 'R', 'L',
           repertoire=(
               ('4-Seam Fastball', 0, 54, 91, 27),
               ('Circle Change', 0, 36, 64, 27),
               ('Cutter', 0, 49, 80, 19),
               ('Sinker', 0, 69, 87, 14),
               ('Curveball', 0, 34, 85, 13),
           ),
           contact_left=28, contact_right=28, power_left=14, power_right=14, batting_clutch=27, bunting_ability=99,
           drag_bunting_ability=25, plate_vision=15, plate_discipline=36, hitting_durability=0,
           fielding_durability=48, speed=21, baserunning_ability=0, baserunning_aggression=0, arm_strength=68,
           arm_accuracy=52, fielding_ability=48, blocking=0, stamina=91, pitching_clutch=78, hr_per_bf=78,
           bb_per_bf=98, pitch_control=0, pitch_velocity=69, pitch_movement=91, base_stealing=0, reaction_left=34,
           reaction_right=34, reaction_forward=34, reaction_back=34, pop_time=0, hits_per_bf_left=71,
           hits_per_bf_right=77, k_per_bf_left=67, k_per_bf_right=72)
wbc_reward('7e76f38ef80d28ca1ba555a4e4a9e737', 'Johan Camargo', 99, '1B', ('2B', '3B', 'SS'),
           'Free Agents', 'FA', '7', 'S', 'R',
           contact_left=116, contact_right=117, power_left=117, power_right=105, batting_clutch=125,
           bunting_ability=35, drag_bunting_ability=25, plate_vision=108, plate_discipline=109,
           hitting_durability=91, fielding_durability=0, speed=35, baserunning_ability=0, baserunning_aggression=9,
           arm_strength=95, arm_accuracy=88, fielding_ability=89, blocking=0, stamina=0, pitching_clutch=0,
           hr_per_bf=0, bb_per_bf=0, pitch_control=0, pitch_velocity=0, pitch_movement=10, base_stealing=9,
           reaction_left=86, reaction_right=73, reaction_forward=88, reaction_back=70, pop_time=0,
           hits_per_bf_left=0, hits_per_bf_right=0, k_per_bf_left=0, k_per_bf_right=0)
wbc_reward('14d53a6a98eb88ca19021ce8372772b8', 'Kensuke Kondoh', 99, 'RF', ('C', '1B', '3B', 'LF', 'CF'),
           'Free Agents', 'FA', '8', 'L', 'R',
           contact_left=125, contact_right=125, power_left=98, power_right=104, batting_clutch=125,
           bunting_ability=35, drag_bunting_ability=25, plate_vision=116, plate_discipline=125,
           hitting_durability=92, fielding_durability=0, speed=79, baserunning_ability=0,
           baserunning_aggression=24, arm_strength=84, arm_accuracy=76, fielding_ability=82, blocking=80,
           stamina=0, pitching_clutch=0, hr_per_bf=0, bb_per_bf=0, pitch_control=0, pitch_velocity=0,
           pitch_movement=10, base_stealing=34, reaction_left=76, reaction_right=78, reaction_forward=77,
           reaction_back=83, pop_time=80, hits_per_bf_left=0, hits_per_bf_right=0, k_per_bf_left=0,
           k_per_bf_right=0)
wbc_reward('2acaf110f3e9e69290866b30f2a36b9b', 'Ondrej Satoria', 99, 'SP', (),
           'Free Agents', 'FA', '35', 'R', 'R',
           repertoire=(
               ('Circle Change', 99, 96, 99, 63),
               ('Sinker', 99, 4, 99, 18),
               ('Curveball', 99, 0, 96, 12),
               ('4-Seam Fastball', 99, 0, 95, 7),
           ),
           contact_left=93, contact_right=2, power_left=28, power_right=13, batting_clutch=5, bunting_ability=53,
           drag_bunting_ability=44, plate_vision=99, plate_discipline=25, hitting_durability=0,
           fielding_durability=54, speed=79, baserunning_ability=0, baserunning_aggression=0, arm_strength=54,
           arm_accuracy=34, fielding_ability=99, blocking=49, stamina=102, pitching_clutch=125, hr_per_bf=99,
           bb_per_bf=125, pitch_control=99, pitch_velocity=4, pitch_movement=99, base_stealing=50,
           reaction_left=14, reaction_right=2, reaction_forward=89, reaction_back=67, pop_time=96,
           hits_per_bf_left=125, hits_per_bf_right=125, k_per_bf_left=112, k_per_bf_right=117)
wbc_reward('5f0def85c14084ee97ae101126bbea03', 'Raidel Martinez', 99, 'CP', (),
           'Free Agents', 'FA', '92', 'L', 'R',
           repertoire=(
               ('4-Seam Fastball', 99, 96, 99, 42),
               ('Cutter', 99, 60, 99, 28),
               ('Splitter', 99, 82, 99, 24),
               ('Slider', 99, 73, 87, 6),
           ),
           contact_left=0, contact_right=0, power_left=0, power_right=0, batting_clutch=0, bunting_ability=0,
           drag_bunting_ability=0, plate_vision=0, plate_discipline=0, hitting_durability=0, fielding_durability=0,
           speed=25, baserunning_ability=0, baserunning_aggression=0, arm_strength=50, arm_accuracy=53,
           fielding_ability=52, blocking=0, stamina=25, pitching_clutch=119, hr_per_bf=87, bb_per_bf=104,
           pitch_control=99, pitch_velocity=96, pitch_movement=99, base_stealing=0, reaction_left=50,
           reaction_right=50, reaction_forward=50, reaction_back=50, pop_time=0, hits_per_bf_left=120,
           hits_per_bf_right=124, k_per_bf_left=91, k_per_bf_right=102)
wbc_reward('cb1e1c41d928f8b94ace078fce9442b4', 'Teruaki Sato', 99, '3B', ('1B', 'LF', 'RF'),
           'Free Agents', 'FA', '7', 'L', 'R',
           contact_left=103, contact_right=112, power_left=116, power_right=120, batting_clutch=115,
           bunting_ability=35, drag_bunting_ability=25, plate_vision=100, plate_discipline=79,
           hitting_durability=90, fielding_durability=0, speed=70, baserunning_ability=0,
           baserunning_aggression=36, arm_strength=87, arm_accuracy=89, fielding_ability=85, blocking=0, stamina=0,
           pitching_clutch=0, hr_per_bf=0, bb_per_bf=0, pitch_control=0, pitch_velocity=0, pitch_movement=0,
           base_stealing=30, reaction_left=89, reaction_right=86, reaction_forward=88, reaction_back=85,
           pop_time=0, hits_per_bf_left=0, hits_per_bf_right=0, k_per_bf_left=0, k_per_bf_right=0)
wbc_reward('4e4e9946713a75b7b5f2fd9946a6365a', 'Vance Worley', 99, 'SP', (),
           'Free Agents', 'FA', '49', 'R', 'R',
           repertoire=(
               ('4-Seam Fastball', 99, 59, 99, 42),
               ('Slider', 99, 66, 91, 20),
               ('Sinker', 99, 75, 89, 18),
               ('Cutter', 99, 65, 87, 11),
               ('Circle Change', 99, 22, 85, 9),
           ),
           contact_left=8, contact_right=5, power_left=4, power_right=2, batting_clutch=3, bunting_ability=68,
           drag_bunting_ability=25, plate_vision=11, plate_discipline=7, hitting_durability=0,
           fielding_durability=67, speed=34, baserunning_ability=0, baserunning_aggression=2, arm_strength=61,
           arm_accuracy=44, fielding_ability=42, blocking=0, stamina=105, pitching_clutch=125, hr_per_bf=85,
           bb_per_bf=114, pitch_control=99, pitch_velocity=75, pitch_movement=99, base_stealing=3,
           reaction_left=38, reaction_right=38, reaction_forward=38, reaction_back=38, pop_time=0,
           hits_per_bf_left=125, hits_per_bf_right=108, k_per_bf_left=113, k_per_bf_right=105)

LOCAL_EDITION_ITEMS = {edition.item: edition for edition in LOCAL_EDITIONS.values()}
