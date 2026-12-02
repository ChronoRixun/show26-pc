import unittest
from copy import deepcopy

import dd_programs as programs


class ProgramContentTest(unittest.TestCase):
    def test_recorded_track_sizes_and_rotations(self):
        expected = {'wbc': (20, 100), 'finest2': (12, 100), 'topps': (8, 40),
                    'retro': (5, 50), 'spooky': (20, 100), 'captains': (5, 25),
                    'moonshot': (20, 200), 'multiplayer': (71, 350000)}
        self.assertEqual({p.key: (len(p.levels), p.levels[-1][0])
                          for p in programs.PROGRAMS.values()}, expected)
        self.assertEqual(len(programs.PACK_RULES[programs.WS_REWIND].rounds[0][1]), 18)
        self.assertEqual(len(programs.PACK_RULES[programs.DELUXE].rounds[0][1]), 12)

    def test_verified_credit_and_replay_pay_repeat_cycles_once(self):
        program = programs.PROGRAMS[programs.WBC]
        repeatable = next(task for task in program.tasks if task.repeatable)
        state = {}
        programs.credit(None, state, program, 'game-1', {repeatable.key: 4000 * 3})
        self.assertEqual(state['dd_programs'][str(program.id)]['points'], 8)
        self.assertEqual(len(state['packs']), 2)
        snapshot = deepcopy(state)
        programs.credit(None, state, program, 'game-1', {repeatable.key: 4000 * 3})
        self.assertEqual(state, snapshot)
        programs.credit(None, state, program, 'game-2', {repeatable.key: 2000 * 3})
        self.assertEqual(state['dd_programs'][str(program.id)]['points'], 12)
        self.assertEqual(len(state['packs']), 2)
        self.assertEqual(len(state['owned_items']), 1)

    def test_multiplayer_wheel_pays_each_crossed_cycle_once(self):
        program = programs.PROGRAMS[programs.FOREVER]
        state = {}
        repeatable = next(task for task in program.tasks if task.repeatable)
        credits = {repeatable.key: repeatable.target * repeatable.scale * 41}
        programs.credit(None, state, program, 'verified-forever-1', credits)
        saved = programs.saved_program(state, program)
        self.assertEqual((saved['points'], len(saved['tiers']), saved['bonus']), (410000, 71, 2))
        # Nine card tiers contribute 90,000 XP, crossing three existing XP Path Stubs rewards.
        self.assertEqual(state['progression']['xp'], 90000)
        self.assertEqual(state['program_stubs'], 2500)
        snapshot = deepcopy(state)
        programs.credit(None, state, program, 'verified-forever-1', credits)
        self.assertEqual(state, snapshot)


import json
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import dd_affinity as affinity
import dd_economy as economy
import olserver as ol
from dd import TEAM_ID, DiamondDynasty, load_catalogue, load_clubs, load_players
from test_game_report import fixture


class ProgramProtocolTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        players = load_players(ol.ROSTER_SOURCE)
        cls.catalogue = load_catalogue(ol.ROSTER_SOURCE, players=players)
        cls.clubs = load_clubs(ol.ROSTER_SOURCE, players)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'profile.json'
        self.restart()
        self.call('arena_team.create', name='Local')

    def restart(self):
        self.dd = DiamondDynasty(self.path, self.catalogue, self.clubs)

    def call(self, route, **params):
        return ET.fromstring(self.dd.reply(route, params))

    def test_program_tabs_and_recorded_rewards(self):
        view = self.call('program.list', program_group_id=10002)
        names = [row.get('name') for row in view.findall('programs/program')]
        self.assertEqual(len(names), 8)
        self.assertEqual(names[0], 'Forever Moonshot Event')
        self.assertEqual(names[-1], 'Starter')
        affinity_rows = self.call('program.list', program_group_id=10015, team_id=4)
        self.assertEqual([row.get('name') for row in affinity_rows.findall('programs/program')],
                         ['Toronto Blue Jays', 'Blue Jays #1 Fan'])
        for tab in (programs.PLAYER, programs.SPOTLIGHT, programs.LEGACY):
            rows = self.call('program.list_filtered', program_group_id=tab).findall('programs/program')
            self.assertFalse(rows)
        active = self.call('program.find_active', program_group_name='Multiplayer').find('program')
        self.assertEqual(active.get('id'), str(programs.FOREVER))
        view = self.call('program.view', program_id=programs.FOREVER).find('program')
        self.assertEqual(view.get('max_bonus_tickets'), '30000')
        self.assertEqual(view.find("rewards/reward[@level='67']/item").get('quantity'), '2')
        options = view.findall("rewards/reward[@level='11']/item/item_exclusives/item_exclusive")
        self.assertEqual(len(options), 18)
        self.assertEqual(sum(int(row.get('rank')) >= 95 for row in options), 12)
        self.assertEqual([row.get('name') for row in options[:2]], ['Byron Buxton', 'Bryce Harper'])
        self.assertEqual(view.find('.//goal/where_to_play/mode').get('name'), '1 vs 1 Ranked')
        retro = self.call('program.view', program_id=programs.RETRO).find('program')
        self.assertEqual(retro.find('rewards/reward/extras/extra').get('type_index'), '2')

    def test_nested_deluxe_and_multiround_choice_replay(self):
        state = deepcopy(self.dd.state)
        deluxe_id = economy.give_packs(state, programs.DELUXE, no_sell=True)
        uniform_id = economy.give_packs(state, programs.WBC_UNIFORMS, no_sell=True)
        self.dd.save(state)
        card_id = self.call('inventory.draft_pack_open', item_id=deluxe_id).find('draft/picks_current/item').get('id')
        args = dict(item_draft_pack_id=deluxe_id, current_round=0, item_pick_ids=card_id)
        result = self.call('inventory.draft_pack_submit_picks', **args)
        claimed_pack = result.find('draft/picks_previous/item').get('granted_pack_id')
        self.assertEqual(self.dd.state['packs'][claimed_pack]['product'], int(card_id))
        saved = self.path.read_bytes()
        self.restart()
        self.call('inventory.draft_pack_submit_picks', **args)
        self.assertEqual(self.path.read_bytes(), saved)
        reveal = self.call('inventory.open_pack', item_id=claimed_pack).findall('items/item')
        self.assertEqual(len(reveal), 1)
        self.assertEqual(reveal[0].get('no_sell'), '1')
        saved = self.path.read_bytes()
        self.restart()
        self.call('inventory.open_pack', item_id=claimed_pack)
        self.assertEqual(self.path.read_bytes(), saved)
        next_round = self.call('inventory.draft_pack_open', item_id=uniform_id).find('draft')
        for index in range(2):
            options = next_round.findall('picks_current/item')
            self.assertEqual((len(options), next_round.get('picks_total')), (20, '2'))
            args = dict(item_draft_pack_id=uniform_id, current_round=index,
                        item_pick_ids=','.join(option.get('id') for option in options[:2]))
            next_round = self.call('inventory.draft_pack_submit_picks', **args).find('draft')
            saved = self.path.read_bytes()
            self.restart()
            self.call('inventory.draft_pack_submit_picks', **args)
            self.assertEqual(self.path.read_bytes(), saved)
        self.assertEqual(len(next_round.findall('picks_previous/item')), 4)
        self.assertNotIn(uniform_id, self.dd.state['packs'])

    def test_toronto_moment_launch_and_tier_replay(self):
        moment = next(m for m in affinity.MOMENTS if m.task.name == 'Flip the Script')
        mission = self.call('singles_mission.view_missions_by_ids', moment_ids=moment.id).find(
            'SinglesMissionSet/SinglesMission')
        conditions = json.loads(mission.get('WinningCriteriaDetail'))['stat_conditions']
        self.assertEqual([(row['field'], row['value']) for row in conditions], [('H', 1)])
        actor = conditions[0]['id']
        self.assertIn(actor, self.dd.cards)
        upload = dict(mission_id=moment.id, game_uuid='dd202612-0030-4000-9000-000000000001',
                      game_id=-1, game_state='FINISHED',
                      data=dict(winning_totals=[dict(id=actor, value=1, success=True)], losing_totals=[]))
        with self.assertRaises(economy.DDRequestError):
            self.call('singles_mission.score_post', **upload)
        roster = self.call('singles_mission.view_teams', team_ids=moment.team_id)
        self.assertEqual(roster.find('arena_team').get('id'), str(moment.team_id))
        self.assertEqual(len(roster.findall('arena_players/arena_player')), 26)
        self.call('singles_mission.score_post', **upload)
        saved = programs.saved_program(self.dd.state, moment.program)
        self.assertEqual(saved['points'], 10000)
        self.assertEqual(saved['tiers'], [2500, 5000, 10000])
        contents = self.path.read_bytes()
        self.restart()
        self.call('singles_mission.score_post', **upload)
        self.assertEqual(self.path.read_bytes(), contents)

    def report(self, side, sub_mode, game_uuid, *, cpu_owner=0):
        other = 'away' if side == 'home' else 'home'
        item = self.dd.state['squad']['lineup'][0][0]
        card = self.dd.cards[item]
        program = affinity.TRACKS[card.team]
        record = dict(game_uuid=game_uuid, game_type='ARENA', outcome='FINISHED', scheduled=1,
                      sub_mode=sub_mode, teams={side: TEAM_ID, other: 0},
                      players={side: ol.ACCOUNT_ID, other: cpu_owner},
                      line_score={side: {'1': 1}, other: {'1': 0}},
                      totals={side: dict(hits=15, runs=1, errors=0), other: dict(hits=0, runs=0, errors=0)},
                      card_stats={side: {item: {'hits': 15}, 99999999: {'hits': 500}}})
        return record, program

    def check_replay(self, record, program):
        self.assertEqual(programs.saved_program(self.dd.state, program)['points'], 5000)
        saved = self.path.read_bytes()
        self.restart()
        self.assertEqual(self.dd.record_cpu_report(record, 'upload', ol.ACCOUNT_ID, ol.USER_NAME, 2), 'duplicate')
        self.assertEqual(self.path.read_bytes(), saved)

    def test_cpu_settlement_pays_affinity_once(self):
        record, program = self.report('home', 3, 'dd202612-0031-4000-9000-000000000001')
        self.call('arena_squad.get_loading_screen', home_team_id=TEAM_ID, away_team_id=0)
        self.assertEqual(self.dd.record_cpu_report(record, 'upload', ol.ACCOUNT_ID, ol.USER_NAME, 1), 'accepted')
        self.check_replay(record, program)

    def test_conquest_staged_result_pays_affinity_once_after_restart(self):
        record, program = self.report('away', 9, 'dd202612-0031-4000-9000-000000000002')
        challenge = self.call('arena_quests.view_challenges').find('challenges/challenge')
        self.call('arena_quests.update_active', challenge_id=challenge.get('id'))
        self.call('arena_quests.challenge_team_view', terr_id_from=107, terr_id_to=108)
        self.call('game_option.view', game_type='ARENACONQ')
        self.assertEqual(self.dd.record_cpu_report(record, 'upload', ol.ACCOUNT_ID, ol.USER_NAME, 1), 'awaiting fight')
        self.restart()
        self.call('arena_quests.fight', terr_from=107, terr_id=108, action=1, skill_level=4, uuid=record['game_uuid'])
        self.check_replay(record, program)

    def test_mini_seasons_settlement_pays_affinity_once(self):
        record, program = self.report('home', 6, 'dd202612-0031-4000-9000-000000000003', cpu_owner=21007)
        challenge = self.call('arena_mini_season.view_challenges').find('challenge')
        self.call('arena_mini_season.enter', start_new=1, goal_id=challenge.get('mission_id'))
        self.call('arena_mini_season.start_game', run_id=1)
        self.assertEqual(self.dd.record_cpu_report(record, 'upload', ol.ACCOUNT_ID, ol.USER_NAME, 1), 'accepted')
        self.check_replay(record, program)

    def test_multiplayer_tasks_do_not_progress_in_solo(self):
        record, _ = self.report('home', 3, 'dd202612-0031-4000-9000-000000000004')
        record['totals']['home']['hits'] = 50
        self.call('arena_squad.get_loading_screen', home_team_id=TEAM_ID, away_team_id=0)
        self.dd.record_cpu_report(record, 'upload', ol.ACCOUNT_ID, ol.USER_NAME, 1)
        self.assertEqual(programs.saved_program(self.dd.state, programs.PROGRAMS[programs.FINEST2])['points'], 10)
        for identifier in (programs.MOONSHOT, programs.FOREVER):
            self.assertEqual(programs.saved_program(self.dd.state, programs.PROGRAMS[identifier]), {})

    def test_v12_card_stats_reconcile_and_drop_malformed_extension(self):
        import struct

        tail = ol.Writer()
        for _ in (0, 1):
            tail.raw(bytes(8)).u8(5).raw(bytes(20)).u8(7).raw(bytes(28)).raw(bytes(4))
        for _ in range(3):
            tail.string('').raw(bytes(12))
        for _ in (0, 1):
            tail.string('').raw(bytes(12))
            for _ in range(3):
                tail.u8(9).raw(bytes(36))
            tail.u32(0).raw(bytes(24)).u32(0).u32(0).u32(0).string('').raw(bytes(20)).u32(0)
        tail.raw(bytes(49)).string('').string('')
        for team, item, count, runs in ((TEAM_ID, 123, 2, 1), (0, 456, 0, 0)):
            tail.u32(1).raw(struct.pack('<iiQi', item, -1, team, item)).raw(bytes(36)).string('')
            batting = [0] * 46
            batting[5], batting[8], batting[13] = count, runs, count
            tail.raw(struct.pack('<17h29B', *batting)).raw(bytes(66)).string('')
        data = fixture() + bytes(tail.b)
        report = ol.decode_cpu_report(data)
        self.assertEqual(report['card_stats']['home'][123]['hits'], 2)
        self.assertNotIn('wins', report['card_stats']['home'][123])
        self.assertEqual(report['trailing_bytes'], len(tail.b))
        self.assertEqual(ol.decode_cpu_report(data[:-1])['card_stats'], {})


