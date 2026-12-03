"""Recording J's menu groups and an original set of local baseball drills."""

from dd_affinity import CLUBS, DIVISION_KEYS


# Rows list club, opponent, drill, and optional featured player. An empty player
# selects a suitable player from the club roster for a player drill.
def rows(*entries):
    return tuple(tuple(entry.split('|')) for entry in entries)


def player_set(name, *entries):
    return f'{name} Program', tuple(
        (*entry.split('|'), name) for entry in entries
    )


def series(club, opponent):
    return ((club, opponent, 'rally'), (opponent, club, 'bridge'), (club, opponent, 'comeback'))


def all_time():
    # Each major-league club, six division representatives, and three finals.
    return tuple((CLUBS[(index + 5) % 30].abbreviation, club.abbreviation, 'comeback')
                 for index, club in enumerate(CLUBS)) + rows(
        'NYM|NYY|series', 'CHC|CLE|series', 'LAD|SEA|series',
        'BOS|ATL|series', 'DET|STL|series', 'TEX|SF|series',
        'LAD|BAL|final', 'NYY|PIT|final', 'SEA|ATL|final',
    )


THEMED = (
    ('All-Time Teams Extreme', rows(
        'ATL|NYM|clamp|Greg Maddux', 'PHI|ATL|cycle|Chase Utley',
        'MIN|CWS|cycle|Joe Mauer', 'TEX|HOU|clamp|Nolan Ryan',
        'NYY|BOS|blast|Lou Gehrig', 'ATL|PHI|blast|Hank Aaron',
    )),
    ('All-Time Teams', all_time()),
    ('2026 Finest 3', rows(
        'CIN|PIT|steal|Elly De La Cruz', 'BOS|NYY|gap|Roman Anthony',
        'WSH|MIA|blast|James Wood', 'MIL|CHC|reach|Brice Turang', 'CLE|DET|clamp|Parker Messick',
    )),
    ('2026 Finest 2', rows(
        'ARI|SD|drive|Jake McCarthy', 'MIA|NYM|contact|Otto Lopez',
        'ATL|PHI|gap|Drake Baldwin', 'SF|LAD|drive|Rafael Devers',
        'LAD|SD|bridge|Yoshinobu Yamamoto',
    )),
    ('2026 Finest 1', rows(
        'CHC|MIL|contact|Nico Hoerner', 'AZ|COL|steal|Corbin Carroll',
        'DET|KC|power|Riley Greene', 'SEA|HOU|gap|Cal Raleigh', 'PIT|STL|strike|Paul Skenes',
    )),
    ('2026 World Series', rows(
        'MIL|NYY|rally', 'MIL|NYY|drive|William Contreras', 'NYY|MIL|blast|Aaron Judge',
    )),
    ('Spooky', rows(
        'HOU|SEA|escape|J.R. Richard', 'STL|CIN|blast|Mark McGwire',
        'CHC|MIL|power|Sammy Sosa', 'CLE|MIN|clamp|Andrew Miller', 'COL|ARI|surge',
    )),
    ('Guardians vs. Rays', series('CLE', 'TB')),
    ('Dodgers vs. Brewers', series('LAD', 'MIL')),
    ('Padres vs. Brewers', series('SD', 'MIL')),
    ('Braves vs. Dodgers', series('ATL', 'LAD')),
    ('Yankees vs. Rays', series('NYY', 'TB')),
    ('Retro Division Series', rows(
        'BAL|NYY|power|Cal Ripken Jr.', 'STL|LAD|contact|Albert Pujols', 'BOS|CLE|bridge|Pedro Martínez',
    )),
    ('Phillies vs. Braves', series('PHI', 'ATL')),
    ('White Sox vs. Guardians', series('CWS', 'CLE')),
    ('Cubs vs. Padres', rows(
        'SD|CHC|gap|Fernando Tatis Jr.', 'SD|CHC|escape|Joe Musgrove', 'SD|CHC|drive|Gavin Sheets',
    )),
    ('Red Sox vs. Yankees', series('BOS', 'NYY')),
    ('White Sox vs. Astros', series('CWS', 'HOU')),
    ('Retro World Series', rows(
        'LAD|NYY|gap|Freddie Freeman', 'HOU|PHI|power|George Springer', 'TEX|ARI|drive|Corey Seager',
        'BAL|CIN|contact|Brooks Robinson', 'LAD|TOR|clamp|Yoshinobu Yamamoto',
        'ATL|CLE|bridge|Tom Glavine', 'STL|TEX|blast|Albert Pujols',
        'STL|DET|strike|Bob Gibson', 'BOS|STL|drive|David Ortiz', 'PIT|NYY|reach|Bill Mazeroski',
    )),
    ('Retro Championship Series', rows(
        'NYY|BOS|bridge|Andy Pettitte', 'SEA|NYY|gap|Edgar Martínez', 'ATL|LAD|rally',
    )),
    ('MLBx', rows('TB|BOS|contact|Ben Zobrist', 'KC|MIN|steal|Bobby Witt Jr.', 'LAA|HOU|surge')),
    ('Moonshot', rows(
        'SEA|TEX|blast|Ken Griffey Jr.', 'LAA|OAK|power|Mike Trout',
        'OAK|HOU|blast|Mark McGwire', 'LAD|COL|surge',
    )),
    ('Retro Wild Card', rows(
        'TOR|BAL|drive|Edwin Encarnación', 'SF|NYM|escape|Madison Bumgarner', 'STL|LAD|rally',
    )),
    ('Roberto Clemente Day', rows(
        'PIT|CHC|drive|Roberto Clemente', 'PIT|CIN|reach|Roberto Clemente',
    )),
    ('Subway Series', rows(
        'NYY|NYM|power|Aaron Judge', 'NYM|NYY|gap|Francisco Lindor', 'NYY|NYM|bridge|Cam Schlittler',
    )),
    ('Pipeline', rows(
        'SEA|TEX|contact|Colt Emerson', 'BOS|NYY|gap|Franklin Arias',
        'WSH|ATL|reach|Eli Willits', 'OAK|LAA|power|Leo De Vries', 'MIL|PIT|steal|Jesús Made',
    )),
    ('MLB at Field of Dreams Recap', rows(
        'MIN|PHI|gap|Luke Keaschall', 'PHI|MIN|drive|Brandon Marsh', 'PHI|MIN|escape|Jhoan Duran',
    )),
    ('MLB at Field of Dreams', rows(
        'CWS|NYY|contact|Harold Baines', 'CHC|CIN|gap|Ryne Sandberg', 'CIN|CHC|drive|Johnny Bench',
        'MIN|PHI|reach|Joe Mauer', 'PHI|MIN|bridge|Roy Halladay', 'NYY|CWS|power|Lou Gehrig',
        'PHI|MIN|series', 'MIN|PHI|series',
    )),
    ('New Threads Trade Deadline', rows(
        'MIN|NYM|escape|A.J. Minter', 'HOU|TOR|contact', 'TB|MIA|drive|Liam Hicks',
        'SEA|BAL|gap|Taylor Ward', 'LAD|DET|strike|Tarik Skubal',
        'PHI|SF|bridge', 'BOS|BAL|reach|Adley Rutschman',
    )),
    ('Ernie Clement Takeover', rows(
        'TOR|LAD|drive|Ernie Clement', 'TOR|TB|gap|Ernie Clement',
        'TOR|LAA|contact|Ernie Clement', 'TOR|KC|reach|Ernie Clement',
    )),
    ('2026 Hall of Fame', rows(
        'ATL|PHI|reach|Andruw Jones', 'ATL|STL|power|Andruw Jones', 'ATL|NYY|gap|Andruw Jones',
        'ATL|WSH|contact|Andruw Jones', 'ATL|MIA|drive|Andruw Jones', 'CWS|KC|reach|Andruw Jones',
        'KC|MIN|steal|Carlos Beltrán', 'HOU|STL|gap|Carlos Beltrán', 'HOU|PHI|drive|Carlos Beltrán',
        'STL|KC|power|Carlos Beltrán', 'NYY|CWS|blast|Carlos Beltrán', 'HOU|ATL|contact|Carlos Beltrán',
    )),
    ('2026 MLB All-Star Game', rows(
        'NYY|PHI|drive|Cody Bellinger', 'NYY|LAD|gap|Ben Rice', 'KC|MIL|escape|Michael Wacha',
        'LAD|NYM|bridge|Justin Wrobleski', 'CWS|CHC|power|Miguel Vargas', 'TB|ATL|strike|Bryan Baker',
    )),
    ('2026 MLB Draft', rows(
        'CWS|KC|contact', 'TB|NYY|reach|Grady Emerson', 'MIN|CLE|strike',
        'SF|LAD|bridge|Jackson Flora', 'PIT|CIN|gap', 'PHI|CWS|series',
    )),
    ('2026 AL All-Stars', rows(
        'LAA|TEX|power|Mike Trout', 'LAA|BOS|gap|Mike Trout', 'NYY|BAL|escape|Cam Schlittler',
        'DET|MIA|clamp|Tarik Skubal', 'HOU|SEA|drive|Yordan Alvarez',
    )),
    ('2026 NL All-Stars', rows(
        'LAD|COL|power|Shohei Ohtani', 'ATL|MIL|gap|Ozzie Albies', 'WSH|NYM|reach|James Wood',
        'SD|SF|escape|Mason Miller', 'MIL|PHI|clamp|Jacob Misiorowski',
    )),
    ('Summer', rows(
        'OAK|LAA|drive|Brent Rooker', 'CWS|CHC|contact', 'CLE|KC|escape|Corey Kluber',
        'SD|ARI|steal', 'TEX|HOU|gap|Corey Seager',
    )),
    ('Pack Palooza', rows(
        'COL|MIL|surge', 'PHI|ARI|cycle|J.T. Realmuto', 'NYY|ATL|pressure',
    )),
    ('Rivalry Weekend Recap', rows(
        'NYY|NYM|clamp|Cam Schlittler', 'CWS|CHC|drive|Edgar Quero', 'PHI|PIT|gap|Bryce Harper',
        'OAK|SF|contact', 'LAA|LAD|power', 'SD|SEA|drive|Gavin Sheets',
    )),
    ('Mural', rows(
        'SD|SF|escape|Adrián Morejón', 'COL|ARI|gap|Hunter Goodman', 'CLE|KC|contact',
        'SEA|LAA|reach', 'TOR|NYY|power|Vladimir Guerrero Jr.',
    )),
    ('Cityscapes', rows(
        'HOU|TEX|strike|J.R. Richard', 'STL|PIT|gap', 'MIL|CHC|escape|Rollie Fingers', 'MIN|DET|rally',
    )),
    ('Jackie Robinson Day', rows('LAD|ATL|steal|Jackie Robinson')),
    ('Egg Hunt', rows(
        'TOR|BAL|escape|Tyler Rogers', 'NYY|BOS|drive|Troy Tulowitzki',
        'BOS|COL|gap|Trevor Story', 'SD|COL|rally',
    )),
    ('Common Courtesy', rows(
        'CHC|MIL|bridge|Kerry Wood', 'DET|HOU|drive|Carlos Peña',
        'ATL|KC|reach', 'COL|BOS|steal|Trevor Story',
    )),
    ('New Threads', rows(
        'HOU|NYY|contact', 'PIT|TB|gap|Brandon Lowe', 'BOS|PHI|power',
        'TOR|SD|bridge|Dylan Cease', 'BAL|HOU|drive', 'CHC|MIA|escape|Edward Cabrera',
        'TB|BAL|steal|Cedric Mullins', 'HOU|TOR|strike|Tatsuya Imai', 'LAD|CHC|gap|Kyle Tucker',
    )),
    ('Spring Breakout', rows(
        'PIT|DET|strike|Seth Hernandez', 'OAK|MIL|steal|Leo De Vries',
        'LAD|CWS|contact', 'PIT|DET|gap|Konnor Griffin', 'COL|ARI|reach|Ethan Holliday',
    )),
    ('World Baseball Classic Recap', rows(
        'DET|MIN|power|Bo Gyeong Moon', 'BOS|LAD|reach|Lucas Ramirez', 'NYY|BOS|gap|Jeter Downs',
        'LAA|SEA|bridge|Sam Aldegheri', 'ARI|COL|contact|Alek Thomas', 'KC|DET|drive|Vinnie Pasquantino',
        'SD|OAK|escape|Mason Miller', 'BOS|NYY|power|Wilyer Abreu', 'BOS|NYY|gap|Roman Anthony',
        'PHI|ATL|clamp|Aaron Nola', 'CHC|STL|escape|Daniel Palencia',
        'ARI|LAD|strike|Eduardo Rodríguez', 'PHI|NYM|drive|Bryce Harper',
    )),
    ('World Baseball Classic Pool A', rows(
        'ATL|MIA|drive|Johan Camargo', 'KC|TEX|bridge|Seth Lugo', 'CHC|MIL|reach|Owen Caissie',
        'BAL|TOR|escape|Adrian Almeida', 'SEA|HOU|strike|James Paxton', 'STL|CHC|gap|Nolan Arenado',
    )),
    ('World Baseball Classic Pool B', rows(
        'COL|ARI|reach|Dante Bichette Jr.', 'MIL|CHC|contact|Andrew Fischer',
        'BAL|TB|drive|Gunnar Henderson', 'ATL|PHI|escape|Joseph Contreras',
        'KC|MIN|power|Jac Caglianone', 'SEA|HOU|steal|Randy Arozarena',
    )),
    ('World Baseball Classic Pool C', rows(
        'BAL|TOR|contact|Martin Červenka', 'PIT|STL|reach|Kungkuan Giljegiljaw',
        'LAD|SF|drive|Teruaki Sato', 'BOS|NYY|gap|Masataka Yoshida',
        'CLE|DET|power|Travis Bazzana', 'LAA|OAK|contact|Hyun-min Ahn',
    )),
    ('World Baseball Classic Pool D', rows(
        'DET|CLE|escape|Duque Hebbert', 'ARI|COL|reach|Druw Jones', 'PIT|STL|drive|Spencer Horwitz',
        'COL|LAD|gap|Ezequiel Tovar', 'MIA|NYM|bridge|Sandy Alcántara', 'NYM|PHI|power|Juan Soto',
        'SF|SD|drive|Harrison Bader', 'NYM|ATL|reach|Mark Vientos', 'MIL|CHC|steal|Jackson Chourio',
        'NYY|BOS|contact|Didi Gregorius',
    )),
    ('Starter', rows(
        'NYY|BOS|single|Aaron Judge', 'LAD|LAA|power|Shohei Ohtani', 'STL|CHC|drive|Albert Pujols',
        'SEA|TB|escape|Félix Hernández', 'COL|SD|contact|Troy Tulowitzki',
    )),
)


