"""Metadata compatibility for the PPSA30630 01.018.000 reference dump."""

import hashlib
import json
import math
import re
import struct


AMPR_INDEX = 'ampr_emu.index'
PARAM = 'sce_sys/param.json'
PLAYGO = 'sce_sys/playgo-chunk.dat'
PARAM_MAX_BYTES = 1024 * 1024
PLAYGO_MAX_BYTES = 1024 * 1024
PLAYGO_COUNT_OFFSET = 0x0A
PLAYGO_CHUNK_COUNT = 2
PLAYGO_MIN_PACKAGE_CHUNKS_ENV = 'APS5_PLAYGO_MIN_PACKAGE_CHUNKS'
PLAYGO_SIZE = 0x1D0
METADATA_LIMITS = {PARAM: PARAM_MAX_BYTES, PLAYGO: PLAYGO_MAX_BYTES}
UNREAD_METADATA = {AMPR_INDEX: 'not read by this runtime'}

# AppMetadata and the Kyty SystemContent shim both consume these fields.
PARAM_RUNTIME_FIELDS = {
    'titleId': 'PPSA30630',
    'contentVersion': '01.018.000',
    'contentId': 'UP9000-PPSA30630_00-MLBTHESHOW26SHIP',
    'applicationCategoryType': 0,
    'attribute': 536870912,
    'attribute3': 4194388,
    'downloadDataSize': 1024,
    **{f'userDefinedParam{i}': 0 for i in range(1, 5)},
}
PARAM_RUNTIME_TITLE = 'MLB® The Show™ 26'

# Canonical value digests identify changed package fields for the prepare receipt.
# The runtime checks above and below determine compatibility.
PARAM_PACKAGE_FIELDS = {
    'addcont': '86fe8bc2a969588b5a342492ea8e77256773c8deb2ee8f6f5e65161ff8a9d699',
    'ageLevel': '2914ad21005cc54241daef6e3d185a32c341121f819b8e3929d4306036b98e00',
    'applicationDrmType': 'cb2842d6687d19c69a6c0d4eb6a0f1af02951cef170de56ab331046ea5baac08',
    'attribute2': '5feceb66ffc86f38d952786c6d696c79c2dbc239dd4e91b46729d73a27fb57e9',
    'attribute4': '5feceb66ffc86f38d952786c6d696c79c2dbc239dd4e91b46729d73a27fb57e9',
    'conceptId': 'd34708ec03995dc2797fbcd32965f7fd2b01f42934ce0c296e2a3e03d6eefb77',
    'contentBadgeType': '6b86b273ff34fce19d6b804eff5a3f5747ada4eaa22f1d49c01e52ddb7875b4b',
    'gameIntent': '9f510293b16ac78871dcf56a9221d983945a2447333b59803e987bc97687f8ed',
    'localizedParameters': 'f3140e86f83bfc0ec126577c91d2c7c8b102142527dafdbbdd237c4ada4dc28a',
    'masterVersion': 'c5a3009834d0cd339a3a409365fa99f6e032bbbf9905014dd67f721fecc6edb4',
    'originContentVersion': '6a3e6f109b82af7d8541ba926a452416fab92e92c91291b9f3b4b63f49d01a19',
    'pubtools': 'aaf77ba1af0092abcca0d5c2560746bde811ac7e93106bb413ff7efe1796bd02',
    'requiredSystemSoftwareVersion': '8c8acadd344826082fdfd6634aa2a47cc01fad7e5c4b1d778b0c97fe660dbbb0',
    'sdkVersion': '107e2b4e5aa23641866bde5ccdade1d969e3b460071795e06f6f802890cc0a53',
    'targetContentVersion': '77a5367e3d00d5ec25f6b642b9869a9cb3f7016092cb062feaa2ca198a3521a1',
    'versionFileUri': '7c4e0a3380c68afb20e7f400309c0a651904de71f60661b7fb53578642f64955',
}

