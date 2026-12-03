"""Program content recorded on Dec 2 for Show 26 0.1.5."""

from dataclasses import replace

import dd_economy as economy


DIVISIONS = (
    ('AL East', (0, 1, 2, 3, 4)), ('NL East', (15, 16, 17, 18, 19)),
    ('AL Central', (5, 6, 7, 8, 9)), ('NL Central', (20, 21, 22, 23, 24)),
    ('AL West', (10, 11, 12, 13, 14)), ('NL West', (25, 26, 27, 28, 29)),
)
FIELD_MAP = 26310
DERBY_RAID = 26504
EXTREME_COLLECTION_BASE, ALL_STAR_COLLECTION_BASE = 27450, 27456

# Each linked set has its own collection receipt. Sets with an unimplemented source
# still expose their recorded requirement and can accept an already-owned exact item.
EXTREME_CARDS = (
    ('Greg Maddux', 'Awards', 'ATL'), ('Chase Utley', 'Signature', 'PHI'),
    ('Joe Mauer', 'Signature', 'MIN'), ('Nolan Ryan', 'Milestone', 'TEX'),
    ('Lou Gehrig', 'Awards', 'NYY'), ('Hank Aaron', 'Signature', 'ATL'),
)
# Published card faces distinguish the regular issue from the Extreme art.
ALL_TIME_UUIDS = (
    ('c614b4d4f16c6b834689f6e843a325c6', '866d06b1c7b69743eb2518aa58bf6b4b'),
    ('412ca5083b7ac3dac6f7e76f20e8ec26', '844d336cbb7f12d927deb23292e6c15b'),
    ('3c3f5f7db73f94aae4e2ac7cad91360e', '830e25c276d9558be990c85a8b5bc8e4'),
    ('511d606f49be3499a91e7134e92d5ed7', '87c59438d564de31aecb0e326d2a16e5'),
    ('293e0cbd98a81ef849f2796046506d96', '96f2a60a0a839560e060a3ee8b0c4ec4'),
    ('7a6d1da4b8458fcd4cb53862f24ee9f9', '95790e3fd9b10465ff90a896eab09403'),
)
ALL_STAR_COLLECTIONS = (
    ('2026 All-Star Nick Kurtz', 'Nick Kurtz', '2026 All-Star', 98, 'OAK', '2026 AL All-Stars Program'),
    ('2026 All-Star Juan Soto', 'Juan Soto', '2026 All-Star', 98, 'NYM', '2026 NL All-Stars Program'),
    ('2026 All-Star Cam Schlittler', 'Cam Schlittler', '2026 All-Star', 98, 'NYY', '2026 All-Stars Collection'),
    ('2026 Draft Grady Emerson', 'Grady Emerson', '2026 Draft', 98, 'TB', '2026 MLB Draft Program'),
)