PLAYERS = (
    player_set('Max Scherzer', 'DET|MIN|strike', 'DET|CWS|bridge', 'WSH|ARI|escape',
               'WSH|HOU|bridge', 'WSH|ATL|clamp'),
    player_set('Francisco Lindor', 'CLE|DET|gap', 'CLE|NYY|contact', 'NYM|NYY|steal',
               'NYM|PHI|drive', 'NYM|ATL|power'),
    player_set('Pete Alonso', 'NYM|MIA|gap', 'NYM|ATL|drive', 'NYM|MIL|power',
               'NYM|PHI|reach', 'BAL|BOS|blast'),
    player_set('Jose Altuve', 'HOU|WSH|contact', 'HOU|STL|drive', 'HOU|LAD|gap',
               'HOU|NYY|steal', 'HOU|PHI|reach'),
    ('Pipeline Joshua Báez', rows('STL|CHC|drive|Joshua Báez')),
    player_set('Andrew McCutchen', 'PIT|HOU|contact', 'PIT|CHC|gap', 'PIT|SF|drive',
               'PIT|PHI|power', 'PIT|MIL|steal'),
    player_set('Michael Young', 'TEX|LAA|contact', 'TEX|BOS|gap', 'TEX|DET|drive',
               'TEX|SEA|reach', 'TEX|KC|power'),
    player_set('Alan Trammell', 'DET|KC|contact', 'DET|SD|drive', 'DET|BAL|steal',
               'DET|NYY|gap', 'DET|MIN|reach'),
    player_set('Nolan Arenado', 'COL|LAD|reach', 'COL|SF|gap', 'COL|WSH|contact', 'STL|MIL|drive', 'ARI|OAK|power'),
    player_set('Ryan Howard', 'PHI|CIN|power', 'PHI|ATL|gap', 'PHI|TB|drive', 'PHI|NYM|contact', 'PHI|MIA|reach'),
    player_set('Mookie Betts', 'BOS|CHC|gap', 'LAD|BOS|contact', 'LAD|SF|steal', 'LAD|SD|drive', 'LAD|MIN|power'),
    player_set('George Springer', 'HOU|DET|gap', 'HOU|CWS|reach', 'HOU|WSH|drive', 'TOR|SEA|power', 'TOR|BOS|contact'),
    player_set('Freddie Freeman', 'ATL|MIA|reach', 'ATL|PHI|contact', 'ATL|HOU|gap',
               'LAD|ATL|drive', 'LAD|PIT|power', 'LAD|TEX|contact'),
    player_set("Paul O'Neill", 'NYY|CLE|reach', 'NYY|BOS|contact', 'NYY|SD|gap', 'NYY|ATL|drive', 'NYY|HOU|power'),
    player_set('Salvador Perez', 'KC|TB|reach', 'KC|HOU|gap', 'KC|MIN|drive', 'KC|CHC|contact', 'KC|ATL|power'),
    player_set('Carlos Correa', 'HOU|CWS|gap', 'HOU|LAD|drive', 'HOU|LAA|reach', 'HOU|BOS|power', 'HOU|TEX|contact'),
    player_set('Bill Mazeroski', 'PIT|NYY|gap'),
    player_set('Travis Hafner', 'CLE|MIN|power', 'CLE|DET|drive', 'CLE|KC|contact', 'CLE|TOR|gap', 'CLE|CWS|reach'),
)

