"""Mini Seasons goal progress and atomic reward settlement."""

import re
from collections import Counter

import dd_programs as programs
from dd_mini_catalog import CLASSIC_GOAL, SKILLS
from dd_progression import mutable_inventory


DIFFICULTY = re.compile(r'(?:^|\^n\^)Hitting Difficulty is ([^^\r\n]+)(?=\^n\^|$)')
MILESTONES = frozenset(('qualify', 'quarterfinal', 'semifinal', 'final', 'champion'))


def skill_label(value):
    return next((skill for skill in SKILLS if skill.casefold() == str(value).casefold()), None)


def match_skill(report):
    matches = DIFFICULTY.findall(report.get('log', ''))
    if len(matches) == 1:
        return skill_label(matches[0]) or skill_label(matches[0].removesuffix('.')) or 'Rookie'
    return 'Rookie'


def eligible(dd, card, selector):
    kind, values = selector
    if kind == 'items':
        return card.item in values
    if kind == 'positions':
        return card.fields()['display_position'] in values
    if kind == 'hitter_range':
        return card.position > 0 and values[0] <= card.rank <= values[1]
    if kind == 'pitcher_max':
        return card.position == 0 and card.rank <= values
    return programs.matches(dd, card, selector)


def verified_counts(rows, stat):
    return sum(max(0, programs.appearance_units(row, stat)) for row in rows)


def record_goals(dd, run, season, report, side, reached, skill):
    from dd import ids

    other = 'away' if side == 'home' else 'home'
    totals = report['totals']
    stats = report.get('progress_stats', {})
    allowed = set(ids(run['squad']))
    appearances = {int(item): row for item, row in report.get('card_stats', {}).get(side, {}).items()
                   if int(item) in allowed and int(item) in dd.cards}
    aggregate = dict(stats.get(side, {}), hits=totals[side]['hits'], runs=totals[side]['runs'],
                     strikeouts=stats.get(other, {}).get('batter_strikeouts', 0),
                     wins=int(totals[side]['runs'] > totals[other]['runs']), games=1)
    aggregate.update({f'wins:{level}': aggregate['wins'] for level in SKILLS[:SKILLS.index(skill) + 1]})
    for stat in ('rbi', 'stolen_bases', 'on_base', 'pxp'):
        aggregate[stat] = verified_counts(appearances.values(), stat)
    units = run.setdefault('goal_units', {})
    for goal in season.goals:
        key = str(goal.id)
        current = units.get(key, 0)
        if goal.stat in MILESTONES:
            after = max(current, int(goal.stat in reached))
        elif goal.selector:
            rows = (row for item, row in appearances.items() if eligible(dd, dd.cards[item], goal.selector))
            after = current + verified_counts(rows, goal.stat)
        else:
            after = current + max(0, aggregate.get(goal.stat, 0))
        units[key] = after if goal.repeat == 'cycle' else min(after, goal.target * goal.scale)
    return aggregate


def completions(run, goal):
    if goal.id == CLASSIC_GOAL and 'goal_units' not in run and run.get('results'):
        return 1
    claims = run.get('once_goals' if goal.repeat == 'once' else 'season_goals', {})
    return claims.get(str(goal.id), 0)


def grant_goals(dd, state, run, season):
    """Commit rewards to a candidate save and record each earned threshold."""
    units = run.get('goal_units', {})
    awarded = []
    for goal in season.goals:
        key = str(goal.id)
        prior = completions(run, goal)
        reached = units.get(key, 0) // (goal.target * goal.scale)
        reached = reached if goal.repeat == 'cycle' else min(reached, 1)
        if reached <= prior:
            continue
        claims = run.setdefault('once_goals' if goal.repeat == 'once' else 'season_goals', {})
        claims[key] = reached
        if not awarded:
            mutable_inventory(state)
        for _ in range(reached - prior):
            for reward in goal.rewards:
                if reward.kind == 'stubs':
                    state['solo_stubs'] = state.get('solo_stubs', 0) + reward.value
                else:
                    programs.grant(dd, state, reward)
                if reward.kind == 'xp':
                    run['earned_xp'] = run.get('earned_xp', 0) + reward.value
            awarded.append(goal.id)
    return awarded


def reward_totals(dd, goals):
    totals = {'xp': 0, 'stubs': 0, 'packs': 0, 'cards': 0}
    for goal in goals:
        for reward in goal.rewards:
            if reward.kind in ('xp', 'stubs'):
                totals[reward.kind] += reward.value
            elif reward.kind == 'pack':
                totals['packs'] += 1
            elif reward.kind == 'card' or reward.value in dd.cards:
                totals['cards'] += 1
    return totals


def emit_missions(dd, parent, node, season, run):
    completed = {goal.id: completions(run, goal) for goal in season.goals}
    totals = reward_totals(dd, season.goals)
    units = run.get('goal_units', {})
    missions = node(parent, 'missions', num_complete=sum(count > 0 for count in completed.values()),
                    total_xp=totals['xp'], total_stubs=totals['stubs'], total_packs=totals['packs'],
                    total_player_cards=totals['cards'], total_items=totals['packs'] + totals['cards'],
                    earned_xp=run.get('earned_xp', 0), ms__aadabexac__p=len(season.goals))
    for goal in season.goals:
        earned = completed[goal.id]
        progress = units.get(str(goal.id), 0) // goal.scale
        if earned:
            progress = (progress % goal.target or goal.target) if goal.repeat == 'cycle' else goal.target
        rewards = [reward for reward in goal.rewards if reward.kind not in ('xp', 'stubs')]
        row = node(missions, 'mission', id=goal.id, name=goal.name, description=goal.description,
                   is_complete=int(earned > 0), current_progress=min(progress, goal.target),
                   max_progress=goal.target, has_item=int(bool(rewards)),
                   stubs_amount=sum(reward.value for reward in goal.rewards if reward.kind == 'stubs'),
                   xp_amount=sum(reward.value for reward in goal.rewards if reward.kind == 'xp'),
                   is_repeatable=int(goal.repeat != 'once'), repeat_scope=goal.repeat,
                   completions=earned, item_count=len(rewards))
        if rewards:
            counts = Counter(rewards)
            first, *other = counts
            primary = programs.reward_face(dd, node, row, first, quantity=counts[first])
            row.set('item_id', primary.get('id'))
            extras = node(row, 'additional_rewards')
            faces = [primary]
            for reward in other:
                faces.append(programs.reward_face(dd, node, extras, reward, quantity=counts[reward]))
            if other:
                # The native goal panel draws one item. List mixed rewards in the visible description.
                labels = [face.get('name') if face.get('quantity') == '1'
                          else f"{face.get('quantity')} x {face.get('name')}" for face in faces]
                row.set('description', f"{goal.description} Earn {' and '.join(labels)}.")
        else:
            row.set('item_id', '0')
            node(row, 'item', id=0, type_id=0, name='', texture_name='')
