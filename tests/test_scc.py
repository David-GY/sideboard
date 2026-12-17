import json
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from collectors.sideboard_stats import scc


class SpeedChess(unittest.TestCase):
    @patch('collectors.sideboard_stats.get')
    def test_segments(self, get):
        now = int(datetime.now(timezone.utc).timestamp())
        def game(i,clock,w,b,age=10):
            return dict(url=str(i),rules='chess',end_time=now-age,time_control=clock,
                        white=dict(username=w,result='win' if i!=3 else 'repetition'),
                        black=dict(username=b,result='resigned' if i!=3 else 'repetition'),
                        pgn='[Result "1/2-1/2"]' if i==3 else '')
        a,b='MagnusCarlsen','Sina-Movahed'
        games = [game(1,'300+1',a,b),game(2,'180+1',b,a),game(3,'60+1',a,b),
                 game(4,'60+1',b,a,86400),game(5,'60+1',a,'Other'),game(6,'600',b,a)]
        get.return_value=json.dumps({'games':games+[games[0]]})
        data=scc('magnuscarlsen.sina-movahed')
        self.assertEqual(data['count'],3)
        self.assertEqual(data['sections'][0]['rows'],[
            ['5+1',1,0],['3+1',0,1],['1+1',.5,.5],['Total',1.5,1.5]])
