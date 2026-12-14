import sys
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from jobs.refresh import PHT, candidates, live_follows, WATCHLIST_LIVE
from sideboard_sources import Document
from sideboard_japan import nakai_event, boulder_cup
from sideboard_f1 import f1_sessions


class WatchlistTests(unittest.TestCase):
    now = datetime(2026,12,25,11,18,tzinfo=PHT)

    def feed(self,*rows):
        return {'updated':self.now.isoformat(),'events':rows}

    def test_news_league_and_results_never_notify(self):
        row = dict(title='Match',url='match',day='2026-12-25',status='live',ids=['gsw'],
                   view='upcoming',start=(self.now+timedelta(minutes=5)).isoformat())
        feeds = {'league:ph-olympics':self.feed(row), 'league:chess':self.feed(row),
                 'league:nba':self.feed(dict(row,ids=['nba'])),
                 'nba':self.feed(dict(row,view='result'),dict(row,ids=['ami'])),
                 'bjc':self.feed(dict(row,ids=['japan','tomoa'],start=None))}
        feeds[WATCHLIST_LIVE] = live_follows(feeds,self.now)
        self.assertEqual(candidates(feeds,self.now,{}),[])
        feeds['league:nba'] = self.feed(row)
        feeds[WATCHLIST_LIVE] = live_follows(feeds,self.now)
        alert, = candidates(feeds,self.now,{})
        self.assertEqual((alert['kind'],alert['page'],alert['ids']),('live','watchlist',['gsw']))
        self.assertFalse(candidates(feeds,self.now,{alert['id']:True}))

    @patch('sideboard_japan.html')
    def test_ami_entry_does_not_guarantee_free_skate(self, html):
        page = '''<tr><td>女子</td><td><a href="CAT002EN.htm">Entries</a></td></tr>
            <tr><td>25.12.2026</td><td></td><td></td><td></td></tr>
            <tr><td></td><td>12:30:00</td><td>女子</td><td>Short Program</td></tr>
            <tr><td></td><td>17:00:00</td><td>女子</td><td><a href="SEG004.htm">Free Skating</a></td></tr>'''
        entry = '<tr><td>23</td><td><a href="/bios/isufs20150625.htm">中井 亜美</a></td></tr>'
        html.side_effect = [Document(s).root for s in (page,entry,'',page,'')]
        row, = nakai_event(self.now,'https://example.org/','Nationals')
        self.assertEqual(row['start'],'2026-12-25T11:30:00+08:00')
        alert, = candidates({'jsf':self.feed(row)},self.now,{})
        self.assertEqual((alert['ids'],alert['ttl']),(['ami'],720))
        self.assertFalse(nakai_event(self.now,'https://example.org/','Nationals'))

    @patch('sideboard_japan.html')
    def test_cup_requires_profile_before_timed_alert(self, html):
        dates = '<dd class="cd-schedule">2027年2月6日 〜 7日</dd>'
        entries = '<tr><td><a href="/athlete/profile/tomoa-narasaki/">Tomoa</a></td></tr>'
        times = '<tr><th>予選</th></tr><tr><td>10:30 - 15:45</td><td>男女競技</td></tr>'
        html.side_effect = [Document(s).root for s in (dates,'',dates,entries,times)]
        self.assertNotIn('start',boulder_cup(self.now,2027)[0])
        self.assertEqual(boulder_cup(self.now,2027)[0]['start'],'2027-02-06T09:30:00+08:00')

    @patch('sideboard_f1.get')
    def test_separate_session_dates_and_metrics(self, get):
        import json
        race = dict(round='4',raceName='Test GP',date='2026-12-27',Circuit={'circuitName':'Track'})
        driver = dict(position='4',Constructor={'name':'Ferrari'})
        schedule = dict(race,Qualifying=dict(date='2026-12-25',time='17:00:00Z'),
                        Sprint=dict(date='2026-12-25',time='10:00:00Z'))
        qualifying = dict(race,QualifyingResults=[dict(driver,Q1='1:22.345',Q2='1:22.222')])
        sprint = dict(race,SprintResults=[dict(driver,grid='6',positionText='4',laps='19',points='5',status='Finished')])
        get.side_effect = [json.dumps({'MRData':{'RaceTable':{'Races':[r]}}}) for r in (schedule,qualifying,sprint)]
        q,s = f1_sessions(self.now+timedelta(days=4))
        self.assertEqual((q['date'],s['date']),('2026-12-26','2026-12-25'))
        self.assertEqual(dict(s['metrics'])['Points'],'5')
        self.assertNotIn('Q3',dict(q['metrics']))
