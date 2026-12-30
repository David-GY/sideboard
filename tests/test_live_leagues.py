import json
import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'collectors'))
from sideboard_leagues import PHT, chess_lichess, geo_schedule
from sideboard_widget import live_leagues


class LiveLeagueTests(unittest.TestCase):
    now = datetime(2026,12,30,23,30,tzinfo=PHT)

    @patch('sideboard_leagues.get')
    def test_chess_requires_ongoing_unfinished_round(self, get):
        ms = lambda d: int(d.timestamp()*1000)
        tour = dict(id='abc12345',name='FIDE World Rapid & Blitz Championships 2026 Blitz',
                    url='https://lichess.org/broadcast/test/abc12345')
        current = dict(id='round123',ongoing=True)
        top = json.dumps({'active':[dict(tour=tour,round=current)],'upcoming':[]})
        rounds = [
            dict(id='round123',name='Finals',startsAt=ms(self.now-timedelta(minutes=20)),
                 url='https://lichess.org/broadcast/test/finals/round123'),
            dict(id='done1234',name='Semifinal',startsAt=ms(self.now-timedelta(hours=1)),
                 finished=True,url='https://lichess.org/broadcast/test/semi/done1234'),
            dict(id='next1234',name='Next',startsAt=ms(self.now+timedelta(hours=1)),
                 url='https://lichess.org/broadcast/test/next/next1234')]
        get.side_effect = [top,json.dumps(dict(rounds=rounds))]
        rows = chess_lichess(self.now)
        self.assertEqual([(r['key'],r['status']) for r in rows],
                         [('chess:round123','live'),('chess:next1234','scheduled')])
        get.side_effect = [top,json.dumps(dict(rounds=[dict(rounds[0],finishedAt=123)]))]
        self.assertEqual(chess_lichess(self.now),[])

    def test_geo_semantic_times_and_explicit_live(self):
        html = '''<section aria-label="Match day"><ol>
        <li><time datetime="2026-12-30T15:20:00Z">15:20</time><span aria-label="Live now"></span></li>
        <li><time datetime="2026-12-30T15:25:00Z">15:25</time></li>
        <li><time datetime="2026-12-30T16:30:00Z">16:30</time></li>
        <li><time datetime="2026-12-30T16:30:00Z">16:30</time></li>
        <li><time datetime="2026-12-30T09:00:00Z">15:00</time><span aria-label="Live now"></span></li>
        </ol></section>'''
        rows = geo_schedule(html,'apac','https://www.geoguessr.com/world-championship/apac',self.now)
        self.assertEqual([r['status'] for r in rows],['live','scheduled'])
        self.assertEqual(rows[1]['start'],'2026-12-31T00:30:00+08:00')
        with self.assertRaises(ValueError): geo_schedule('<p>Unavailable</p>','apac','',self.now)

    def test_widget_excludes_stale_failed_and_scheduled_and_deduplicates(self):
        live = dict(key='r1',status='live',title='Final',url='https://example.org/final')
        feed = dict(key='league:chess-lichess',ids=['chess'],updated=self.now.isoformat(),
                    events=[live,dict(live),dict(live,key='r2',status='scheduled')])
        feeds = [feed, dict(feed,key='league:chess-stream'),
                 dict(feed,ids=['geo'],error='failed'),
                 dict(feed,ids=['nba'],updated=(self.now-timedelta(minutes=13)).isoformat()),
                 dict(feed,ids=['val'],key='watchlist:live')]
        groups = live_leagues(feeds,self.now)
        self.assertEqual([(g['id'],g['count']) for g in groups],[('chess',1)])
        self.assertEqual(groups[0]['events'][0]['observed'],self.now.isoformat())
        self.assertEqual(live_leagues([dict(feed,updated=(self.now+timedelta(minutes=2)).isoformat())],self.now),[])


if __name__=='__main__':
    unittest.main()
