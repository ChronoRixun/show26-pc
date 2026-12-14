"""Export, edit and package Show 26 LANG v2 text tables."""

# Codec and renderer marker checks adapted from Show 24 translation_pack/lang.py.
import argparse
from collections.abc import Callable
import csv
from dataclasses import dataclass
import json
from pathlib import Path
import re
import struct


HEADER = struct.Struct("<QQIIII")
PRIMARY = struct.Struct("<QQ")
SECONDARY = struct.Struct("<QQQ")
FILE_SIZE_OFFSET = 0x18
MAX_LANG_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True)
class Row:
    text: str
    pointer_slot: int


def parse(data: bytes, *, on_text_error: Callable[[str, str], None] | None = None) -> dict[str, Row]:
    """Parse the full row structure, optionally reporting invalid UTF-8 by ID."""
    if len(data) < HEADER.size:
        raise ValueError("the LANG header is truncated")
    primary, secondary, n, m, size, version = HEADER.unpack_from(data)
    primary_end = HEADER.size + PRIMARY.size * n
    table_end = primary_end + SECONDARY.size * m
    if (primary != HEADER.size or secondary != (primary_end if m else 0)
            or table_end > size or size != len(data) or version != 2):
        raise ValueError("the LANG header or table bounds are invalid")

    rows = {}
    strings: dict[int, str] = {}
    text_errors: dict[int, str] = {}
    for prefix, layout, start, count in (
        ("p", PRIMARY, primary, n), ("s", SECONDARY, secondary, m),
    ):
        previous = -1
        for index in range(count):
            slot = start + index * layout.size
            key, offset, *descriptor = layout.unpack_from(data, slot)
            if key <= previous:
                raise ValueError("LANG keys are duplicated or out of order")
            previous = key
            if not table_end <= offset < size:
                raise ValueError("a LANG string pointer is outside the data area")
            if descriptor and not table_end <= descriptor[0] <= size - 16:
                raise ValueError("a secondary descriptor pointer is outside the data area")
            row_id = f"{prefix}:{key:08x}"
            if offset not in strings:
                end = data.find(b"\0", offset)
                if end == -1:
                    raise ValueError("a LANG string has no NUL terminator")
                try:
                    strings[offset] = data[offset:end].decode("utf-8")
                except UnicodeDecodeError:
                    message = "a LANG string contains invalid UTF-8"
                    if on_text_error is None:
                        raise ValueError(message) from None
                    text_errors[offset] = message
                    strings[offset] = ""
            if on_text_error is not None and offset in text_errors:
                on_text_error(row_id, text_errors[offset])
            rows[row_id] = Row(strings[offset], slot + 8)
    return rows


def rebuild(data: bytes, edits: dict[int, bytes]) -> bytes:
    if not edits:
        return data

    # Preserve the original pool and opaque secondary records. Only edited
    # primary row pointers and the file size field need to change.
    result = bytearray(data)
    offsets: dict[bytes, int] = {}
    for slot, replacement in edits.items():
        if replacement not in offsets:
            if len(result) + len(replacement) + 1 > MAX_LANG_BYTES:
                raise ValueError("rebuilt LANG exceeds 16 MiB")
            offsets[replacement] = len(result)
            result.extend(replacement)
            result.append(0)
        struct.pack_into("<Q", result, slot, offsets[replacement])
    struct.pack_into("<I", result, FILE_SIZE_OFFSET, len(result))
    return bytes(result)


TOKEN_HEAD = re.compile(r"\^|%|\[(?=[A-Z][A-Z0-9_.]*(?:\[|\]))|<(?=/?[A-Za-z])")
BRACKETS = re.compile(r"[\[\]]")
ANGLE = re.compile(r"</?[A-Za-z][^<>\r\n]*>")
PRINTF = re.compile(
    r"%(?:%|(?:[0-9]+\$)?[-+# 0']*+(?:[0-9]+|\*(?:[0-9]+\$)?)?"
    r"(?:\.(?:[0-9]*|\*(?:[0-9]+\$)?))?(?:hh|ll|[hljztL])?[diouxXfFeEgGaAcspn])"
)


def tokens(value: str) -> tuple[str, ...]:
    """Return complete, ordered renderer markers without normalizing them."""
    found = []
    start = 0
    while head := TOKEN_HEAD.search(value, start):
        start = head.end()
        marker = head[0]
        if marker == "^":
            end = value.find("^", start)
            if end == -1:
                raise ValueError("unclosed caret marker")
            start = end + 1
        elif marker == "[":
            depth = 1
            for bracket in BRACKETS.finditer(value, start):
                depth += 1 if bracket[0] == "[" else -1
                if depth == 0:
                    start = bracket.end()
                    break
            else:
                raise ValueError("unclosed bracket marker")
        elif marker == "<":
            angle = ANGLE.match(value, head.start())
            if angle is None:
                continue
            start = angle.end()
        else:
            directive = PRINTF.match(value, head.start())
            if directive is None:
                continue
            # A literal percent before a word can resemble a space-flag
            # directive, as in "20% off".
            if (len(directive[0]) == 3 and directive[0][1] == " "
                    and head.start() > 0 and value[head.start() - 1] in "0123456789"
                    and value[directive.end():directive.end() + 1].isalpha()):
                continue
            start = directive.end()
        found.append(value[head.start():start])
    return tuple(found)


