"""One local Diamond Dynasty pitching Moment."""

import hashlib
import json
import uuid

import dd_progression


GROUP_ID = 26201
SET_ID = 26202
MISSION_ID = 26203
SITUATION_ID = 26204
OPPONENT = 0
STUBS = 100
NAME = 'Record a Strikeout'
DESCRIPTION = 'Strike out the batter with two outs in the ninth.'
TEXTURE = 'MOM_PLAYER_MENU_BKG'
EMPTY_RESULT = {'winning_totals': [], 'losing_totals': []}
AVAILABLE = 2
COMPLETE = 4


def criteria(field):
    prefix, unit = ('Strike out ', ' batter') if field == 'K' else ('Do not allow ', ' run')
    return json.dumps(dict(stat_binder=0, stat_conditions=[
        dict(mode='pitching', field=field, condition='>=', value=1, id=-1,
             pre=prefix, post=unit, post_singular=unit),
    ]))


def options(team_id, *, team_type='custom_team', situation_id=SITUATION_ID):
    gameplay = dict(Balks='Off', Ejections='Off', GuessPitch='Off', HittingDifficulty='0',
                    PitchingDifficulty='0', Injuries='Off', NumInnings=9, PresMode='Fast Play',
                    QuickCounts='Off', Stadium=str(OPPONENT), Time='1100', UmpireClosePlays='On',
                    UmpiringAccuracy='Perfect', Weather='0', BlackAndWhiteMode=False,
                    VideoName='', StrikeZone='On', HotZones='Off')
    start = dict(situationId=situation_id, userCurrentBatter=0, cpuCurrentBatter=0,
                 cpuCurrentPitcher=0, userCurrentPitcher=0, cpuCurrentPitcherIsStarter=True,
                 userCurrentPitcherIsStarter=True, firstBase=-1, secondBase=-1, thirdBase=-1)
    return json.dumps(dict(OptionsList=[
        dict(GameplaySetupData=gameplay, OpponentTeamData=dict(TeamType='mlb_team', TeamId=OPPONENT),
             UsersTeamData=dict(TeamType=team_type, TeamId=team_id, allowLineupEditing=False),
             StartingSituationData=start, DurationData=dict(Type='outs', Value=1)),
    ]))


def mission(node, parent, team_id):
    node(parent, 'SinglesMission', Id=MISSION_ID, GroupId=GROUP_ID, SetsId=SET_ID, Name=NAME,
         Description=DESCRIPTION, Large_Texture=TEXTURE, Order=0, StartDate=0, EndDate=0, Timed='false',
         TimeText='', Repeatable='true', NumGames=1, RewardsXp=0, RewardsStubs=STUBS, RewardsItem=0,
         UnlockCriteriaInitialState=AVAILABLE, UnlockCriteriaType=0, UnlockCriteriaDesc='', UnlockCriteriaDetail='{}',
         WinningCriteriaType=0, WinningCriteriaDetail=criteria('K'), LosingCriteriaType=0,
         LosingCriteriaDetail=criteria('RUNS'), PerGameOptions=options(team_id),
         UserJerseyTeamId=OPPONENT, OppJerseyTeamId=OPPONENT, UserAbbreviation='LOC', OppAbbreviation='BAL')


def contains(params, key, expected):
    return key not in params or str(expected) in str(params[key]).split(',')


def totals(params):
    data = params.get('data', EMPTY_RESULT)
    if isinstance(data, str) and len(data) <= 8192:
        data = json.loads(data)
    if (not isinstance(data, dict) or not set(EMPTY_RESULT) <= set(data)
            or set(data) - {*EMPTY_RESULT, 'bonus_totals'}):
        raise ValueError('invalid Moment totals')
    for rows in data.values():
        if not isinstance(rows, list) or len(rows) > 16:
            raise ValueError('invalid Moment criteria')
        for row in rows:
            if (not isinstance(row, dict) or set(row) != {'id', 'value', 'success'}
                    or type(row.get('id')) is not int
                    or type(row.get('value')) is not int or not 0 <= row['value'] <= 0x7fffffff
                    or type(row.get('success')) not in (int, bool) or row['success'] not in (0, 1)):
                raise ValueError('invalid Moment criterion')
    return data


