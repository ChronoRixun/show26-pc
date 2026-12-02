"""Calculate native gameplay XP for supported solo Diamond Dynasty reports."""

import re


ROOKIE = re.compile(r'(?:^|\^n\^)Hitting Difficulty is Rookie\.(?:\^n\^|$)')
UNVERIFIED_PLAYS = re.compile(
    r'\b(?:caught stealing|out stealing|picked off|hit by (?:a )?pitch|HBP|'
    r'intentional(?:ly)? walk(?:ed)?|intentional base on balls)\b', re.IGNORECASE,
)


def _team_batting(cards):
    # The v12 card parser omits lanes that disagree with the team totals.
    fields = ('plate_appearances', 'hits', 'home_runs', 'doubles', 'triples',
              'runs', 'walks', 'stolen_bases')
    counts = {}
    for field in fields:
        values = [card.get(field) for card in cards.values()]
        if not values or any(type(value) is not int or value < 0 for value in values):
            return None
        counts[field] = sum(values)
    if (counts['hits'] + counts['walks'] > counts['plate_appearances']
            or counts['home_runs'] + counts['doubles'] + counts['triples'] > counts['hits']):
        return None
    return counts


def report_xp(report, side):
    """Return native Rookie gameplay credit, or None when it cannot be derived."""
    if (report.get('version') != 12 or report.get('game_type') != 'ARENA'
            or report.get('sub_mode') not in (3, 6, 7) or report.get('outcome') != 'FINISHED'):
        return None
    log = report.get('log', '')
    if not ROOKIE.search(log) or UNVERIFIED_PLAYS.search(log):
        return None
    other = 'home' if side == 'away' else 'away'
    cards = report.get('card_stats', {})
    totals = report['totals']
    own = _team_batting(cards.get(side, {}))
    opponent = _team_batting(cards.get(other, {}))
    if own is None or opponent is None:
        return None
    for team_side, counts in ((side, own), (other, opponent)):
        if any(counts[field] != totals[team_side][field] for field in ('hits', 'runs')):
            return None
    if own['hits'] and 'Perfect Contact Hits' in log:
        # The report supplies a combined perfect-contact list, without a reliable team key.
        return None
    stats = report.get('progress_stats', {})
    pitching_outs = stats.get(side, {}).get('pitching_outs')
    strikeouts = stats.get(other, {}).get('batter_strikeouts')
    own_strikeouts = stats.get(side, {}).get('batter_strikeouts')
    if any(type(value) is not int or value < 0 for value in (pitching_outs, strikeouts, own_strikeouts)):
        return None
    if (strikeouts > min(pitching_outs, opponent['plate_appearances'])
            or own_strikeouts > own['plate_appearances']
            or sum(card.get('pitching_outs', -1) for card in cards[side].values()) != pitching_outs
            or sum(card.get('strikeouts', -1) for card in cards[side].values()) != strikeouts):
        return None

    # Native universal-profile grant definitions. Home runs have their own grant
    # and are omitted from the doubles/triples grant on either side.
    batting = (15 * own['plate_appearances'] + 50 * own['hits']
               + 40 * (own['doubles'] + own['triples']) + 150 * own['home_runs']
               + 100 * own['runs'] - 30 * own_strikeouts + 75 * own['stolen_bases'])
    defense = (15 * opponent['plate_appearances'] - 20 * opponent['hits']
               - 10 * (opponent['doubles'] + opponent['triples']) - 30 * opponent['home_runs']
               + 75 * pitching_outs + 30 * strikeouts)
    return max(0, batting + defense)