class ProgramLoopbackTest(unittest.IsolatedAsyncioTestCase):
    async def test_exchange_and_starter_tier_share_a_replayable_tls_receipt(self):
        import asyncio
        import ssl

        from dd_exchanges import STARTER_EXCHANGE
        from dd_progression import STARTER

        catalogue = load_catalogue(ol.ROSTER_SOURCE)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'profile.json'
            dd = DiamondDynasty(path, catalogue)
            dd.reply('arena_team.create', {'name': 'Step 9'})
            base = dd.base_owned(dd.state)
            cards = [card.item for card in dd.cards.values()
                     if card.item not in base and card.rank <= 60 and not card.imported][:3]
            state = deepcopy(dd.state)
            for card in cards:
                economy.give_item(state, card)
            dd.save(state)
            arguments = dict(mission_id=STARTER_EXCHANGE, item_ids=','.join(map(str, cards)), item_qtys='1,1,1')
            logs = []
            trust = ssl.create_default_context(cafile=str(ol.CERTS / 'ca.pem'))
            saved = None
            for _ in range(2):
                profile = DiamondDynasty(path, catalogue)
                server = await ol.start_binary(logs.append, port=0, dd=profile)
                async with server:
                    port = server.sockets[0].getsockname()[1]
                    reader, writer = await asyncio.open_connection('127.0.0.1', port, ssl=trust)
                    buffer = bytearray()
                    requests = (
                        ('program.list_filtered', {'program_group_id': programs.THEMED}),
                        ('mission.view_exchange', {'mission_id': STARTER_EXCHANGE}),
                        ('mission.advance', arguments),
                        ('program.view', {'program_id': STARTER}),
                    )
                    try:
                        for seq, (name, params) in enumerate(requests, 1):
                            body = ol.Writer().u32(seq).string(name).string(json.dumps(params))
                            writer.write(ol.chunk(ol.frame('olServiceRequest', body)))
                            await writer.drain()
                            message, answer = await asyncio.wait_for(ol.read_frame(reader, buffer), 2)
                            self.assertEqual(message, ol.IDS['olServiceResponse'])
                            reply = ol.Reader(answer)
                            self.assertEqual((reply.u32(), reply.string()), (seq, name))
                            document = ET.fromstring(reply.string())
                            self.assertEqual(document.findtext('status/id'), '0')
                            result = document.find('response')
                            if name == 'mission.advance':
                                self.assertEqual(result.find('advancement_results').get('exchange_points'), '300')
                            elif name == 'program.view':
                                track = result.find('program')
                                self.assertEqual(track.get('tickets_earned'), '5')
                                self.assertEqual(track.get('xp_earned_apao34n_'), '5')
                                self.assertEqual(track.get('reward_unlocks_aaaa0aaa_yvx'), '3')
                                self.assertEqual(track.find('rewards/reward/item').get('id'), '542001')
                                self.assertEqual(track.find('rewards/reward/extras/extra').get('type_index'), '1')
                                self.assertEqual(len(track.findall("rewards/reward[@is_claimed='1']")), 3)
                    finally:
                        writer.close()
                        await writer.wait_closed()
                current = path.read_bytes()
                if saved is not None:
                    self.assertEqual(current, saved)
                saved = current
            self.assertEqual(economy.wallet(profile.state), 5200)
            self.assertEqual(sum('olServiceRequest mission.advance' in line for line in logs), 2)
