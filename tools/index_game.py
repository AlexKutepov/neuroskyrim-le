"""Read the player's LE masters, string files and BSA directory entries locally.
Only stage the two game-specific JSON files in the private install tree.
"""
import collections
import json
import mmap
import re
import struct
import zlib


def groups(p,targets):
    with p.open('rb') as f:
        def loop(limit):
            while f.tell()<limit:
                h=f.read(24)
                kind,size,x,form=struct.unpack_from('<4sIII',h)
                if kind==b'GRUP':
                    if h[8:12] in targets:yield from loop(f.tell()+size-24)
                    else:f.seek(size-24,1)
                elif kind in targets:
                    b=f.read(size)
                    if x & 0x40000:b=zlib.decompress(b[4:])
                    sub=[]; i=0;wide=0
                    while i<len(b):
                        k,n=struct.unpack_from('<4sH',b,i);i+=6
                        if k==b'XXXX':
                            wide=int.from_bytes(b[i:i+4],'little');i+=4;continue
                        n=wide or n;wide=0
                        sub.append((k,b[i:i+n]));i+=n
                    yield kind,form,sub
                else:f.seek(size,1)
        yield from loop(p.stat().st_size)


def records(file):
    with file.open('rb') as f, mmap.mmap(f.fileno(),0,access=mmap.ACCESS_READ) as data:
        loc=0
        while loc<len(data):
            tag,size,flags,fid=struct.unpack_from('<4sIII',data,loc)
            if tag==b'GRUP':
                if struct.unpack_from('<I',data,loc+12)[0]==0 and data[loc+8:loc+12] not in [b'DIAL',b'NPC_',b'QUST']:
                    loc+=size
                else:loc+=24
                continue
            loc+=24
            if tag in (b'INFO',b'NPC_'):
                body=data[loc:loc+size]
                if flags&0x40000:body=zlib.decompress(body[4:])
                yield tag,fid,body
            loc+=size
def subfields(body):
    pos=0
    while pos+6<=len(body):
        name,size=struct.unpack_from('<4sH',body,pos);pos+=6
        if name==b'XXXX':
            size=struct.unpack_from('<I',body,pos)[0];pos+=4
            name=body[pos:pos+4];pos+=6
        yield name,body[pos:pos+size]
        pos+=size


def bsa(path):
    with path.open('rb') as f:
        ver,pos,flags,nd,nf,dlen,flen,ftype=struct.unpack('<4x8I',f.read(36))
        assert ver==104 and pos==36 and flags&3==3
        folders=[struct.unpack('<QII',f.read(16)) for i in range(nd)]
        allf=[]
        for _,n,offset in folders:
            sz=f.read(1)[0]
            folder=f.read(sz).strip(b'\0').decode('cp1251').replace('\\','/').lower()
            for j in range(n):
                h,size,off=struct.unpack('<QII',f.read(16))
                allf.append((folder,off,size&0x3fffffff, bool(size&0x40000000)^bool(flags&4),flags&0x100))
        names=f.read(flen).split(b'\0')
        assert len(allf)==nf
        for record,name in zip(allf,names):
            folder=record[0].split('/')
            if len(folder)!=4 or folder[:2]!=['sound','voice'] or not name.lower().endswith(b'.fuz'):continue
            yield folder[-1],name.decode('cp1251').lower(),(str(path),*record[1:])


