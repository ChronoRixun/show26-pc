"""Original local Conquest maps for the stock hex grid."""

from dataclasses import dataclass

from dd_conquest_field import ROW_BASES, MINE
from dd_programs import BALLIN, SHOW, Reward, stubs, xp


MAP_NAMES = (
    'First Pitch Park', 'Turnstile Trial', 'Double Switch', 'Harvest Homestand',
    'Service Road', 'County Fair', 'Midnight Matinee', 'Broken Bat District',
    'Fog Bank', 'September Chase', 'Orchard Loop', 'Crosstown Shuttle',
    'Signal Hill', 'Saltwater Reach', 'Prospect Row', 'Deadline Express',
    'Copper Cup', 'Tryout Grounds', 'Summer Invitational', 'Leash League',
    'Long Weekend', 'Family Bleachers', 'Orbital Circuit', 'Memorial Mile',
    'Grandstand Heritage', 'Garden District', 'Painted Walls', 'Home Plate Picnic',
    'Skyline Steps', 'Highland Junction', 'Number Nine', 'Rain Delay',
    'Shell Game', 'Pacific Switchbacks', 'Prairie Junction', 'Atlantic Causeway',
    'Continental Relay',
)
REPEATABLE = {3, 5, 6, 9, 17, 33, 34, 35, 36}


@dataclass(frozen=True)
class Goal:
    key: str
    target: int
    description: str
    rewards: tuple[Reward, ...]
    repeatable: bool = False


@dataclass(frozen=True)
class Board:
    id: int
    name: str
    coords: dict
    strongholds: dict
    start: int
    fans: int
    goals: tuple[Goal, ...]


def make_board(index, name):
    # The fixed canvas contains staggered rows. Vary the origin, height,
    # width and taper while keeping neighboring rows connected.
    offset = index % 4
    height = 4 + (index // 4) % 5
    left = 3 + index % 7
    width = 8 + (index * 5) % 9
    coords = {}
    for row in range(offset, offset + height):
        step = row - offset
        growth = (step * (1 + index % 3)) % 4
        begin = left + (step + index) % 3 - 1
        span = width + growth - int(step in (0, height - 1))
        coords.update((ROW_BASES[row] + col, (row, col)) for col in range(begin, begin + span))

    centre = offset + height // 2, left + width // 2
    start = min(coords, key=lambda tile: sum(abs(a - b) for a, b in zip(coords[tile], centre)))
    strongholds = {start: MINE}
    clubs = 2 + index % 7
    for slot in range(clubs):
        def spacing(tile):
            row, col = coords[tile]
            return min((row - coords[held][0]) ** 2 + (col - coords[held][1]) ** 2 for held in strongholds)

        tile = max((tile for tile in coords if tile not in strongholds), key=spacing)
        strongholds[tile] = (index * 7 + slot * 11) % 30

    fans = 13 + index % 12
    target = 12 + index % 12
    goals = [
        Goal('territories', target, f'Control {target} territories.', (stubs(75 + 25 * (index % 4)),)),
        Goal('enemy', 1, 'Capture an opponent stronghold.', (SHOW,)),
        Goal('fans', fans + 10, f'Control {fans + 10} million fans.', (xp(250 + 50 * (index % 5)),)),
    ]
    if index == 1 or index % 4 == 3:
        goals.append(Goal('stolen', 2, 'Steal two million fans from opposing strongholds.', (SHOW,)))
    if index == 2 or index % 6 == 4:
        goals.append(Goal('early', 1, 'Capture a stronghold by the end of Turn 4.', (xp(350),)))
    if clubs > 2:
        goals.append(Goal('enemy', clubs, 'Capture every opponent stronghold.', (BALLIN,)))
    goals.append(Goal('territories', len(coords), 'Control every territory on the board.', (SHOW, xp(600))))
    if index in REPEATABLE:
        goals.append(Goal('territories', len(coords), 'Clear the board (repeatable).',
                          (BALLIN,), repeatable=True))
    return Board(33000 + index * 10, f'{name} (Local)', coords, strongholds, start, fans, tuple(goals))


BOARDS = {board.id: board for board in (make_board(index, name) for index, name in enumerate(MAP_NAMES))}