SPOTLIGHT = tuple(
    (f'{month} Spotlight Drop {drop}', rows(*lineup))
    for month, programs in (
        ('September', (
            ('LAD|SD|drive|Teoscar Hernández', 'TEX|HOU|contact|Corey Seager'),
            ('KC|MIN|gap|Bobby Witt Jr.', 'MIL|CIN|bridge|Jacob Misiorowski'),
            ('LAA|SEA|power|Mike Trout', 'PIT|STL|escape|Paul Skenes'),
            ('BOS|NYY|reach|Roman Anthony', 'CHC|MIL|drive|Pete Crow-Armstrong'),
        )),
        ('August', (
            ('BOS|TOR|gap|Nick Sogard', 'BAL|TB|contact|Gunnar Henderson'),
            ('CHC|STL|drive|Alex Bregman', 'CLE|DET|reach|Angel Genao'),
            ('TEX|HOU|power|Corey Seager', 'NYM|ATL|bridge|Kodai Senga'),
            ('PHI|NYM|contact|Bryce Harper', 'DET|MIN|escape|Tarik Skubal'),
        )),
        ('July', (
            ('ARI|COL|reach|Gabriel Moreno', 'TOR|BAL|gap|Kazuma Okamoto'),
            ('PIT|CHC|drive|Esmerlyn Valdez', 'CLE|KC|steal|Brayan Rocchio'),
            ('KC|CWS|contact|Bobby Witt Jr.', 'TOR|BOS|bridge|Dylan Cease'),
            ('ATL|PHI|power|Matt Olson', 'SEA|OAK|escape|Logan Gilbert'),
        )),
        ('June', (
            ('OAK|LAA|drive|Zack Gelof', 'WSH|MIA|steal|Nasim Nuñez'),
            ('CWS|DET|contact|Braden Montgomery', 'KC|CLE|bridge|Cole Ragans'),
            ('PHI|ATL|gap|Bryce Harper', 'MIN|MIL|escape|Joe Ryan'),
            ('BAL|NYY|power|Gunnar Henderson', 'CIN|PIT|steal|Elly De La Cruz'),
        )),
        ('May', (
            ('BOS|NYY|contact|Roman Anthony', 'LAD|SF|bridge|Yoshinobu Yamamoto'),
            ('STL|CHC|drive|Masyn Winn', 'TEX|SEA|escape|Jacob deGrom'),
            ('NYM|PHI|power|Francisco Lindor', 'TB|TOR|bridge|Shane McClanahan'),
            ('NYY|BOS|gap|Aaron Judge', 'HOU|OAK|drive|Yordan Alvarez'),
            ('ATL|MIA|reach|Ronald Acuña Jr.', 'PHI|NYM|clamp|Cristopher Sánchez'),
        )),
        ('April', (
            ('NYM|PIT|gap|Carson Benge', 'MIL|CWS|reach', 'SEA|CLE|drive|Chase DeLauter',
             'STL|TB|contact|JJ Wetherholt', 'ATL|KC|power|Dominic Smith', 'MIA|COL|steal',
             'DET|SD|reach|Kevin McGonigle'),
            ('PHI|WSH|gap|Joey Wiemer', 'ARI|DET|strike|Michael Soroka',
             'MIA|CWS|drive', 'PIT|BAL|contact|Konnor Griffin', 'CIN|TEX|power|Sal Stewart',
             'OAK|HOU|drive|Brent Rooker', 'LAA|SEA|reach'),
            ('NYM|ARI|gap|Ronny Mauricio', 'CIN|MIA|contact', 'CLE|KC|reach|Angel Martínez',
             'SD|COL|drive|Gavin Sheets', 'PHI|ARI|steal', 'STL|BOS|gap|Willson Contreras',
             'LAD|TEX|blast|Max Muncy'),
            ('NYY|LAA|drive|Trent Grisham', 'LAA|NYY|power', 'STL|CLE|reach',
             'DET|KC|strike|Kenley Jansen', 'SD|SEA|bridge', 'CLE|BAL|escape|Parker Messick',
             'NYY|LAA|surge'),
            ('CLE|TOR|gap|Daniel Schneemann', 'TEX|OAK|drive|Josh Jung', 'LAD|WSH|power',
             'LAD|HOU|escape|Justin Wrobleski', 'OAK|KC|steal', 'NYY|KC|gap|Ben Rice',
             'BOS|BAL|pressure'),
        )),
    )
    for drop, lineup in reversed(tuple(enumerate(programs, 1)))
)


AFFINITY = tuple(
    (f'Team Affinity: Jolt {role} - {key}', tuple(
        (club.abbreviation, division[(index + 2) % 5].abbreviation, drills[index], getattr(club, position))
        for index, club in enumerate(division)
    ))
    for division_index, key in enumerate(DIVISION_KEYS)
    for division in (CLUBS[division_index * 5:division_index * 5 + 5],)
    for role, position, drills in (
        ('Hitters', 'hitter', ('gap', 'contact', 'drive', 'reach', 'power')),
        ('Pitchers', 'pitcher', ('escape', 'strike', 'bridge', 'clamp', 'escape')),
    )
)


CATEGORIES = (
    ('Themed Programs', 'Local drills and matchups grouped by baseball theme.', THEMED),
    ('Spotlight Programs', 'A season of short batting and pitching drills, filed by monthly drop.', SPOTLIGHT),
    ('Player Programs', 'A series of local challenges with each featured player or a club loan.', PLAYERS),
    ('Team Affinity', 'Batter and pitcher drills for each major-league division.', AFFINITY),
)
