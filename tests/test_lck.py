import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'collectors'))
from sideboard_leagues import PHT, lol_live


class LckCoverage(unittest.TestCase):
    @patch('sideboard_leagues.riot')
    def test_domestic_and_international(self, riot):
        now = datetime(2026,12,13,3,tzinfo=PHT)
        def game(slug, names, state='unstarted'):
            teams = [dict(name=name,code=name.split()[0]) for name in names]
            return dict(league=dict(slug=slug,name=slug),startTime=now.isoformat(),
                        state=state,blockName='Final',match=dict(teams=teams))
        games = [
            game('lck',['GEN','DK']),game('lck_cup',['KT','HLE']),
            game('worlds',['G2','T1'],'inProgress'),game('msi',['GEN','BLG']),
            game('first_stand',['T1','G2']), game('lpl',['BLG','JDG']),
            game('worlds',['G2','BLG'],'inProgress'),game('msi',['GEN Unrelated','G2']),
            game('worlds',['TBD','TBD']),game('lck',['GEN','T1'],'completed'),
        ]
        riot.side_effect = [
            {'leagues':[dict(id='1',slug='lck'),dict(id='2',slug='lec')]},
            {'schedule':{'events':games}},
            {'teams':[dict(code=n,name=n,status='active',homeLeague={'name':'LCK'}) for n in ('GEN','T1')]},
        ]
        rows = lol_live(now)
        self.assertEqual(riot.call_args_list[1].args,('getSchedule','&leagueId=1'))
        self.assertCountEqual([r['title'] for r in rows],
                              ['GEN vs DK','KT vs HLE','G2 vs T1','GEN vs BLG','T1 vs G2'])
        self.assertEqual(rows[0]['status'],'live')
        self.assertEqual(rows[0]['ids'],['t1lol'])
