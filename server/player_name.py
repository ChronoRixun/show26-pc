"""The local Play name as represented by the PS5 online ID field."""

import re


LOCAL_NAME_ENV = 'APS5_LOCAL_NP_NAME'


def validated_player_name(value):
    return value if re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{2,15}', value) else None