def settle(dd, progress, params):
    if int(params.get('mission_id', -1)) != MISSION_ID or int(params.get('game_id', -2)) not in (-1, 0):
        raise ValueError('result does not match the local Moment')
    game_uuid = str(params.get('game_uuid', ''))
    outcome = params.get('game_state')
    if str(uuid.UUID(game_uuid)) != game_uuid or outcome not in ('FINISHED', 'QUIT', 'QUIT_ON'):
        raise ValueError('invalid Moment outcome or UUID')
    data = totals(params)
    criteria_state = dict(outcome=outcome, data=data, win=params.get('winning_criteria_achieved'),
                          loss=params.get('losing_criteria_achieved'))
    digest = hashlib.sha256(json.dumps(criteria_state, sort_keys=True).encode()).hexdigest()
    receipts = progress.get('receipts', {})
    if game_uuid in receipts:
        receipt = receipts[game_uuid]
        if receipt['digest'] != digest:
            raise ValueError('conflicting Moment upload')
        return receipt
    if not progress.get('pending'):
        raise ValueError('launch the local Moment before submitting a result')
    won = (outcome == 'FINISHED' and criteria_state['win'] == '-1' and criteria_state['loss'] == ''
           and any(row['id'] == -1 and row['value'] >= 1 and row['success'] for row in data['winning_totals'])
           and not any(row['success'] for row in data['losing_totals']))
    awarded = won and not progress.get('complete', False)
    receipt = dict(won=won, digest=digest, data=data, awarded=awarded)
    progress = dict(progress, pending=False, complete=bool(won or progress.get('complete')),
                    receipts={**receipts, game_uuid: receipt})
    stubs = dd.state.get('solo_stubs', 0) + (STUBS if awarded else 0)
    state = dict(dd.state, moment=progress, solo_stubs=stubs)
    if outcome == 'FINISHED':
        dd_progression.advance(state, dd_progression.GAMEPLAY_XP, dict(strikeouts=int(won), pitching_outs=int(won)))
    dd.save(state)
    return receipt


def reply(dd, response, route, params, node, team_id):
    progress = dd.state.get('moment', {})
    status = COMPLETE if progress.get('complete') else AVAILABLE
    method = route.rsplit('.', 1)[-1]
    if method == 'get_checksum':
        content = json.dumps([GROUP_ID, SET_ID, MISSION_ID, NAME, DESCRIPTION, TEXTURE,
                              AVAILABLE, options(team_id), criteria('K'), criteria('RUNS')])
        node(response, 'Checksum', value=hashlib.sha256(content.encode()).hexdigest())
    elif method == 'get_groups_list':
        node(response, 'SinglesMissionGroups', ids=GROUP_ID)
    elif method == 'view_groups':
        groups = node(response, 'SinglesMissionGroups')
        if contains(params, 'group_ids', GROUP_ID):
            node(groups, 'Group', id=GROUP_ID, name='Local Moments', Description=DESCRIPTION,
                 textureLarge=TEXTURE, textureSmall=TEXTURE, order=0, unlockCriteriaInitialState=AVAILABLE,
                 unlockCriteriaType=0, unlockCriteriaDesc='', unlockCriteriaDetail='{}',
                 TimeText='', EndDate=0)
    elif method == 'view_group_progress':
        node(node(response, 'SinglesGroupProgress'), 'Group', group_id=GROUP_ID, state=status)
    elif method == 'view_set_progress':
        node(node(response, 'SinglesSetProgress'), 'Set', set_id=SET_ID, state=status)
    elif method == 'view_sets':
        if contains(params, 'group_ids', GROUP_ID):
            node(node(response, 'SinglesMissionGroup'), 'Set', Id=SET_ID, GroupId=GROUP_ID,
                 Name='Pitching', Description=DESCRIPTION, TextureLarge=TEXTURE, TextureSmall=TEXTURE,
                 Order=0, NumGames=1, UnlockCriteriaInitialState=AVAILABLE, UnlockCriteriaType=0,
                 UnlockCriteriaDesc='', UnlockCriteriaDetail='{}', TimeText='', EndDate=0)
    elif method in ('view_missions', 'view_missions_by_ids'):
        field, expected = ('set_ids', SET_ID) if method == 'view_missions' else ('moment_ids', MISSION_ID)
        if contains(params, field, expected):
            mission(node, node(response, 'SinglesMissionSet', set_id=SET_ID), team_id)
    elif method == 'view_progress':
        parent = node(response, 'SinglesMissionProgress')
        if contains(params, 'mission_ids', MISSION_ID):
            node(parent, 'Mission', mission_id=MISSION_ID, state=status, games_completed=0,
                 data=json.dumps(EMPTY_RESULT))
    elif method == 'view_situations':
        if contains(params, 'situation_ids', SITUATION_ID):
            situation = dict(version=1, name=NAME, inning=9, inningIsTop=True, scoreCPU=0, scoreUser=1,
                             userIsHome=True, balls=0, strikes=2, outs=2, runnerOnFirst=False,
                             runnerOnSecond=False, runnerOnThird=False)
            node(response, 'Situation', id=SITUATION_ID, data=json.dumps(situation))
    elif method == 'view_teams':
        if not contains(params, 'team_ids', team_id) or 'raid_team_id' in params:
            return False
        if not progress.get('pending'):
            dd.save(dict(dd.state, moment=dict(progress, pending=True, attempt=progress.get('attempt', 0) + 1)))
        dd.view_team(response)
        response.find('arena_team').attrib.update(use_dh='true', jersey_team_id=str(OPPONENT))
    elif route == 'raids.start_node' and not params and progress.get('pending'):
        node(response, 'raid', started=1)
    elif method == 'score_post':
        receipt = settle(dd, progress, params)
        node(response, 'SinglesMissionProgress', state=4 if receipt['won'] else 0,
             games_completed=int(receipt['won']), data=json.dumps(receipt['data']), result_bzyyv77=0)
    elif method == 'reset_mission' and int(params.get('mission_id', -1)) == MISSION_ID:
        if progress.get('pending'):
            dd.save(dict(dd.state, moment=dict(progress, pending=False)))
    else:
        return False
    return True