# Reference plgx layout for diagnostics after checking the runtime header.
PLAYGO_HEADER = {
    'major revision': (0x04, 'H', 0x1000),
    'image count': (0x08, 'H', 1),
    'microchunk count': (0x0C, 'H', 0),
    'scenario count': (0x0E, 'H', 1),
    'declared file size': (0x10, 'I', PLAYGO_SIZE),
    'default scenario ID': (0x14, 'H', 0),
    'attributes': (0x16, 'H', 1),
}
PLAYGO_PACKAGING_FIELDS = {
    'minor revision': (0x06, 'H', 0),
    'packaging SDK stamp': (0x18, 'I', 0),
}
PLAYGO_SECTIONS = (
    ('chunk records', 0x100, 0x40),
    ('chunk microchunk IDs', 0x140, 0x0C),
    ('chunk labels', 0x150, 0x02),
    ('microchunk records', 0x160, 0x30),
    ('scenario records', 0x190, 0x20),
    ('scenario chunk IDs', 0x1B0, 0x04),
    ('scenario labels', 0x1C0, 0x01),
    ('inner microchunk records', 0, 0),
)
PLAYGO_FIXED_RANGES = (
    ('disc/layer and reserved header fields', 0x1C, 0x40, '869c4d5c465289da45ce403ef01aa91506a6145c2e4f60deeea2849c966e712e'),
    ('content ID and padding', 0x40, 0xC0, '350cb8f5ab78f72b67af4e5e9014b66aba1496f48911300e3dc7b6a23ea785bb'),
    ('chunk 0 record', 0x100, 0x120, '1353b4f822293cb810cbb76cc8760a51f6df2598adf3bb8eb1dea978afa25942'),
    ('chunk 1 record', 0x120, 0x140, '4c654d43cdbf33e298973171dbefe9a976a9a9a569ee2a01df1af393b73e69bf'),
    ('chunk microchunk IDs', 0x140, 0x14C, 'be3e63ddb18e272dd8a8ba102772e6585e672d87230e0048635f47405926109f'),
    ('microchunk records', 0x160, 0x190, 'f4f937c6d0000295077c016dde1e40deb1c29d764ebfe2eb9dd85d9b6615145d'),
    ('scenario 0 record', 0x190, 0x1B0, '7047ccc32e0e9e6820d47c1033af906f541e1fb273c6662165ec5fdea561b27e'),
)
PLAYGO_PADDING = ((0x14C, 0x150), (0x152, 0x160), (0x1B4, 0x1C0), (0x1C1, PLAYGO_SIZE))


def json_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def invalid_constant(value):
    raise ValueError(f'invalid JSON constant {value}')


def json_number(text):
    value = float(text)
    significand = text.lower().split('e', 1)[0]
    if not math.isfinite(value) or (not value and any(c in '123456789' for c in significand)):
        raise ValueError('number outside the runtime double range')
    return value


def json_integer(text):
    # Keep -0 distinct from unsigned integer 0, as in ParamJsonParser.cpp.
    json_number(text)
    return -0.0 if text == '-0' else int(text)


def check_json_tree(value, depth=0):
    if depth > 64:  # Kyty SystemContent.cpp has the smaller nesting limit.
        raise ValueError('JSON nesting exceeds the runtime limit of 64')
    if isinstance(value, str):
        value.encode('utf-8')  # json.loads accepts escaped lone surrogates.
    elif isinstance(value, dict):
        for key, member in value.items():
            key.encode('utf-8')
            check_json_tree(member, depth + 1)
    elif isinstance(value, list):
        for member in value:
            check_json_tree(member, depth + 1)


def field_error(obj, field, expected, *, prefix='', default=None):
    observed = obj.get(field, default)
    if type(observed) is not type(expected) or observed != expected:
        return f'{prefix}{field} must be {expected!a}'


def param_identity(document):
    """Classify syntactically valid identifiers without returning their values."""
    def match(field, pattern, expected):
        if field not in document:
            return 'missing'
        value = document[field]
        if not isinstance(value, str) or not re.fullmatch(pattern, value):
            return 'invalid'
        return 'match' if value == expected else 'mismatch'

    expected = PARAM_RUNTIME_FIELDS['contentVersion']
    title = match('titleId', r'PPSA[0-9]{5}', PARAM_RUNTIME_FIELDS['titleId'])
    content = match('contentVersion', r'[0-9]{2}\.[0-9]{3}\.[0-9]{3}', expected)
    app = match('appVersion', r'[0-9]{2}\.[0-9]{3}\.[0-9]{3}', expected)
    conflict = (content in ('match', 'mismatch') and app in ('match', 'mismatch')
                and document['contentVersion'] != document['appVersion'])
    return {'title_id': title, 'content_version': content, 'app_version': app, 'version_conflict': conflict}


class ParamError(ValueError):
    def __init__(self, status, message, identity=None):
        super().__init__(message)
        self.status = status
        self.identity = identity


def param_field_errors(document, identity):
    for field, expected in PARAM_RUNTIME_FIELDS.items():
        error = field_error(document, field, expected)
        if error:
            yield error, field not in ('titleId', 'contentVersion') or identity[
                'title_id' if field == 'titleId' else 'content_version'] != 'mismatch'
    if 'appVersion' in document:
        error = field_error(document, 'appVersion', PARAM_RUNTIME_FIELDS['contentVersion'])
        if error:
            yield error, identity['app_version'] != 'mismatch'
    localized = document.get('localizedParameters')
    if not isinstance(localized, dict):
        yield 'localizedParameters must be an object', True
    else:
        error = field_error(localized, 'defaultLanguage', 'en-US', prefix='localizedParameters.',
                            default=document.get('defaultLanguage', 'en-US'))
        if error:
            yield error, True
        english = localized.get('en-US')
        if not isinstance(english, dict):
            yield 'localizedParameters.en-US must be an object', True
        else:
            error = field_error(english, 'titleName', PARAM_RUNTIME_TITLE, prefix='localizedParameters.en-US.')
            if error:
                yield error, True
    kernel = document.get('kernel', {})
    if not isinstance(kernel, dict):
        yield 'kernel must be an object', True
    else:
        error = field_error(kernel, 'flexibleMemorySize', 0, prefix='kernel.', default=0)
        if error:
            yield error, True