def build_programs():
    import dd_programs as p
    from dd_programs_015_moments import ALL_TIME_MOMENTS, ALL_STAR_MOMENTS, DREAMS_MOMENTS, PALOOZA_MOMENTS

    card, pack, item, xp = p.card, p.pack, p.item, p.xp
    mission, product, linked, evenly, with_xp = p.mission, p.product, p.linked, p.evenly, p.with_xp
    show, ballin = p.SHOW, p.BALLIN
    wbc, all_star, derby, draft, dreams = p.WBC_SERIES, '2026 All-Star', '2026 Home Run Derby', '2026 Draft', 'Field of Dreams'

    def players(series, entries):
        return tuple(card(name, series, ovr, recorded_club=club) for name, ovr, club in entries)

    def mixed(entries):
        return tuple(card(name, series, ovr, recorded_club=club) for name, series, ovr, club in entries)

    def choice(name, description, entries, texture='CPACK_HEADLINERS_PLAYER_ANY', *, no_sell=True):
        return replace(pack(product(name, description, texture, rounds=((1, tuple(entries)),))), no_sell=no_sell)

    def moments(rows, group, points, difficulty='Veteran'):
        return tuple(replace(p.moment(name, length, description, points, group),
                             actor=actor, difficulty=difficulty, goals=goals, limits=limits,
                             stadium=stadium)
                     for name, length, description, actor, goals, limits, stadium in rows)

    def collect(identifier, key, title, group, description, points):
        return replace(linked(key, title, 1, points, 'Collections', description, identifier), group=group)

    wbc_players = (
        ('Ondrej Satoria', 85, 'SP'), ('Raidel Martínez', 86, 'CP'),
        ('Johan Camargo', 80, '1B'), ('Vance Worley', 86, 'SP'),
        ('Kensuke Kondoh', 89, 'RF'), ('Eddie Rosario', 89, 'LF'), ('Teruaki Sato', 84, '3B'),
    )
    wbc_bonus = (
        ('Bo-gyeong Moon', 89), ('Hyun-Jin Ryu', 86), ('Hyun-Min Ahn', 89),
        ('Adam Ottavino', 87), ('James Paxton', 87), ('An-Ko Lin', 87), ('Didi Gregorius', 89),
    )
    wbc_program_group = '99 OVR WBC Program Missions'
    wbc_series_group, stats_group, wbc_bonus_group = 'WBC Series Missions', 'Stat Missions', 'BONUS: 99 OVR WBC XP Path Missions'

    def wbc_pxp(name, ovr, bonus=False):
        prefix = 'BONUS: ' if bonus else ''
        either = name != 'Teruaki Sato'
        display = f'either {name}' if either else f'{ovr} OVR {name}'
        goal = (f'Tally 500 Parallel XP{" (PXP)" if not bonus else ""} with {display} player item. ({ovr} OVR or 99 OVR)'
                if either else f'Tally 500 Parallel XP with {display}.')
        if bonus:
            goal += f'\nYou can earn 99 OVR {name} in the 10th Inning XP Reward Path!'
        return mission(f'{"bonus" if bonus else "edition"}-{p.normalized(name)}', f'{prefix}500 PXP w/ {display}',
                       500, 10, wbc_bonus_group if bonus else wbc_program_group, 'pxp',
                       description=prefix + goal, selector=('editions', (name, wbc, (ovr, 99) if either else (ovr,))))

    wbc_rewards = [card(name, wbc, 99, position=position) for name, _, position in wbc_players]
    wbc99 = p.Program(p.WBC99, 'wbc99', '99 OVR World Baseball Classic', evenly(10, (
        with_xp(wbc_rewards[0], 1000), with_xp(wbc_rewards[1], 1000), (show,) * 5,
        with_xp(wbc_rewards[2], 1000), with_xp(wbc_rewards[3], 1000), (ballin,) * 5,
        with_xp(wbc_rewards[4], 1000), with_xp(wbc_rewards[5], 1000), (ballin,) * 5,
        with_xp(wbc_rewards[6], 2026),
    )), (
        *(wbc_pxp(name, ovr) for name, ovr, _ in wbc_players),
        *(mission(f'series-{stat}-{target}', f'{prefix}{target:,} {label} w/ Series', target, 10, wbc_series_group,
                   stat, description=f'{prefix}Tally {target:,} {noun} with World Baseball Classic series players.',
                   repeatable=bool(prefix), selector=('series', wbc))
          for stat, target, label, noun, prefix in (
              ('hits', 10, 'Hits', 'hits', ''), ('strikeouts', 10, 'Ks', 'strikeouts', ''),
              ('pxp', 1000, 'PXP', 'Parallel XP', ''), ('pxp', 2026, 'PXP', 'Parallel XP', 'REPEATABLE: '))),
        *(mission(f'any-{stat}', f'26 {label} w/ any players', 26, 10, stats_group, stat,
                   description=f'Tally 26 {noun} with any players.')
          for stat, label, noun in (('hits', 'Hits', 'hits'), ('innings', 'IP', 'innings pitched'),
                                    ('strikeouts', 'Ks', 'strikeouts'))),
        *(wbc_pxp(name, ovr, True) for name, ovr in wbc_bonus),
    ), subtitle='Earn Teruaki Sato!', group_descriptions=(
        (wbc_program_group, 'Complete missions using either version of specific World Baseball Classic program players to earn progress in this program.'),
        (wbc_series_group, 'Complete missions using World Baseball Classic series players to earn progress in this program.'),
        (stats_group, 'Complete stat missions using any players to earn progress in this program.'),
        (wbc_bonus_group, 'Complete missions using either version of specific World Baseball Classic players whose 99 OVR version is earnable in the 10th Inning XP Reward Path to earn progress in this program.'),
    ))

    egg_description = 'Choose 1 Diamond player item from one of two tiers: Rare (90 OVR) and Base (88 OVR).'
    bunny = choice('Chocolate Bunny', egg_description, players('Egg Hunt', (
        ('Bryan Reynolds', 90, 'PIT'), ('Austin Riley', 90, 'ATL'), ('Ray Durham', 90, 'CWS'),
        ('Jim Kaat', 88, 'MIN'), ('Mike Napoli', 88, 'TEX'), ('Kyle Stowers', 88, 'MIA'),
    )), 'CPACK_CHOCOLATE_BUNNY', no_sell=False)
    eggs = choice('Chocolate Eggs', egg_description, players('Egg Hunt', (
        ('Cam Schlittler', 90, 'NYY'), ('James Wood', 90, 'WAS'), ('Rafael Devers', 90, 'SF'),
        ('Shawn Armstrong', 88, 'CLE'), ('Torii Hunter', 88, 'LAA'), ('Masyn Winn', 88, 'STL'),
    )), 'CPACK_CHOCOLATE_EGGS', no_sell=False)
    promos = ('MOONSHOT', 'PIPELINE', 'DEADLINE', 'ASG2026', 'SUMMER', 'VINTAGE',
              'MURAL', 'CITYSCAPES', 'JRD', 'NEWTHREADS', 'WBC')
    premier_options = (*p.PREMIER_OPTIONS[:9], *p.PREMIER_OPTIONS[-2:])
    for style, options in (('PREMIER', premier_options), ('ULTRA', p.ULTRA_OPTIONS)):
        for stem, option in zip(promos, options, strict=True):
            economy.PACKS[option.value] = replace(economy.PACKS[option.value], texture=f'PACK_{stem}_{style}')
    premier = choice('Premier', 'Choose 1 Premier Pack.',
                     (*premier_options[:9], bunny, eggs, *premier_options[9:]), 'CPACK_RANDOM_PREMIER')
    ultra = choice('Ultra or Finest', 'Choose 1 Ultra Pack or Finest Choice Pack.',
                   (*map(pack, reversed(p.FINEST_PACKS)), *p.ULTRA_OPTIONS), 'CPACK_RANDOM_ULTRA')
    headliners = choice('Any Headliners', 'Choose 1 Diamond or better player item from Headliner Packs 1-33.',
                        mixed(HEADLINERS))
    weekend = choice('Weekend Classic Leaderboard Rewind',
                     'Choose 1 Diamond Weekend Classic Leaderboard Rewind player item. Item cannot be sold.', mixed((
        ('Bobby Witt Jr.', '2026 Topps Update Series Baseball', 99, 'KC'), ('Babe Ruth', 'Finest', 99, 'NYY'),
        ('Jimmy Rollins', 'Prime', 99, 'PHI'), ('Jacob Misiorowski', all_star, 99, 'MIL'),
    )), 'CPACK_WC_REWIND')
    all_time_cards = tuple(card(name, series, 99, recorded_club=club, catalogue_uuid=uuids[0])
                           for (name, series, club), uuids in zip(EXTREME_CARDS, ALL_TIME_UUIDS, strict=True))
    extreme_group = 'BONUS: All-Time Teams EXTREME Collections'
    all_time = p.Program(p.ALL_TIME, 'all-time', 'All-Time Teams', evenly(10, (
        (all_time_cards[0],), (show,) * 5, (xp(10000),), (all_time_cards[1],), (premier,), (xp(10000),),
        (all_time_cards[2],), (ultra,), (xp(10000),), (all_time_cards[3],), (headliners,), (xp(10000),),
        (all_time_cards[4],), (xp(10000),), (weekend,), (all_time_cards[5],),
    )), (
        *(replace(p.moment(name, '1 GAME', description, points, group), modes=(), difficulty=difficulty,
                  goals=(('WIN', 1),), opponent=opponent, opponent_clubs=clubs, innings=innings)
          for group, name, description, difficulty, points, opponent, clubs, innings in ALL_TIME_MOMENTS),
        *(collect(EXTREME_COLLECTION_BASE + index, f'extreme-{index}', f'Extreme {series} {name} Collection', extreme_group,
                  f'Collect variant art {series} {name}, earned in the All-Time Teams Extreme Program, to earn equivalent progress in the All-Time Teams program!',
                  10 if index == 0 else 30) for index, (name, series, _) in enumerate(EXTREME_CARDS)),
    ), subtitle='Earn Hank Aaron!', group_descriptions=(
        *((f'{division} All-Time Teams', f'Defeat the All-Time Teams from the {division} to earn progress in this program. (3 inning games)')
          for division, _ in DIVISIONS),
        ('The Final Gauntlet', 'Defeat the best All-Time Teams Diamond Dynasty has to offer, including the AL All-Time Team, NL All-Time Team, and MLB All-Time Team to earn progress in this program. (9 inning games)'),
        (extreme_group, 'Collect any variant art rewards obtained in the All-Time Teams EXTREME program to earn equivalent progress in this program.\nCompleting the All-Time Teams EXTREME program will reward enough points to complete this program in its entirety.'),
    ))

    dreams_cards = players(dreams, (
        ('Whitey Ford', 98, 'NYY'), ('Harold Baines', 98, 'CWS'), ('Barry Larkin', 99, 'CIN'),
        ('Ryne Sandberg', 99, 'CHC'), ('Torii Hunter', 99, 'MIN'), ('Roy Halladay', 99, 'PHI'),
    ))
    field_conquest = ('Conquer the Field of Dreams Map to earn Exclusive Player Item, Packs, Stubs, and more! '
                      'Note: Exclusive Player Item cannot be sold.')
    field_game = 'MLB at Field of Dreams Game'
    field_clubs = 'The Minnesota Twins take on the Philadelphia Phillies in the 2026 Field of Dreams game on August 13.'
    legend_description = 'Field of Dreams merges baseball history with the stars of today.'
    legend_names = frozenset(map(p.normalized, FIELD_LEGENDS))
    field = p.Program(p.FIELD_DREAMS, 'field-of-dreams', 'MLB at Field of Dreams', (
        (5, (item('Field of Dreams', texture='STADIUM_FIELD_OF_DREAMS'),)),
        *evenly(10, (
            with_xp(dreams_cards[0], 1000), (item('Philadelphia Phillies Field of Dreams Uniform', 5, 'UNI_PHI-FOD', uniform_id=1661),),
            with_xp(dreams_cards[1], 1000), (item('Minnesota Twins Field of Dreams Uniform', 5, 'UNI_MIN-FOD', uniform_id=1652),),
            with_xp(dreams_cards[2], 1000), (item('MLB at Field of Dreams Bat', 2, 'BATSKIN_FIELDOFDREAMS'),),
            with_xp(dreams_cards[3], 1000), (show,) * 3, with_xp(dreams_cards[4], 1000), with_xp(dreams_cards[5], 1000),
        )),
    ), (
        *moments(DREAMS_MOMENTS, 'Legends of the Past', 5),
        *(mission(f'pxp-{short}', f'PXP w/ {name}', 2026, 5, field_game, 'pxp',
                   description=f'{field_clubs}\nTally 2,026 Parallel XP with {full} players.',
                   selector=('club', short))
          for name, full, short in (('Twins', 'Minnesota Twins', 'MIN'), ('Phillies', 'Philadelphia Phillies', 'PHI'))),
        *(mission(f'hits-{is_legend}', label, 10, 10, field_game, 'hits',
                   description=f'{legend_description}\nTally 10 hits with any {noun}.',
                   selector=('legend', (is_legend, legend_names)), provenance='recorded target; local legend classification')
          for is_legend, label, noun in ((True, '10 Hits w/ Legends', 'Legends'),
                                        (False, '10 Hits w/ Flashbacks or Live Series', 'Flashbacks and/or Live Series players'))),
        *(replace(p.moment(f'Field of Dreams: All-Time {name}', '1 GAME',
                           f'Can your Diamond Dynasty squad take on the best {full} players from past and present? Win a 3-inning game to earn program progress!\nThe Twins take on the Phillies in the MLB at Field of Dreams Game on August 13.',
                           20, 'All-Time Teams'), modes=(), difficulty='All-Star', goals=(('WIN', 1),),
                  opponent=club, opponent_clubs=(club,), innings=3)
          for name, full, club in (('Twins', 'Minnesota Twins', 9), ('Phillies', 'Philadelphia Phillies', 18))),
        replace(linked('field-goals', 'Field of Dreams Conquest', 1, 100, 'Conquest',
                       field_conquest, FIELD_MAP),
                progress_label='Complete all Field of Dreams Conquest Goals',
                action_label='View Field of Dreams Conquest'),
    ), subtitle='Earn Roy Halladay!', group_descriptions=(
        ('Legends of the Past', "Complete moments at the Field of Dreams with legends from baseball's past to earn progress in this program.\nField of Dreams © Universal City Studios LLC. All Rights Reserved."),
        (field_game, 'The Minnesota Twins take on the Philadelphia Phillies in the MLB at Field of Dreams game on August 13. Complete missions to earn progress in this program.'),
        ('All-Time Teams', 'Take on the best Minnesota Twins and Philadelphia Phillies of past and present at the Field of Dreams to earn progress in this program.'),
        ('Field of Dreams Conquest', field_conquest),
    ), local_levels=(1,))

    palooza_pack = choice('Pack Palooza Choice Pack',
                          'Choose 1 Diamond player item from the Rare Round of previous Themed Promo content. Items cannot be sold.',
                          mixed(PALOOZA_RARES) + players(wbc, PALOOZA_WBC), 'CPACK_PALOOZA')
    april_pack = replace(pack(product('April Spotlight Pack', 'Contains 1 Diamond Spotlight Series player item.',
                                      'PACK_SPOTLIGHT_APRIL_ANY', draws=players('Spotlight', APRIL_SPOTLIGHT))), no_sell=False)
    wbc_pack = choice('World Baseball Classic Players', 'Choose 1 of 8 Diamond World Baseball Classic series player items.',
                      players(wbc, PALOOZA_WBC_BASE), 'CPACK_WBC_PLAYERS', no_sell=False)
    legend_pack = choice('Legend', 'Choose 1 of 3 Diamond player items.', mixed((
        ('Chipper Jones', 'Last Ride', 87, 'ATL'), ('Ken Griffey Jr.', 'All-Star', 87, 'SEA'),
        ('Roy Halladay', '2nd Half Heroes', 87, 'TOR'),
    )), 'CPACK_LEGEND_DIAMOND', no_sell=False)
    st_pats = choice("St. Patrick's Day",
                     'Choose 1 Diamond player item from one of three tiers: Special Insert (90 OVR) Rare (89 OVR) and Base (87 OVR).',
                     players("St. Patrick's Day", ST_PATS), 'CPACK_STPATRICKSDAY', no_sell=False)
    palooza = p.Program(p.PACK_PALOOZA, 'pack-palooza', 'Pack Palooza', evenly(10, (
        (legend_pack,), (wbc_pack,), (st_pats,), (bunny,), (eggs,), (april_pack,), with_xp(palooza_pack, 5000),
    )), (
        *(mission(stat, name, target, 10, 'Missions', stat, description=f'Tally {target:,} {noun} {with_whom}.')
          for stat, name, target, noun, with_whom in (
              ('wins', 'Wins', 5, 'Wins', 'in any mode'), ('hits', 'Hits', 50, 'hits', 'with any players'),
              ('home_runs', 'Home Runs', 20, 'home runs', 'with any players'),
              ('total_bases', 'Total Bases', 100, 'total bases', 'with any players'),
              ('pxp', 'PXP', 7500, 'Parallel XP', 'with any players'),
              ('innings', 'Innings Pitched', 12, 'innings pitched', 'with any pitchers'),
              ('strikeouts', 'Strikeouts', 21, 'strikeouts', 'with any pitchers'))),
        *moments(PALOOZA_MOMENTS, 'OPTIONAL EXTREME Moments', 25, 'All-Star'),
    ), subtitle='Earn 7 packs!', local_levels=(1, 2, 3, 4, 5, 6), group_descriptions=(
        ('Missions', 'Complete stat and PXP missions to earn progress in this program.'),
        ('OPTIONAL EXTREME Moments', 'Complete all of these OPTIONAL EXTREME moments to complete this program.'),
    ))

    hrd_cards = players(derby, DERBY_CARDS)
    all_star_choices = players(all_star, ALL_STAR_DELUXE)
    all_star_rare = choice('All-Star Game / Home Run Derby / Draft 26',
                           'Choose 1 Red Diamond 2026 MLB Draft, 2026 Home Run Derby, or 2026 All-Star Game player item. Item cannot be sold.',
                           (*hrd_cards[:2], card('Roch Cholowsky', draft, 99, recorded_club='CWS',
                                                catalogue_uuid='158592a56f3f10dd693007b33d8a4862'),
                            *players(draft, DRAFT_CARDS), *all_star_choices[:4]), 'CPACK_RARE_DRAFT_HRD_ASG')
    flewell = card('Nathan Flewelling', 'Spotlight', 97, recorded_club='TB', position='C')
    asg_bat = item('All-Star Game Bat', 2, 'BATSKIN_ALLSTARGAME')
    allstar_series_stats = (
        ('hits', 'Hits', 'hits', 10, 20), ('extra_base_hits', 'XBH', 'extra-base hits', 5, 10),
        ('home_runs', 'HR', 'home runs', 2, 4), ('innings', 'IP', 'innings pitched', 6, 12),
        ('strikeouts', 'Ks', 'strikeouts', 10, 20),
    )
    league_clubs = {league: tuple(club for division, clubs in DIVISIONS if division.startswith(league) for club in clubs)
                    for league in ('AL', 'NL')}
    mp_group, recap_group, asg_collection_group = (
        'MULTIPLAYER Missions', 'BONUS: 2026 MLB All-Star Weekend Recap', 'BONUS: 2026 MLB All-Star Weekend Collections')
    asg = p.Program(p.ALL_STAR_GAME, 'all-star-game', '2026 MLB All-Star Game', evenly(10, (
        (asg_bat,), with_xp(flewell, 1000), (show,) * 3,
        with_xp(card('Michael Wacha', all_star, 96, recorded_club='KC', position='SP'), 1000), (xp(5000),),
        with_xp(card('Raisel Iglesias', all_star, 96, recorded_club='ATL', position='CP'), 1000), (show,) * 3,
        with_xp(card('Justin Wrobleski', all_star, 97, recorded_club='LAD', position='SP'), 1000),
        with_xp(card('Ceddanne Rafaela', all_star, 98, recorded_club='BOS', position='CF'), 1000), (all_star_rare,),
    )), (
        *moments(ALL_STAR_MOMENTS, 'Moments', 6),
        *(mission(f'{group}-{league}', f'2,026 {prefix}PXP w/ {league} players', 2026, 5, group, 'pxp',
                   description=f'Tally 2,026 Parallel XP {"in multiplayer modes " if prefix else ""}with any {full} players.',
                   selector=('clubs', league_clubs[league]), modes=modes)
          if league else mission(
              f'{group}-{stat}', f'{target} {prefix}{label} w/ 2026 All-Star Series', target, 10, group, stat,
              description=f'Tally {target} {noun} {"in multiplayer modes " if prefix else ""}with 2026 All-Star Series players. (Excludes All-Star series{"; Excludes Play vs. Friend and Casual" if prefix else ""})',
              selector=('all_star', True), modes=modes)
          for group, prefix, modes in ((mp_group, 'Multiplayer ', p.MP_MODES), (stats_group, '', p.ANY_MODE))
          for league, full, stat, label, noun, target in (
              ('AL', 'American League', '', '', '', 0), ('NL', 'National League', '', '', '', 0),
              *(('', '', stat, label, noun, mp if prefix else solo)
                for stat, label, noun, mp, solo in allstar_series_stats))),
        *(mission(f'recap-{index}', title, target, 5, recap_group, 'pxp', description=description, selector=selector)
          for index, (title, target, description, selector) in enumerate((
              ('250 PXP w/ any Cody Bellinger', 250,
               'Cody Bellinger is your 2026 MLB All-Star Game MVP! Tally 250 Parallel XP with any Cody Bellinger player item.',
               ('names', ('Cody Bellinger',))),
              ('250 PXP w/ Spotlight Nathan Flewelling', 250,
               'Nathan Flewelling earned 2026 MLB Futures Game MVP honors. Tally 250 Parallel XP with Spotlight Nathan Flewelling (earnable in this program).',
               ('exact', (flewell.value,))),
              ('2,026 PXP w/ 2026 Draft Series', 2026, 'Tally 2,026 Parallel XP with 2026 Draft Series players.', ('series', draft)),
              ('2,026 PXP w/ 2026 Home Run Derby Series', 2026, 'Tally 2,026 Parallel XP with 2026 Home Run Derby Series players.', ('series', derby)),
          ))),
        *(collect(ALL_STAR_COLLECTION_BASE + index, f'all-star-collection-{index}', f'Collect {title}', asg_collection_group,
                  f'Collect {title}, earned in the {source}, to earn additional progress in the 2026 All-Star Game Program.', 10)
          for index, (title, _, _, _, _, source) in enumerate(ALL_STAR_COLLECTIONS)),
    ), subtitle='Earn a no-sell rare choice pack!', group_descriptions=(
        ('Moments', 'Play through moments recapping the biggest moments from the 2026 MLB All-Star Game to earn progress in this program.'),
        (stats_group, 'Complete stat missions to earn progress in this program. 60 program points are earnable in Stat Missons. You do not have to complete all tasks in this program to finish the program.'),
        (recap_group, 'Complete various missions recapping the 2026 All-Star Game Weekend to earn progress in this program. 20 program points are earnable in 2026 All-Star Weekend Recap Missons. You do not have to complete all tasks in this program to finish the program.'),
        (asg_collection_group, 'Collect players earned through 2026 MLB All-Star Weekend content to earn up to 40 additonal bonus points in this program!'),
    ))

    hrd_choice = choice('Home Run Derby 2026',
                        'Choose 1 Red Diamond 2026 Home Run Derby player item from one of three rarity tiers.',
                        hrd_cards, 'CPACK_HRD2026', no_sell=False)
    asg_deluxe = replace(pack(product('Deluxe All-Star Game Pack',
                                      'Contains 1 Red Diamond 2026 All-Star series player item.',
                                      'PACK_ASG2026_DELUXE', draws=all_star_choices)), no_sell=False)
    showdown_description = 'Defeat Ramone Russell in the Final Showdown to earn progress in the 2026 Home Run Derby program!'
    hrd = p.Program(p.HOME_RUN_DERBY, 'home-run-derby', '2026 Home Run Derby', (
        (5, (item('Home Run Derby Bat', 2, 'BATSKIN_HOMERUNDERBY'),)),
        *evenly(10, ((hrd_choice,), (xp(5000),), (asg_deluxe,), (xp(5000),), (hrd_choice,))),
    ), (
        mission('total-bases', 'TB w/ any players', 124, 10, 'Missions', 'total_bases',
                description="Tally 124 total bases with any players to match Jordan Walker's Home Run Derby total: 31 homers."),
        mission('participants', 'PXP w/ 2026 Home Run Derby Participants', 2026, 10, 'Missions', 'pxp',
                description='Tally 2,026 Parallel XP with any version of the 2026 Home Run Derby participants: Junior Caminero, Ben Rice, Jac Caglianone, Willson Contreras, Jordan Walker, Bryce Harper, Kyle Schwarber, & Munetaka Murakami.',
                selector=('names', tuple(name for name, _, _ in DERBY_CARDS))),
        mission('clubs', 'HR w/ 2026 Home Run Derby Teams', 5, 5, 'Missions', 'home_runs',
                description='Tally 5 home runs with players from any team represented in the 2026 Home Run Derby: Rays, Yankees, Royals, Red Sox, Cardinals, Phillies, & White Sox.',
                selector=('clubs', (3, 2, 8, 1, 24, 18, 5))),
        *(mission(f'hr-{series}', f'HR w/ {label} Series', target, 5, 'Missions', 'home_runs',
                   description=f'Tally {target} home runs with any {label} Series players.', selector=('series', series))
          for series, label, target in ((all_star, all_star, 10), (draft, '2026 MLB Draft', 10), (derby, derby, 5))),
        replace(linked('derby-final', '2026 Home Run Derby Showdown', 1, 10, 'Showdown',
                       showdown_description, DERBY_RAID),
                progress_label='Defeat the 2026 Home Run Derby Showdown Final Boss',
                action_label='View 2026 Home Run Derby Showdown'),
    ), subtitle='Earn choice packs!', local_levels=(2, 4, 6), group_descriptions=(
        ('Missions', 'Smash home runs with a variety of players to earn progress in this program.'),
        ('2026 Home Run Derby Showdown', showdown_description),
    ))
    return wbc99, all_time, field, asg, hrd, palooza


