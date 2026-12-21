"""Original local Mini Seasons leagues and reward schedules."""

from dataclasses import dataclass

import dd_economy as economy
from dd_programs import (RANDOM_DELUXE, WBC_PACK, WBC_SERIES, WBC_UNIFORMS, Reward,
                         card, pack, product, stubs, wbc_card, xp)


CLASSIC_GOAL = 26401
FIRST_GAME_STUBS = 100
SKILLS = ('Rookie', 'Veteran', 'All-Star', 'Hall of Fame', 'Legend', 'G.O.A.T.')
SHOW = pack(economy.SHOW_PACK)
BALLIN = pack(economy.BALLIN)
HEADLINERS = pack(economy.HEADLINERS)
CHASE = pack(economy.CHASE_ANY)
VAULT = pack(economy.LIVE88)
PREMIER = pack(economy.LIVE90)
DELUXE = pack(economy.ULTRA_FINEST)


@dataclass(frozen=True)
class Goal:
    id: int
    name: str
    description: str
    stat: str
    target: int
    rewards: tuple[Reward, ...]
    repeat: str
    selector: tuple | None
    scale: int


@dataclass(frozen=True)
class Season:
    id: int
    name: str
    description: str
    clubs: tuple[int, ...]
    goals: tuple[Goal, ...]
    max_rank: int | None
    default_skill: str
    qualifiers: int = 4

    @property
    def challenge_id(self):
        return CLASSIC_GOAL if self.id == 1 else self.id

    @property
    def theme_id(self):
        return 0 if self.id == 1 else self.id

    @property
    def rules(self):
        return f'Cards rated {self.max_rank} OVR or lower.' if self.max_rank is not None else 'Open roster.'


def tally(name, stat, target, detail, *rewards, repeat='once', selector=None, scale=None):
    if scale is None:
        scale = 3 if stat in ('pxp', 'pitching_outs') else 1
    return name, detail, stat, target, rewards, repeat, selector, scale


def player(item):
    return Reward('item', item)


def wins(target, reward, *, repeat='once', skill=None):
    key = f'wins:{skill}' if skill else 'wins'
    level = f' on {skill} or higher' if skill else ''
    rewards = reward if isinstance(reward, tuple) else (reward,)
    return tally(f'{target} Wins{level}', key, target, f'Win {target} games{level}.', *rewards, repeat=repeat)


def stat(name, key, target, *rewards, repeat='once', selector=None, qualifier=''):
    unit = {'pxp': 'Parallel XP', 'pitching_outs': 'innings pitched', 'on_base': 'hits and walks',
            'extra_base_hits': 'extra-base hits', 'home_runs': 'home runs', 'total_bases': 'total bases',
            'stolen_bases': 'stolen bases'}.get(key, key)
    detail = f'Record {target:,} {unit}{f" with {qualifier}" if qualifier else ""}.'
    return tally(name, key, target, detail, *rewards, repeat=repeat, selector=selector)


def league(identifier, name, description, clubs, custom, *, cap=None, skill='Rookie'):
    classic = identifier == 1
    opening = (tally('First Game', 'games', 1, 'Finish one Mini Seasons game.', stubs(FIRST_GAME_STUBS)),) if classic else ()
    milestones = (
        tally('October Berth', 'qualify', 1, 'Finish among the four playoff qualifiers.', xp(12000), stubs(1250)),
        tally('Playoff Ticket', 'qualify', 1, 'Reach the semifinals in this season.', pack(economy.AUDIO), repeat='season'),
        tally('Finalist', 'final', 1, 'Win your semifinal series.', pack(economy.BATSKIN), repeat='season'),
        tally('League Trophy', 'champion', 1, 'Win the league final.', PREMIER, SHOW, SHOW, stubs(750), repeat='season'),
    )
    definitions = (*opening, wins(4, SHOW if classic else BALLIN, repeat='cycle'),
                   wins(8, (xp(6500), stubs(300))), *custom, *milestones)
    base = 34000 if classic else identifier
    goals = tuple(Goal(CLASSIC_GOAL if classic and ix == 1 else base + ix, *entry)
                  for ix, entry in enumerate(definitions, 1))
    return Season(identifier, name, description, clubs, goals, cap, skill)


