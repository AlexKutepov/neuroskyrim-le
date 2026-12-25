"""Reproduce the loss of a scripted exchange while AI dialogue is active."""
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'mod'))
import skyrim_ru_scene as scene

A = dict(id='00010001', instance_id='0000AA01', name='А', distance=70)
B = dict(id='00010002', instance_id='0000AB02', name='Б', distance=80)
LINES = [[A['id'],'У нас сделка?'],[B['id'],'Подожди.'],
         [A['id'],'За сколько?'],[B['id'],'Завтра дам десять септимов.'],
         [A['id'],'Смотри не опоздай.']]


class MemoryTest(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.db=lambda world: sqlite3.connect(self.root/world)

    def test_missing_hud_and_story(self):
        import skyrim_ru_profiles as profiles
        with patch.object(profiles,'catalog',return_value={'scenes':{'00001234':LINES}}):
            for i,actor in enumerate([A,B,A,B]):
                data=dict(ru_scene_id='00001234',ru_trace='1',ru_step=i+1,
                          npc=actor['name'],npc_id=actor['id'],instance_id=actor['instance_id'],
                          nearby_entities=[A,B],ru_native=True)
                scene.note_native(self.db,'save',data)
                if i==1:
                    self.assertNotIn('десять',profiles.context(self.db,'save',B))
        with patch('builtins.print'):
            for i in range(23):
                scene.remember(self.db,'save',[B['instance_id']],'Слова игрока '+str(i))
        captured=[]
        def ask(system,words):
            captured.append(system)
            return ''
        scene.story_reply(self.db,'save',dict(target_data=B,prompt='Что ты пообещал?'),
                          ask,None,lambda *a:'')
        self.assertIn('Завтра дам десять',captured[0])
        self.assertNotIn('Смотри не опоздай',captured[0])
        self.assertNotIn('десять',profiles.context(self.db,'other',B))
        self.assertNotIn('десять',profiles.context(self.db,'save',dict(B,instance_id='4321')))

    def test_profile_and_witness_history_survive_checkpoint(self):
        import skyrim_ru_profiles as profiles
        from contextlib import closing
        with closing(self.db('save')) as c,c:
            profiles.save(c,'player',dict(alias='Север',character='Кузнец',revision=0))
            profiles.save(c,'ref:0000AA01',dict(history='Школа лучников',revision=0))
        for n in range(2):
            profiles.log_turn(self.db,'save',dict(target_data=A,nearby_entities=[A]),'Спасибо','Пока')
        with closing(self.db('save')) as c,closing(self.db('next')) as target:
            c.backup(target)
        actor={'player_data':{'name':'Игрок'}}
        profiles.apply_name(self.db,'next',actor)
        self.assertEqual(actor['player_data']['name'],'Север')
        notes=profiles.context(self.db,'next',A)
        self.assertIn('Школа лучников',notes)
        self.assertIn('благодарит',notes)
        stranger=profiles.context(self.db,'next',dict(A,instance_id='ABCD'))
        self.assertNotIn('Школа лучников',stranger)
        self.assertNotIn('благодарит',stranger)
        with closing(self.db('next')) as c,c:
            with self.assertRaises(ValueError):
                profiles.save(c,'player',dict(alias='Старое окно',revision=0))
            profiles.save(c,'player',dict(alias='',revision=1))
        other={'player_data':{'name':'Игрок'}}
        profiles.apply_name(self.db,'next',other)
        self.assertEqual(other['player_data']['name'],'Игрок')
        self.assertIn('Кузнец',profiles.context(self.db,'save',A))