def read_lang(path):
    with path.open("rb") as stream:
        data = stream.read(MAX_LANG_BYTES + 1)
    if len(data) > MAX_LANG_BYTES:
        raise ValueError("LANG exceeds 16 MiB")
    return data, parse(data)


def export_tsv(source, output):
    _, rows = read_lang(source)
    with output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, delimiter="\t")
        writer.writerow(("id", "text"))
        writer.writerows((key, row.text) for key, row in rows.items())


def import_tsv(stock, edited, output):
    data, rows = read_lang(stock)
    edits = {}
    seen = set()
    if edited.stat().st_size > 64 * 1024 * 1024:
        raise ValueError("TSV exceeds 64 MiB")
    csv.field_size_limit(MAX_LANG_BYTES)
    with edited.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, delimiter="\t", strict=True)
        if next(reader, None) != ["id", "text"]:
            raise ValueError("expected TSV columns id and text")
        for fields in reader:
            if len(fields) != 2:
                raise ValueError(f"expected two fields at line {reader.line_num}")
            key, text = fields
            if key not in rows:
                raise ValueError(f"unknown row ID at line {reader.line_num}")
            if key in seen:
                raise ValueError(f"duplicate row {key}")
            seen.add(key)
            row = rows[key]
            if not text or text == row.text:
                continue
            if key.startswith("s:"):
                raise ValueError(f"secondary row {key} is read-only")
            if "\0" in text:
                raise ValueError(f"NUL in row {key}")
            try:
                if tokens(text) != tokens(row.text):
                    raise ValueError("preserve renderer markers in order")
            except ValueError as error:
                raise ValueError(f"{key}: {error}") from None
            edits[row.pointer_slot] = text.encode("utf-8")
    result = rebuild(data, edits)
    with output.open("xb") as stream:
        stream.write(result)


def validate_target(target):
    parts = target.split("/")
    if (parts[0] not in ("PS5", "PS4") or len(target.encode()) > 480
            or not re.fullmatch(r".+\.LANG_[A-Za-z0-9_-]+", parts[-1])):
        raise ValueError("--path must be an app0-relative PS5/ or PS4/ .LANG_<lang> path")
    for part in parts:
        stem = part.partition(".")[0].rstrip(" ").upper()
        if (not part or len(part.encode()) > 255 or part.endswith((".", " "))
                or re.search(r'[\x00-\x1f\x7f\\:<>"|?*]', part)
                or re.fullmatch(r"CON|AUX|PRN|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]", stem)):
            raise ValueError("invalid --path component")


def pack_lang(source, folder, target, stock):
    validate_target(target)
    data, _ = read_lang(source)
    if stock is not None and data == read_lang(stock)[0]:
        raise ValueError("nothing changed")
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise ValueError("choose a new or empty pack folder")
    folder.mkdir(parents=True, exist_ok=True)
    name = target.rsplit("/", 1)[1]
    manifest = {"game": "show26", "files": [{"path": target, "source": name}]}
    with (folder / name).open("xb") as stream:
        stream.write(data)
    with (folder / "pack.json").open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(manifest, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    export = commands.add_parser("export", help="write a UTF-8 TSV with id and text columns")
    export.add_argument("file", type=Path)
    export.add_argument("out_tsv", type=Path)
    editing = commands.add_parser("import", help="apply a TSV to stock and write a new LANG",
                                  description="Edit p: rows, preserving renderer markers. Leave s: rows unchanged. "
                                              "Omitted rows and blank text keep the original text.")
    editing.add_argument("stock", type=Path)
    editing.add_argument("edited_tsv", type=Path)
    editing.add_argument("out_lang", type=Path)
    pack = commands.add_parser("pack", help="create a Show 26 pack from one edited LANG",
                               description="Include only the edited file. Without --stock, the file is packed as given.")
    pack.add_argument("file", type=Path, help="your rebuilt LANG file")
    pack.add_argument("pack_folder", type=Path, help="new or empty output directory")
    pack.add_argument("--path", required=True, help="PS5/ or PS4/ path such as PS5/UI/FRONTEND/FRONTEND.LANG_EN")
    pack.add_argument("--stock", type=Path, help="refuse to pack a byte-identical copy of this original file")
    args = parser.parse_args()
    try:
        if args.action == "export":
            export_tsv(args.file, args.out_tsv)
        elif args.action == "import":
            import_tsv(args.stock, args.edited_tsv, args.out_lang)
        else:
            pack_lang(args.file, args.pack_folder, args.path, args.stock)
    except (OSError, ValueError, csv.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
