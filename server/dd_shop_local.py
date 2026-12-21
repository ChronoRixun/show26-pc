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
LOCAL_EDITION_ITEMS = {edition.item: edition for edition in LOCAL_EDITIONS.values()}
