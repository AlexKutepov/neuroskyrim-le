"""Build a local lookup for Russian names and linear Skyrim scene dialogue."""
from pathlib import Path
import collections
import json
import mmap
import struct
import zlib

from index_game import groups, subfields


def number(raw):
    return int.from_bytes(raw, 'little') if len(raw) == 4 else -1


def localized(path):
    if not path.exists():
        return {}
    raw = path.read_bytes()
    count, size = struct.unpack_from('<II', raw)
    base = 8 + 8 * count
    values = {}
    for key, offset in struct.iter_unpack('<II', raw[8:base]):
        start = base + offset
        if path.suffix.lower() == '.strings':
            end = raw.find(b'\0', start)
        else:
            length, = struct.unpack_from('<I', raw, start)
            start += 4
            end = start + length
        values[key] = raw[start:end].rstrip(b'\0').decode('cp1251', 'replace').strip()
    return values


def topics(esm,with_ids=False):
    with esm.open('rb') as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        loc = end = 0
        while loc < len(data):
            tag, size, flags, fid = struct.unpack_from('<4sIII', data, loc)
            if tag == b'GRUP':
                if size < 24:
                    raise ValueError('Bad group in Skyrim.esm')
                kind = struct.unpack_from('<I', data, loc+12)[0]
                if kind == 7:
                    parent, end = flags, loc + size
                loc += size if kind == 0 and data[loc+8:loc+12] != b'DIAL' else 24
                continue
            loc += 24
            if tag == b'INFO' and loc < end:
                body = data[loc:loc+size]
                if flags & 0x40000:
                    body = zlib.decompress(body[4:])
                fields=list(subfields(body))
                yield (parent,fid,fields) if with_ids else (parent,fields)
            loc += size


def build_scenes(game, dest):
    data = game/'Data'
    esm = data/'Skyrim.esm'
    labels = localized(data/'Strings/Skyrim_Russian.STRINGS')
    lines = localized(data/'Strings/Skyrim_Russian.ILSTRINGS')
    names, aliases, scenes = {}, {}, {}
    for kind, fid, fields in groups(esm, [b'NPC_', b'QUST', b'SCEN']):
        fields_map = dict(fields)
        if kind == b'NPC_':
            name = labels.get(number(fields_map.get(b'FULL', b'')))
            if name:
                names[f'{fid:08X}'] = name
        elif kind == b'QUST':
            slot = -1
            for key, value in fields:
                if key == b'ALST':
                    slot = number(value)
                if slot >= 0 and key == b'ALUA':
                    aliases[fid, slot] = number(value)
                if key == b'ALED':
                    slot = -1
        else:
            quest = number(fields_map.get(b'PNAM', b''))
            actions = []
            action = None
            for key, value in fields:
                if key == b'ANAM':
                    if value:
                        action = {} if value == b'\0\0' else None
                    elif action is not None:
                        actions.append(tuple(number(action.get(k, b'')) for k in (b'SNAM', b'ALID', b'DATA')))
                        action = None
                elif action is not None:
                    action[key] = value
            if actions:
                scenes[fid] = quest, sorted(actions)
    dialogue = collections.defaultdict(list)
    for topic, fields in topics(esm):
        choices = [lines.get(number(v), '') for k, v in fields if k == b'NAM1']
        dialogue[topic].append(choices[0] if len(choices) == 1 else '')
    out = {}
    for scene, (quest, actions) in scenes.items():
        rows = []
        last = -1
        for phase, slot, topic in actions:
            actor = aliases.get((quest, slot), 0)
            choices = dialogue.get(topic, [])
            if phase <= last or actor <= 0 or len(choices) != 1 or not choices[0] or '<' in choices[0]:
                break
            rows.append([f'{actor:08X}', choices[0]])
            last = phase
        else:
            if len(rows) >= 2:
                out[f'{scene:08X}'] = rows
    dest.mkdir(parents=True, exist_ok=True)
    (dest/'ru_local_scenes.json').write_text(json.dumps({'names':names, 'scenes':out},
                                            ensure_ascii=False, separators=(',', ':')), encoding='utf8')
    print(f'Local actor names: {len(names)}, linear scenes: {len(out)}')