STARTERS = ('positions', ('SP',))
RELIEVERS = ('positions', ('RP', 'CP'))
OUTFIELD = ('positions', ('LF', 'CF', 'RF'))
INFIELD = ('positions', ('1B', '2B', '3B', 'SS'))
GOLD = ('hitter_range', (80, 84))
SILVER_OR_LOWER = ('hitter_range', (0, 79))
LOW_PITCHERS = ('pitcher_max', 74)
HONORS = ('series_any', ('Finest', '2026 Finest'))
CURRENT_HONORS = ('series', '2026 Finest')
NIGHT = ('series', 'Spooky')
OCTOBER = ('series_any', ('Postseason', '2026 Postseason'))
CURRENT_OCTOBER = ('series', '2026 Postseason')
LONG_BALL = ('series', 'Moonshot')


CLASSIC = league(1, 'Local Classic', 'Play a local season with your Diamond Dynasty squad.',
                 (1, 2, 3, 4, 5, 6, 0), (
    wins(12, CHASE, skill='All-Star'),
    stat('Hit Parade', 'hits', 32, SHOW),
    stat('Traffic at the Plate', 'hits', 90, VAULT),
    stat('Going Deep', 'home_runs', 12, HEADLINERS),
    stat('Run Support', 'runs', 25, stubs(500)),
    stat('Punch-Outs', 'strikeouts', 35, BALLIN),
    stat('Long Outings', 'pitching_outs', 20, HEADLINERS, selector=STARTERS, qualifier='starters'),
    stat('Season Experience', 'pxp', 9000, DELUXE),
))


WBC_CARDS = ('series', WBC_SERIES)
CHAMPIONSHIP = product('Mini Seasons Championship', 'Contains five The Show Packs.',
                       'BOX_MINISEASONS_BUNDLE_5', contents=(SHOW,) * 5)
WBC_GOALS = (
    tally('Win One Game', 'wins', 1, 'Win one game this season.', pack(WBC_UNIFORMS), repeat='season'),
    tally('Advance to Tournament Quarterfinals', 'quarterfinal', 1, 'Complete the 28-game regular season.',
          wbc_card('Cal Raleigh', 85),
          xp(3000), stubs(250)),
    tally('Advance to Tournament Semifinals', 'semifinal', 1, 'Win your quarterfinal series.',
          wbc_card('Bobby Witt Jr.', 85),
          xp(3000), stubs(250)),
    tally('Advance to Tournament Championship', 'final', 1, 'Win your semifinal series.',
          wbc_card('Hyun-Jin Ryu', 86),
          xp(5000), stubs(250)),
    tally('Championship Glory', 'champion', 1, 'Win the championship this season.',
          pack(CHAMPIONSHIP), repeat='season'),
    tally('World Baseball Classic Champions!', 'champion', 1, 'Win the tournament championship.',
          wbc_card('Alex Bregman', 88),
          xp(5000), stubs(250)),
    stat('Hits w/ WBC Series', 'hits', 20, pack(WBC_PACK), selector=WBC_CARDS, qualifier='WBC Series cards'),
    stat('Strikeouts w/ WBC Series', 'strikeouts', 10, SHOW, selector=WBC_CARDS, qualifier='WBC Series cards'),
    stat('PXP w/ WBC Series', 'pxp', 2500, pack(RANDOM_DELUXE), selector=WBC_CARDS, qualifier='WBC Series cards'),
    stat('Runs', 'runs', 56, BALLIN),
    stat('Hits', 'hits', 71, BALLIN),
    tally('Pitching Outs w/ WBC Series', 'pitching_outs', 9, 'Record 9 outs with WBC Series pitchers.',
          SHOW, selector=WBC_CARDS, scale=1),
    stat('Extra-Base Hits', 'extra_base_hits', 15, HEADLINERS),
    stat('Home Runs', 'home_runs', 10, SHOW),
)
WORLD_BASEBALL_CLASSIC = Season(
    34800, 'World Baseball Classic', 'Play 28 games for tournament seeding, then win three best-of-three series.',
    (0, 4, 8, 12, 16, 21, 26),
    tuple(Goal(34800 + i, *entry) for i, entry in enumerate(WBC_GOALS, 1)), None, 'Rookie', qualifiers=8)