def build_indexes(game, output):
    data = game / "Data"
    def write(path, content):
        path.write_text(content, encoding="utf-8")

    # Map stage number -> localized string ID only. No dialogue, unshown objectives, or future text stored.
    sets={}
    for mod in ['Skyrim','Update','Dawnguard','HearthFires','Dragonborn']:
        if not (data/(mod+'.esm')).is_file():continue
        for k,fid,sub in groups(data/(mod+'.esm'),[b'TES4',b'QUST']):
            if k==b'TES4':
                names=[v.rstrip(b'\0').decode().split('.')[0].lower() for a,v in sub if a==b'MAST']+[mod.lower()]
                continue
            if (fid>>24)>=len(names):continue
            key=f'{names[fid>>24]}:{fid&0xffffff:06X}'
            title=dict(sub).get(b'FULL',b'')
            if len(title)!=4:continue
            values={};stage=None;refs=set()
            for tag,v in sub:
                if tag==b'INDX':
                    stage=int.from_bytes(v[:2],'little')
                elif tag in (b'QOBJ',b'ANAM',b'ALST'):stage=None
                elif stage is not None and tag==b'CNAM' and len(v)==4:
                    ident=int.from_bytes(v,'little')
                    if ident:values.setdefault(stage,set()).add(ident)
                if tag in (b'ALFR',b'ALUA') and len(v)==4:
                    rec=int.from_bytes(v,'little')
                    if rec>20 and (rec>>24)<len(names):
                        refs.add(f'{names[rec>>24]}:{rec&0xffffff:06X}')
            unique={str(x):next(iter(ids)) for x,ids in values.items() if len(ids)==1}
            sets[key]=[mod,int.from_bytes(title,'little'),unique,sorted(refs)]

    if not sets:
        raise ValueError("No readable quest records in Data/Skyrim.esm")
    write(output / "skyrim_ru_journal_index.json", json.dumps(sets, separators=(",",":")))
    print("Quest records",len(sets))
    if not (data / "Strings/Skyrim_Russian.ILSTRINGS").is_file():
        print("No Russian ILSTRINGS. Using generic NPC personalities.")
        return

    avoid=re.compile(r'bard|sing(?:ing|song)|song|chant|music|lute|drum|flute|poem|verse|tavern|anthem|吟|death|attack|pain|bleed|hit_|taunt|combat|shout|breath|sprint|scream|battle|grun|laugh|player|cough|effort|cower|snor|thuum|yell|ragna|pray|howl|soundfx')
    def index():
        result=collections.defaultdict(list)
        for name in ('Skyrim - Voices','Skyrim - VoicesExtra'):
            path=game/'Data'/(name+'.bsa')
            if not path.is_file():continue
            for k,f,v in bsa(path):
                if avoid.search(f) or avoid.search(k):continue
                if 'dialog' not in f and not re.search(r'^(?:mq|cw|da\d|mg|ms\d|tg|db\d|dlc[12](?:mq|vampire|dialog|dun|husband|solstheim)|favor|w[ie]|freeform|dun|ww|bq|solitude|rift|whiterun)',f):continue
                if k.startswith('cr') and not any(x in k for x in ('dragon','unique','riekling','dremora')):continue
                result[k].append((f,v))
        return result

    def read_map():
        speaker={};npc={}
        for tag,id,body in records(game/'Data/Skyrim.esm'):
            if tag==b'NPC_':
                for k,b in subfields(body):
                    if k==b'EDID':npc[id]=b.rstrip(b'\0').decode('ascii','ignore')
            elif tag==b'INFO':
                ids=set()
                for k,b in subfields(body):
                    if k==b'CTDA' and len(b)>=28 and struct.unpack_from('<H',b,8)[0]==72 and not (b[0]&0xf0) and struct.unpack_from('<f',b,4)[0]==1 and not struct.unpack_from('<I',b,20)[0]:
                        ids.add(struct.unpack_from('<I',b,12)[0])
                    if k==b'ANAM' and len(b)==4:ids.add(struct.unpack('<I',b)[0])
                if len(ids)==1:speaker[id]=next(iter(ids))
        return speaker,npc
    def getgroups():
        vc=json.loads((output/'sentient_data/esm_npc_voices.json').read_bytes())
        all=index()
        by_id=collections.defaultdict(list)
        speaker,npc=read_map()
        for typ,items in all.items():
            for f,ref in items:
                if 'Skyrim - Voices' not in ref[0]:continue
                hit=re.search(r'_([0-9a-f]{8})_\d+\.fuz$',f)
                if not hit:continue
                person=speaker.get(int(hit.group(1),16))
                if person and vc.get('%08x'%person,'').lower()==typ:
                    by_id[person].append((f,ref))
        return all,by_id,npc,vc

    esm=game/'Data/Skyrim.esm'
    blob=(game/'Data/Strings/Skyrim_Russian.ILSTRINGS').read_bytes()
    count,size=struct.unpack_from('<II',blob)
    idx=dict(struct.iter_unpack('<II',blob[8:8+8*count]))
    def string(data):
        if len(data)!=4:return ''
        off=idx.get(int.from_bytes(data,'little'))
        if off==None:return ''
        pos=8+8*count+off
        n,=struct.unpack_from('<I',blob,pos)
        return blob[pos+4:pos+4+n].rstrip(b'\0').decode('cp1251','replace')
    _,by_id,npc,vc=getgroups()
    line_id={}
    for person,items in by_id.items():
        for path,_ in items:
            m=re.search(r'_([0-9a-f]{8})_(\d+)\.fuz$',path)
            if m and not re.search(r'mq\d|da\d|db\d|ms\d|tg\d|cw\d|quest|scene|spoiler|secret|final|intro|death|rumor|song|bard|sing',path):line_id[(int(m[1],16),int(m[2]))]=person
    cards={}
    lines=collections.defaultdict(list);beds={};roles={}
    for tag,i,b in records(esm):
        if tag==b'INFO':
            n=0
            for k,r in subfields(b):
                if k!=b'NAM1':continue
                n+=1
                owner=line_id.get((i,n))
                if not owner:continue
                line=' '.join(string(r).split())
                if not 11<=len(line)<=102 or not re.search('[а-яё]{3}',line,re.I):continue
                if re.search(r'[<>{}\[\]\d]|дракон|довакин|смерт|умер|убит|погиб|гильди|клинк|тайн|задан|квест|преда|мертв|мёртв|алдуин|дельфин|ульфрик|завтра|сегодня|недавно|ещё раз',line,re.I):continue
                if line not in lines[owner]:lines[owner].append(line)
        else:
            fields=list(subfields(b)); d=dict(fields)
            flags=int.from_bytes(d.get(b'ACBS',b'')[:4],'little')
            fac={int.from_bytes(r[:4],'little') for k,r in fields if k==b'SNAM' and len(r)>=5 and r[4]<128}
            vm=d.get(b'VMAD',b'')
            guest=re.search(rb'(?i)RentRoomScript.{1,190}?\x03\x00Bed\x01\x01\x00\x00\xff\xff(.{4})',vm,re.S)
            if guest:beds[i]=int.from_bytes(guest[1],'little')
            if not flags&32 and not guest:continue
            aidt=d.get(b'AIDT',b'\0'*8)
            role='hire' if 0xbcc9a in fac else 'ally' if 0x5c84d in fac else ''
            if role and not guest:roles[i]=role
            cards[i]={'temper':list(aidt[:6]),'voice':vc.get('%08x'%i,''),'contract':role,'host':bool(guest)}
    def rank(line):
        return int(bool(re.search(r'\b(?:ты|тебе|вы|твой|тебя|будь|эй|прочь|ха|ну|мёд|пиво|дурак|хватит|отстань|друг|хватит|золото|проваливай|заткнись|зараза|чёрт|пей|давай|бери|проклятье|убирайся|слушай|плевать|отвали)\b',line,re.I)))*2+int('!' in line)+int('?' in line)-abs(len(line)-44)/55
    for i,a in cards.items():
        a['style']=sorted(lines[i],key=rank,reverse=True)[:3]
    db={'%08X'%i:d for i,d in cards.items() if d['style'] or d['host'] or d['contract'] or d['voice']}
    write(output/'resident_cast.json',json.dumps(db,ensure_ascii=False,separators=(',',':')))
    print('cards',len(db),'with example',sum(bool(a['style']) for a in db.values()),'hosts',len(beds),'roles',collections.Counter(roles.values()))