def check_param_json(data):
    try:
        document = json.loads(data.decode('utf-8'), object_pairs_hook=json_object,
                              parse_int=json_integer, parse_float=json_number, parse_constant=invalid_constant)
        check_json_tree(document)
    except UnicodeError:
        raise ParamError('malformed', 'invalid runtime JSON (invalid UTF-8 or Unicode surrogate)') from None
    except (ValueError, RecursionError) as error:
        raise ParamError('malformed', f'invalid runtime JSON ({error})') from None
    if not isinstance(document, dict):
        raise ParamError('invalid_fields', 'JSON root must be an object')
    identity = param_identity(document)
    errors = list(param_field_errors(document, identity))
    if errors:
        status = 'invalid_fields' if any(invalid for _, invalid in errors) else 'identity_mismatch'
        raise ParamError(status, '; '.join(error for error, _ in errors), identity)

    digests = {
        name: hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode('ascii')).hexdigest()
        for name, value in document.items() if name not in PARAM_RUNTIME_FIELDS
    }
    changed = sorted(name for name in digests.keys() | PARAM_PACKAGE_FIELDS.keys()
                     if digests.get(name) != PARAM_PACKAGE_FIELDS.get(name))
    difference = ', '.join(json.dumps(name)[1:-1] for name in changed) if changed else 'JSON serialization'
    return f'differs only in {difference}'


def playgo_chunk_count(data):
    return struct.unpack_from('<H', data, PLAYGO_COUNT_OFFSET)[0]


def check_playgo(data):
    header_size = PLAYGO_COUNT_OFFSET + 2
    if len(data) < header_size:
        raise ValueError(f'truncated PlayGo header (expected at least {header_size} bytes, found {len(data)})')
    if data[:4] not in (b'plgx', b'plgo'):
        raise ValueError('magic at 0x00 must be plgx or plgo')
    count = playgo_chunk_count(data)
    if count == 0:
        raise ValueError(f'chunk count at {PLAYGO_COUNT_OFFSET:#04x}: expected at least 1, found 0')
    if count < PLAYGO_CHUNK_COUNT:
        return (f'differs; chunk count {count} (reference is {PLAYGO_CHUNK_COUNT}); '
                f'enumerating {PLAYGO_CHUNK_COUNT} local chunks')
    if count != PLAYGO_CHUNK_COUNT:
        return f'differs; chunk count {count} (reference is {PLAYGO_CHUNK_COUNT})'

    difference = playgo_layout_difference(data)
    if difference:
        return f'differs; layout differs beyond the runtime-read header ({difference})'
    return f'differs; runtime-read header matches (chunk count {count})'


def playgo_layout_difference(data):
    if len(data) != PLAYGO_SIZE:
        return f'table length is {len(data)} bytes, reference is {PLAYGO_SIZE}'
    for name, (offset, layout, expected) in PLAYGO_HEADER.items():
        observed, = struct.unpack_from('<' + layout, data, offset)
        if observed != expected:
            return f'{name} at {offset:#04x}: expected {expected}, found {observed}'
    for index, (name, start, size) in enumerate(PLAYGO_SECTIONS):
        offset = 0xC0 + 8 * index
        if struct.unpack_from('<II', data, offset) != (start, size):
            return f'{name} offset or size differs in section directory at {offset:#04x}'
    label_start, label_size = PLAYGO_SECTIONS[2][1:]
    labels = data[label_start:label_start + label_size]
    chunk_start = PLAYGO_SECTIONS[0][1]
    for chunk_id in range(PLAYGO_CHUNK_COUNT):
        offset = chunk_start + 0x20 * chunk_id + 0x1C
        label, = struct.unpack_from('<I', data, offset)
        if label != chunk_id:
            return f'chunk {chunk_id} label offset differs at {offset:#04x}'
        if labels[label:label + 1] != b'\0':
            return f'chunk {chunk_id} label differs'
    if struct.unpack_from('<2H', data, 0x1B0) != (0, 1):
        return 'scenario chunk IDs at 0x1b0 differ'
    if data[0x1C0] != 0:
        return 'scenario 0 label differs'
    for name, start, end, expected in PLAYGO_FIXED_RANGES:
        if hashlib.sha256(data[start:end]).hexdigest() != expected:
            return f'{name} differs at {start:#04x}'
    for start, end in PLAYGO_PADDING:
        if any(data[start:end]):
            return f'nonzero padding at {start:#04x}'
    changes = []
    for name, (offset, layout, expected) in PLAYGO_PACKAGING_FIELDS.items():
        observed, = struct.unpack_from('<' + layout, data, offset)
        if observed != expected:
            changes.append(f'{name} {expected} -> {observed}')
    return ', '.join(changes)


VALIDATORS = {PARAM: check_param_json, PLAYGO: check_playgo}