SEASONS = {season.id: season for season in (
    CLASSIC,
    league(34050, 'Local Honors Circuit', 'A season for decorated cards and balanced squads.',
           (6, 9, 10, 12, 13, 15, 17), (
        stat('Honors Service', 'pxp', 9500, VAULT, selector=HONORS, qualifier='Finest cards'),
        stat('Current Honorees', 'pxp', 3200, DELUXE, repeat='cycle',
             selector=CURRENT_HONORS, qualifier='2026 Finest cards'),
        stat('Home Run Board', 'home_runs', 24, PREMIER),
        stat('Bring Them Home', 'rbi', 55, HEADLINERS),
        stat('Get a Rally Going', 'hits', 75, VAULT, repeat='cycle'),
        stat('Control the Count', 'hits', 160, PREMIER),
        stat('Take the Next Base', 'stolen_bases', 12, BALLIN),
        stat('Starter Workload', 'pitching_outs', 18, HEADLINERS, selector=STARTERS, qualifier='starters'),
        stat('First Strike', 'strikeouts', 20, SHOW),
        stat('Chase the Zone', 'strikeouts', 42, BALLIN, repeat='cycle'),
        stat('Deep Rotation', 'strikeouts', 110, DELUXE),
        stat('Bullpen Workload', 'pitching_outs', 10, DELUXE, selector=RELIEVERS, qualifier='relievers and closers'),
        stat('Full Season Form', 'pxp', 18000, DELUXE),
    )),
    league(34100, 'Local Night League', 'Work through a ladder of player goals under the lights.',
           (4, 6, 20, 22, 23, 25, 27), (
        stat('After Hours', 'pxp', 1600, player(119228)),
        stat('Lefty on the Mound', 'strikeouts', 10, player(118761),
             selector=('items', (119228,)), qualifier='the awarded Garrett Crochet card'),
        stat('Pressure Hitting', 'hits', 9, player(116802),
             selector=('items', (118761,)), qualifier='the awarded Gunnar Henderson card'),
        stat('Find the Gap', 'extra_base_hits', 4, BALLIN,
             selector=('items', (116802,)), qualifier='the awarded Fernando Tatis Jr. card'),
        stat('Long Night', 'pxp', 14000, player(115865)),
        stat('On the Move', 'total_bases', 15, DELUXE,
             selector=('items', (115865,)), qualifier='the awarded Ketel Marte card'),
        stat('Night Shift', 'pxp', 2300, HEADLINERS, selector=NIGHT, qualifier='Spooky cards'),
        stat('Graveyard Shift', 'pxp', 5200, DELUXE, repeat='cycle', selector=NIGHT, qualifier='Spooky cards'),
        stat('Lights Out', 'home_runs', 18, PREMIER),
        stat('Circle the Bases', 'total_bases', 260, VAULT),
        stat('Bullpen Shutdown', 'strikeouts', 27, SHOW, selector=RELIEVERS, qualifier='relievers and closers'),
        stat('Under Cover', 'stolen_bases', 9, BALLIN),
        stat('Night at the Plate', 'hits', 48, HEADLINERS),
        stat('Deep into the Night', 'pitching_outs', 28, PREMIER, selector=STARTERS, qualifier='starters'),
        wins(10, CHASE, skill='Veteran'),
        wins(10, (xp(9500), stubs(900)), skill='Legend'),
    )),
    league(34150, 'Local Elimination League', 'Give experienced hitters and bullpen cards a chance in tight games.',
           (1, 7, 11, 14, 18, 22, 28), (
        stat('October Experience', 'pxp', 6800, VAULT, selector=OCTOBER, qualifier='Postseason cards'),
        stat('Current Contenders', 'pxp', 4200, DELUXE, repeat='cycle',
             selector=CURRENT_OCTOBER, qualifier='2026 Postseason cards'),
        stat('October Bases', 'total_bases', 56, PREMIER, selector=OCTOBER, qualifier='Postseason cards'),
        stat('October Power', 'home_runs', 12, HEADLINERS, repeat='cycle',
             selector=CURRENT_OCTOBER, qualifier='2026 Postseason cards'),
        stat('Bullpen Pressure', 'pitching_outs', 8, SHOW, selector=OCTOBER, qualifier='Postseason pitchers'),
        stat('Strikeout Board', 'strikeouts', 32, BALLIN, selector=OCTOBER, qualifier='Postseason pitchers'),
        stat('Contact under Pressure', 'hits', 80, VAULT),
        stat('Extra Opportunities', 'total_bases', 170, CHASE),
        stat('A Season to Remember', 'pxp', 20000, DELUXE),
        stat('Grass and Gaps', 'extra_base_hits', 24, VAULT, selector=OUTFIELD, qualifier='outfielders'),
        stat('Set the Table', 'on_base', 30, VAULT, selector=INFIELD, qualifier='infielders'),
    )),
    league(34200, 'Local Long Ball League', 'Earn rewards for hard contact and for developing lower-rated players.',
           (2, 3, 7, 15, 19, 21, 24), (
        stat('Round the Bases', 'total_bases', 45, PREMIER),
        stat('Big Swing Experience', 'pxp', 6000, DELUXE, selector=LONG_BALL, qualifier='Moonshot cards'),
        stat('Drive the Gaps', 'extra_base_hits', 8, BALLIN),
        stat('Out of the Park', 'home_runs', 12, HEADLINERS),
        stat('Power Streak', 'home_runs', 30, DELUXE, repeat='cycle'),
        stat('Moonlight Power', 'home_runs', 17, DELUXE, selector=LONG_BALL, qualifier='Moonshot cards'),
        stat('Change of Speed', 'strikeouts', 18, PREMIER),
        stat('Missed Swings', 'strikeouts', 68, DELUXE, repeat='cycle'),
        stat('Underdog Innings', 'pitching_outs', 21, VAULT, selector=LOW_PITCHERS, qualifier='Bronze or Common pitchers'),
        stat('Baserunning Mileage', 'total_bases', 260, VAULT),
        stat('Gold Hitter Work', 'pxp', 4300, BALLIN, selector=GOLD, qualifier='Gold hitters'),
        stat('Silver Hitter Work', 'pxp', 4300, HEADLINERS, selector=SILVER_OR_LOWER,
             qualifier='Silver or lower hitters'),
        stat('Contact Counter', 'hits', 35, SHOW),
        stat('Turn on the Speed', 'stolen_bases', 10, SHOW),
        stat('Power Season', 'pxp', 21000, DELUXE),
    )),
    league(34250, 'Local Farm League', 'Develop lower-rated players on both sides of the ball.',
           (5, 8, 11, 16, 18, 22, 28), (
        stat('Hitter Development', 'pxp', 3600, HEADLINERS, selector=SILVER_OR_LOWER,
             qualifier='Silver or lower hitters'),
        stat('Rotation Development', 'pitching_outs', 18, BALLIN, selector=STARTERS, qualifier='starters'),
        stat('Hit the Cutoff', 'total_bases', 90, VAULT),
    ), cap=79),
    league(34300, 'Local Roster Shuffle', 'Keep your lineup moving and collect rewards for extra-base contact.',
           (0, 4, 9, 14, 19, 24, 29), (
        stat('Deadline Deals', 'extra_base_hits', 18, VAULT),
        stat('New Role', 'strikeouts', 20, HEADLINERS, selector=RELIEVERS, qualifier='relievers and closers'),
        stat('Come Around', 'runs', 20, BALLIN),
    )),
    league(34350, 'Local Legacy League', 'Put a patient lineup and a veteran rotation to work.',
           (1, 6, 12, 14, 20, 25, 27), (
        stat('Pitch Deep', 'pitching_outs', 24, PREMIER, selector=STARTERS, qualifier='starters'),
        stat('Find a Way On', 'on_base', 45, VAULT, selector=INFIELD, qualifier='infielders'),
        wins(9, CHASE, skill='Veteran'),
    )),
    league(34400, 'Local Showcase', 'A showcase for power at the plate and high-strikeout pitching.',
           (2, 5, 10, 15, 16, 23, 26), (
        stat('Showcase Swings', 'home_runs', 16, PREMIER),
        stat('Showcase Pitching', 'strikeouts', 38, HEADLINERS),
        stat('Showcase Speed', 'stolen_bases', 12, BALLIN),
    )),
    league(34450, 'Local Climb', 'Win at higher difficulties with cards inside the local rating cap.',
           (3, 8, 13, 18, 21, 24, 29), (
        wins(7, BALLIN, skill='Veteran'),
        wins(10, player(118526), skill='All-Star'),
        wins(8, (xp(5000), CHASE), skill='Legend'),
        stat('Keep Grinding', 'pxp', 12000, card('Joe Mauer', 'Awards', 96, 'MIN', position='C'), DELUXE),
    ), cap=84, skill='Veteran'),
    league(34500, 'Local High Summer', 'Baserunning and run production drive this league.',
           (0, 6, 11, 17, 20, 22, 25), (
        stat('On the Run', 'stolen_bases', 8, BALLIN, repeat='cycle'),
        stat('Summer Runs', 'runs', 30, stubs(600)),
        stat('Sunset Swings', 'extra_base_hits', 20, card('Jeromy Burnitz', 'Summer', 95, 'COL', position='RF'),
             HEADLINERS),
    )),
    league(34550, 'Local Throwback League', 'Win with contact, defense and a working bullpen.',
           (1, 4, 7, 13, 16, 19, 28), (
        stat('Throwback Contact', 'hits', 55, player(114687)),
        stat('Late-Inning Relief', 'pitching_outs', 16, player(114259), selector=RELIEVERS, qualifier='relievers and closers'),
        stat('Throwback Pitching', 'strikeouts', 55, card('Mitch Garver', 'Vintage', 93, 'MIN', position='C'), VAULT),
    ), cap=84),
    league(34600, 'Local Paint the Lines', 'Make room for pitchers who miss bats and hitters who find the gaps.',
           (2, 8, 12, 15, 18, 23, 27), (
        stat('Paint the Corner', 'strikeouts', 34, player(121478)),
        stat('Paint the Line', 'extra_base_hits', 21, BALLIN, selector=OUTFIELD, qualifier='outfielders'),
        stat('Persistent Contact', 'hits', 55, card('George Springer', 'Mural', 92, 'TOR', position='RF'), PREMIER),
    )),
    league(34650, 'Local Metro League', 'A city circuit built around infield contact and outfield power.',
           (0, 3, 5, 10, 14, 21, 26), (
        stat('Rush Hour', 'on_base', 55, player(115356), selector=INFIELD, qualifier='infielders'),
        stat('Around the City', 'total_bases', 95, player(116577), selector=OUTFIELD, qualifier='outfielders'),
        stat('Stretch a Single', 'stolen_bases', 15, card('Edgar Martinez', 'Cityscapes', 91, 'SEA', position='3B'),
             BALLIN),
    )),
    league(34700, 'Local New Club League', 'Try a fresh lineup and earn player rewards as the season progresses.',
           (1, 5, 9, 12, 17, 24, 28), (
        stat('New Teammates', 'pxp', 6500, player(115532)),
        stat('First Impressions', 'home_runs', 14, player(116350)),
        stat('Settle Into the Rotation', 'pitching_outs', 22, player(116488), selector=STARTERS, qualifier='starters'),
        wins(11, (card('Brandon Nimmo', 'New Threads', 89, 'TEX', position='LF'), xp(5000)), skill='All-Star'),
    )),
    league(34750, 'Local International League', 'Play a full season of international-flavored challenges.',
           (0, 4, 8, 12, 16, 21, 26), (
        stat('International Experience', 'pxp', 5200, HEADLINERS, selector=('series', 'WBC'), qualifier='WBC cards'),
        stat('Contact Across Borders', 'hits', 38, player(116570)),
        stat('World Rotation', 'pitching_outs', 24, player(118512), selector=STARTERS, qualifier='starters'),
        stat('Long-Distance Power', 'total_bases', 135, VAULT),
    )),
    WORLD_BASEBALL_CLASSIC,
)}

CHALLENGES = {season.challenge_id: season for season in SEASONS.values()}