HEADLINERS = (
    ('Corey Kluber', 'Milestone', 99, 'NYY'), ('Cool Papa Bell', 'The Negro Leagues', 99, ''),
    ('Hank Thompson', 'Finest', 99, 'SF'), ('Ted Radcliffe', 'The Negro Leagues', 99, ''),
    ('Willard Brown', 'The Negro Leagues', 99, ''), ('Joe Morgan', 'Hall of Fame', 99, 'CIN'),
    ('Cliff Lee', 'Awards', 99, 'CLE'), ('Jered Weaver', 'Milestone', 99, 'LAA'),
    ('Bobby Doerr', 'Hall of Fame', 99, 'BOS'), ('Graig Nettles', 'Awards', 99, 'NYY'),
    ('Dave Parker', 'Awards', 99, 'PIT'), ('Rick Ferrell', 'Hall of Fame', 99, 'BOS'),
    ('Phil Rizzuto', 'Awards', 99, 'NYY'), ('Jonathan Broxton', 'Prime', 99, 'LAD'),
    ('Jeff Suppan', 'Awards', 99, 'STL'), ('Red Schoendienst', 'Signature', 98, 'STL'),
    ('Tony Oliva', 'Awards', 98, 'MIN'), ('Trevor Story', 'Milestone', 97, 'BOS'),
    ('Gary Carter', 'Awards', 96, 'NYM'), ('Matt Chapman', 'Awards', 96, 'SF'),
    ('Steve Finley', 'Awards', 95, 'SD'), ('Iván Rodríguez', 'Awards', 95, 'TEX'),
    ('Andy Pettitte', 'Standout', 94, 'NYY'), ('Adam Jones', 'Awards', 94, 'BAL'),
    ('Jake Arrieta', '2nd Half Heroes', 93, 'CHC'), ('Gil Hodges', 'Awards', 93, 'LAD'),
    ('Ryan Walker', 'Breakout', 92, 'SF'), ('Bobby Abreu', 'Standout', 92, 'PHI'),
    ('Tommy Edman', 'Awards', 91, 'STL'), ('Spencer Strider', 'Rookie', 91, 'ATL'),
    ('Brian Roberts', 'Standout', 90, 'BAL'), ('Mark McGwire', 'All-Star', 90, 'ATH'),
    ('Trevor Hoffman', 'Contributor', 89, 'SD'),
)
PALOOZA_WBC_BASE = (
    ('Shohei Ohtani', 87, 'LAD'), ('Aaron Judge', 87, 'NYY'), ('Manny Machado', 87, 'SD'),
    ('Edwin Díaz', 87, 'LAD'), ('Jarren Duran', 87, 'BOS'), ('Kenley Jansen', 87, 'DET'),
    ('Jazz Chisholm Jr.', 87, 'NYY'), ('Salvador Perez', 87, 'KC'),
)
ST_PATS = (
    ('Mike Trout', 90, 'LAA'), ('Adam Dunn', 89, 'CIN'), ('Kyle Finnegan', 89, 'DET'), ('Wade Boggs', 89, 'BOS'),
    ('James McCann', 87, 'ARI'), ('Whitey Ford', 87, 'NYY'), ("Ryan O'Hearn", 87, 'PIT'),
)
APRIL_SPOTLIGHT = (
    ('Matt Olson', 93, 'ATL'), ('Chase Dollander', 93, 'COL'), ('Ildemaro Vargas', 93, 'ARI'),
    ('Kenley Jansen', 92, 'DET'), ('Jeremiah Jackson', 92, 'BAL'), ('Andy Pages', 92, 'LAD'),
    ('Jordan Walker', 92, 'STL'), ('Xavier Edwards', 92, 'MIA'), ('Willson Contreras', 91, 'BOS'),
    ('Angel Martinez', 91, 'CLE'), ('Sandy Alcantara', 91, 'MIA'), ('Sal Stewart', 91, 'CIN'),
    ('Moises Ballesteros', 90, 'CHC'), ('Liam Hicks', 90, 'MIA'), ('Louis Varland', 90, 'TOR'),
    ('Bryce Elder', 90, 'ATL'), ('Chase DeLauter', 90, 'CLE'), ('Emerson Hancock', 90, 'SEA'),
)
PALOOZA_RARES = (
    ('Larry Walker', 'Vintage', 94, 'COL'), ('Gary Sánchez', 'Vintage', 94, 'NYY'),
    ('Garrett Crochet', 'Vintage', 94, 'BOS'), ('Chase Utley', 'Vintage', 94, 'PHI'),
    ('David Ortiz', 'Mural', 93, 'BOS'), ('Bob Gibson', 'Mural', 93, 'STL'),
    ('José Bautista', 'Mural', 93, 'TOR'), ('Manny Machado', 'Mural', 93, 'SD'),
    ('Sammy Sosa', 'Cityscapes', 92, 'CHC'), ('Max Muncy', 'Cityscapes', 92, 'LAD'),
    ('Jacob Misiorowski', 'Cityscapes', 92, 'MIL'), ('Félix Bautista', 'Cityscapes', 92, 'BAL'),
    ('John Donaldson', 'The Negro Leagues', 91, ''), ('Josh Gibson', 'The Negro Leagues', 91, ''),
    ('Gunnar Henderson', 'Awards', 91, 'BAL'), ('Jacob deGrom', 'Awards', 91, 'NYM'),
    ('Cam Schlittler', 'Egg Hunt', 90, 'NYY'), ('Rafael Devers', 'Egg Hunt', 90, 'SF'),
    ('James Wood', 'Egg Hunt', 90, 'WAS'), ('Ray Durham', 'Egg Hunt', 90, 'CWS'),
    ('Bryan Reynolds', 'Egg Hunt', 90, 'PIT'), ('Austin Riley', 'Egg Hunt', 90, 'ATL'),
    ('Taylor Ward', 'New Threads', 90, 'BAL'), ('Tatsuya Imai', 'New Threads', 90, 'HOU'),
    ('Jorge Polanco', 'New Threads', 90, 'NYM'),
)
PALOOZA_WBC = (
    ('Eugenio Suárez', 89, 'CIN'), ('Bo-gyeong Moon', 89, ''), ('Harry Ford', 89, 'WAS'),
    ('Kensuke Kondoh', 89, ''), ('Andrés Muñoz', 89, 'SEA'), ('Roman Anthony', 89, 'BOS'),
    ('Carlos Santana', 89, ''), ('Junior Caminero', 89, 'TB'),
)
DRAFT_CARDS = (
    ('Vahn Lackey', 98, 'MIN'), ('Jackson Flora', 98, 'SF'),
    ('Derek Curiel', 98, 'PIT'), ('Zion Rose', 98, 'KC'),
)
DERBY_CARDS = (
    ('Jordan Walker', 99, 'STL'), ('Kyle Schwarber', 98, 'PHI'), ('Junior Caminero', 97, 'TB'),
    ('Willson Contreras', 97, 'BOS'), ('Bryce Harper', 96, 'PHI'), ('Munetaka Murakami', 96, 'CWS'),
    ('Jac Caglianone', 96, 'KC'), ('Ben Rice', 96, 'NYY'),
)
ALL_STAR_DELUXE = (
    ('Chris Sale', 97, 'ATL'), ('James Wood', 97, 'WAS'), ('Kevin McGonigle', 97, 'DET'),
    ('Adley Rutschman', 97, 'BAL'), ('Chase Burns', 96, 'CIN'), ('Max Muncy', 96, 'LAD'),
    ('Corbin Carroll', 96, 'ARI'), ('Vladimir Guerrero Jr.', 96, 'TOR'), ('Louis Varland', 96, 'TOR'),
    ('Brandon Marsh', 95, 'PHI'), ('Luis Arraez', 95, 'SF'), ('Pete Crow-Armstrong', 95, 'CHC'),
    ('Drew Rasmussen', 95, 'TB'), ('Riley Greene', 95, 'DET'), ('Max Meyer', 95, 'MIA'),
)
# Known retired players who still have Live or special catalogue entries.
FIELD_LEGENDS = (
    'Albert Pujols', 'Barry Larkin', 'Harold Baines', 'Ryne Sandberg', 'Torii Hunter',
    'Whitey Ford', 'Roy Halladay', 'Adam Ottavino', 'James Paxton', 'Miguel Cabrera',
)
