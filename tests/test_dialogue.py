"""Tests for gameplay rules that require neither the game nor a model."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'mod'))
import skyrim_ru_bargain as gold
import skyrim_ru_scene as scene


class ConversationTest(unittest.TestCase):
    def test_microphone_check_is_only_a_standalone_phrase(self):
        self.assertTrue(scene.mic_check('Эй, ты меня слышишь?'))
        self.assertFalse(scene.mic_check('Ты меня слышишь? Где твой командир?'))

    def test_a_bid_has_one_unambiguous_amount(self):
        for phrase, price in (('Дам пятьсот монет', 500), ('за 50', 50),
                              ('две тысячи триста сорок пять', 2345),
                              ('Сколько?', None), ('50 или 500', -1),
                              ('бери 50 за 100', -1), ('-40', -1),
                              ('0', -1), ('1.5', -1), ('10000', -1)):
            with self.subTest(phrase=phrase):
                self.assertEqual(gold.amount(phrase), price)

    def test_only_local_living_listeners(self):
        npc = {'name': 'Стражник', 'cell': 'Таверна', 'distance': 50}
        rows = [dict(npc, refId='AB'), dict(npc, refId='B0', sleeping=True),
                dict(npc, refId='B1', cell='Улица'), dict(npc, refId='B2', dead=True),
                dict(npc, refId='B3', distance=99999), dict(npc, refId='0x14'),
                dict(npc, refId='B4', speech_blocked=True),
                dict(npc, refId='B5', distance=float('nan'))]
        heard = scene.audience({'active_cell': 'Таверна', 'nearby_entities': rows})
        self.assertEqual(list(heard), ['000000AB'])

    def test_distinct_actors_with_the_same_name(self):
        self.assertEqual(scene.ref({'id': 'guard#0xabc'}), '00000ABC')
        self.assertNotEqual(scene.ref({'refId': 'abc'}), scene.ref({'refId': 'abd'}))
        self.assertEqual(scene.ref({'refId': 'bad input'}), '')
