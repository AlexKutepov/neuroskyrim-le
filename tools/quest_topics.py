"""Build a private search index. The engine's current list alone allows a click."""
from collections import defaultdict
import json
import re
import struct

from index_game import groups
from scene_index import localized, number, topics

MASTERS=('Skyrim','Update','Dawnguard','HearthFires','Dragonborn')


def form(names, fid):
    """Master-relative identifiers stay valid if the plugin order changes."""
    slot=fid>>24
    return f'{names[slot]}:{fid&0xffffff:06X}' if 0<=slot<len(names) and fid>0 else ''


def objects(data):
    """Object properties of VMAD scripts, without reading or executing bytecode."""
    pos=0
    def read(n):
        nonlocal pos
        if pos+n>len(data):raise ValueError
        pos+=n
        return data[pos-n:pos]
    def word():return int.from_bytes(read(2),'little')
    def string():read(word())
    try:
        version,fmt,count=struct.unpack('<HHH',read(6))
        if version not in (4,5) or fmt not in (1,2):return
        for _ in range(count):
            string()
            read(1)
            for _ in range(word()):
                string()
                kind=read(2)[0]
                if kind==1:
                    obj=read(8)
                    yield number(obj[4:] if fmt==2 else obj[:4])
                elif kind==2:string()
                elif kind in (3,4):read(4)
                elif kind==5:read(1)
                else:return
    except ValueError:
        return


def build_routes(game,dest):
    data=game/'Data'
    aliases,branches,dialogs,infos={},{},{},{}
    quests=set()
    installed=[]
    for mod in MASTERS:
        file=data/(mod+'.esm')
        if not file.is_file():continue
        labels=localized(data/'Strings'/(mod+'_Russian.STRINGS'))
        lines=localized(data/'Strings'/(mod+'_Russian.ILSTRINGS'))
        names=[mod.lower()]
        installed.append(mod)
        def key(raw):return form(names,number(raw))
        for kind,fid,fields in groups(file,[b'TES4',b'DIAL',b'DLBR',b'QUST']):
            if kind==b'TES4':
                names=[v.rstrip(b'\0').decode().split('.')[0].lower() for k,v in fields if k==b'MAST']+[mod.lower()]
                continue
            uid=form(names,fid)
            if not uid:continue
            d=dict(fields)
            if kind==b'DIAL':
                dialogs[uid]=(key(d.get(b'QNAM',b'')),key(d.get(b'BNAM',b'')),labels.get(number(d.get(b'FULL',b'')),''))
            elif kind==b'DLBR':
                branches[uid]=key(d.get(b'SNAM',b''))
            elif kind==b'QUST':
                # Many dialogue containers have a title and stages, but no
                # journal objective. They must not shadow a real side quest.
                if b'QOBJ' in d:quests.add(uid)
                slot=None
                for field,value in fields:
                    if field==b'ALST':slot=number(value)
                    if field==b'ALED':slot=None
                    if slot is not None and field in (b'ALFR',b'ALUA') and key(value):
                        aliases[uid,slot]=key(value)

        for parent,fid,fields in topics(file,with_ids=True):
            uid=form(names,fid)
            tid=form(names,parent)
            if not uid or not tid:continue
            d=dict(fields)
            actors,slots,links=set(),set(),set()
            for field,v in fields:
                if field==b'TCLT':links.add(key(v))
                if (field==b'CTDA' and len(v)>=24 and not v[0]&0xf0 and
                        v[4:8]==b'\0\0\x80?' and not number(v[20:24])):
                    func=int.from_bytes(v[8:10],'little')
                    if func==72:actors.add(key(v[12:16]))
                    if func==566:slots.add(number(v[12:16]))
            # Only search terms, never preload unseen NPC answers into a prompt.
            terms={w[:6] for tag,v in fields if tag==b'NAM1'
                   for w in re.findall('[а-я]{5,}',lines.get(number(v),'').lower().replace('ё','е'))}
            refs={form(names,x) for x in objects(d.get(b'VMAD',b''))}
            infos[uid]=(tid,labels.get(number(d.get(b'RNAM',b'')),''),actors,slots,links,terms,refs)
    seen=defaultdict(set)
    graph=defaultdict(set)
    for tid,override,actors,slots,links,terms,refs in infos.values():
        parent,branch,default=dialogs.get(tid,('','',''))
        title=override or default
        if not title or len(title)>380 or '<' in title:continue
        people=(actors|{aliases.get((parent,i),'') for i in slots})-{''}
        targets=refs & quests
        if parent in quests:targets.add(parent)
        first=branches.get(branch,tid)==tid
        row=(title,tuple(sorted(people)),tuple(sorted(targets)),first,tid)
        seen[row].update(terms)
        graph[tid].update(links-{''})
    rows=[[*r,' '.join(sorted(words)[:72]),sorted(graph[r[-1]])] for r,words in seen.items()]
    out={'version':2,'masters':installed,'rows':rows}
    dest.mkdir(exist_ok=True,parents=True)
    (dest/'ru_local_topics.json').write_text(json.dumps(out,ensure_ascii=False,separators=(',',':')),encoding='utf8')
    print('Local dialogue index:',len(rows),'variants,',len({r[4] for r in rows}),'topics,',
          len({q for r in rows for q in r[2]}),'linked quest records,',len(installed),'masters')
