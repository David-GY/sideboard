"""Run Sideboard on localhost with cached, independently refreshed sports feeds."""
import argparse
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from urllib.parse import unquote, urlsplit
from pathlib import Path
import threading
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed

from sideboard_widget import live_leagues
from sideboard_ph import eala, reports
from sideboard_f1 import f1_sessions, sprint_qualifying
from sideboard_japan import japan_bouldering, japan_skating
from sideboard_sources import (
    PHT, VAL_TEAMS, WC_ATHLETES, warriors, valorant, f1_results, f1_schedule,
    t1_lol, climb_profile, climb_schedule, ami_skating,
)
from sideboard_leagues import (
    ateneo_schedule, ateneo_scores, boulder_broadcast, boulder_calendar, chess_live, chess_online, chess_lichess, geoguessr_live,
    lol_live, nba_live, saint_jude_wncaa, skating_women, uaap_calendar, uaap_live, valorant_live, women_skating_broadcast,
)
from sideboard_competitions import (
    apex_live,
    pokemon_broadcast, pokemon_calendar, tft_broadcast, tft_calendar, tft_open_calendar, wolfe_results, wolfe_schedule,
)

BASE = Path(__file__).resolve().parent
CACHE = BASE.parent / 'work' / 'sideboard-feeds.json'
SITE = BASE.parent / 'site'
PAGE = SITE / 'index.html'
MINUTE = timedelta(minutes=1)

FEEDS = {
    'eala': ('Tennis Explorer', ['eala'], eala, 10, ('upcoming','result')),
    'nba': ('ESPN', ['gsw'], warriors, 15, ('upcoming','result')),
    'lol': ('LoL Esports', ['t1lol'], t1_lol, 15, ('upcoming','result')),
    'f1calendar': ('Formula 1 calendar', ['lewis'], f1_schedule, 120, ('upcoming',)),
    'f1results': ('Jolpica F1 results', ['lewis'], f1_results, 30, ('result',)),
    'f1-sessions': ('Jolpica qualifying and sprints', ['lewis'], f1_sessions, 30, ('result',)),
    'f1-sq': ('OpenF1 sprint qualifying', ['lewis'], sprint_qualifying, 30, ('result',)),
    'bjc': ('Boulder Japan Cup · JMSCA', ['tomoa','japan'], japan_bouldering, 30, ('upcoming','result')),
    'jsf': ('Japan Skating Federation', ['ami'], japan_skating, 60, ('upcoming','result')),
    'jsf-archive': ('Previous Japan Championships', ['ami'], lambda now:japan_skating(now,True), 1440, ('result',)),
    'climbcalendar': ('World Climbing calendar', ['tomoa','japan'], climb_schedule, 120, ('upcoming',)),
    'skate': ('ISU', ['ami'], ami_skating, 60, ('upcoming','result')),
    'ateneo-schedule': ('UAAP all-sport schedule', ['ateneo'], ateneo_schedule, 15, ('upcoming',)),
    'ateneo-scores': ('UAAP LiveStats basketball', ['ateneo'], ateneo_scores, 15, ('result',)),
    'saint-jude': ('WNCAA competition catalog', ['saintjude'], saint_jude_wncaa, 30, ('upcoming','result')),
    'wolfe-results': ('Limitless VGC', ['wolfe'], wolfe_results, 60, ('result',)),
    'wolfe-schedule': ('Public RK9 rosters', ['wolfe'], wolfe_schedule, 15, ('upcoming',)),
    'league:nba': ('ESPN', ['nba'], nba_live, 2, ('live','scheduled')),
    'league:climb': ('World Climbing', ['climb'], boulder_calendar, 30, ('scheduled',)),
    'league:climb-stream': ('World Climbing official broadcasts', ['climb'], boulder_broadcast, 5, ('live',)),
    'league:skate': ('ISU', ['skate'], skating_women, 15, ('scheduled',)),
    'league:skate-stream': ('ISU official broadcasts', ['skate'], women_skating_broadcast, 5, ('live',)),
    'league:chess-lichess': ('Lichess broadcast rounds', ['chess'], chess_lichess, 2, ('live','scheduled')),
    'league:chess-stream': ('Chess.com official broadcast', ['chess'], chess_live, 5, ('live',)),
    'league:chess-calendar': ('Chess.com broadcast schedule', ['chess'], chess_online, 15, ('scheduled',)),
    'league:lol-lck': ('LoL Esports', ['lol'], lol_live, 2, ('live','scheduled')),
    'league:geo': ('GeoGuessr World Championship', ['geo'], geoguessr_live, 2, ('live','scheduled')),
    'league:val': ('VLR.gg', ['val'], valorant_live, 2, ('live','scheduled')),
    'league:uaap-live': ('UAAP LiveStats basketball', ['uaap'], uaap_live, 2, ('live',)),
    'league:uaap-schedule': ('UAAP all-sport schedule', ['uaap'], uaap_calendar, 15, ('scheduled',)),
    'league:tft': ('Compete TFT', ['tft'], tft_calendar, 15, ('scheduled',)),
    'league:tft-open': ('TFT Ninja tournament calendar', ['tft'], tft_open_calendar, 30, ('scheduled',)),
    'league:tft-stream': ('Official Teamfight Tactics broadcast', ['tft'], tft_broadcast, 5, ('live',)),
    'league:vgc': ('Victory Road VGC calendar', ['vgc'], pokemon_calendar, 30, ('scheduled',)),
    'league:vgc-stream': ('Official Play! Pokémon broadcast', ['vgc'], pokemon_broadcast, 5, ('live',)),
    'league:apex': ('Apex Legends Global Series', ['apex'], apex_live, 2, ('live','scheduled')),
}
for topic in ('Olympiad','Olympics','World Series'):
    FEEDS['league:ph-'+topic.lower().replace(' ','-')] = (
        topic, ['philippines'], lambda now,t=topic: reports(now,t), 60, ('news',))
for team in VAL_TEAMS:
    FEEDS['vlr:'+team] = ('VLR.gg', [team], lambda now, t=team: valorant(now,t), 5, ('upcoming','result','live'))
for index,name in enumerate(WC_ATHLETES):
    ids = ['tomoa','japan'] if name=='Tomoa Narasaki' else ['japan']
    FEEDS['climb:'+str(index)] = (
        'World Climbing · '+name, ids, lambda now,n=name: climb_profile(now,n), 120, ('result',)
    )

class FeedCache:
    def __init__(self, cache_path=CACHE):
        self.path = cache_path
        self.lock = threading.Lock()
        self.running = set()
        self.state = {}
        try:
            saved = json.loads(self.path.read_text(encoding='utf-8'))
            if saved.get('version') == 1:
                self.state = {k:v for k,v in saved['feeds'].items() if k in FEEDS}
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def save_locked(self):
        try:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps({'version':1,'feeds':self.state},ensure_ascii=False),encoding='utf-8')
            tmp.replace(self.path)
        except OSError as exc:
            print(f'Cache could not be written: {exc}',flush=True)

    def check(self, key, now):
        source, ids, fetch, minutes, views = FEEDS[key]
        try:
            rows = fetch(now)
            return key,rows,None
        except Exception as exc:
            print(f'{source}: {type(exc).__name__}: {exc}',flush=True)
            return key,None,'Source could not be refreshed'

    def refresh(self, keys, now):
        try:
            with ThreadPoolExecutor(max_workers=8) as pool:
                jobs = [pool.submit(self.check,k,now) for k in keys]
                for job in as_completed(jobs):
                    key,rows,error = job.result()
                    checked = datetime.now(PHT).isoformat()
                    with self.lock:
                        previous = self.state.get(key,{})
                        if rows is not None:
                            self.state[key] = {'events':rows,'updated':checked,'checked':checked}
                        else:
                            self.state[key] = {**previous,'checked':checked,'error':error}
                        self.running.discard(key)
                        self.save_locked()
        finally:
            with self.lock:
                self.running.difference_update(keys)

    def snapshot(self, now, leagues=False):
        with self.lock:
            due = []
            selected = {k:v for k,v in FEEDS.items() if k.startswith('league:')==leagues}
            for key,(_,_,_,minutes,_) in selected.items():
                state = self.state.get(key,{})
                checked = state.get('checked')
                period = 5 if state.get('error') else minutes
                if key not in self.running and (not checked or now-datetime.fromisoformat(checked)>=period*MINUTE):
                    due.append(key)
            if due:
                self.running.update(due)
                threading.Thread(target=self.refresh,args=(due,now),daemon=True).start()
            return {'feeds':[
                {'key':key,'source':source,'ids':ids,'views':views,'loading':key in self.running,
                 **self.state.get(key,{})}
                for key,(source,ids,_,_,views) in selected.items()
            ]}

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = self.path.split('?',1)[0]
        if path in ('/leagues','/leagues/','/sideboard.html'):
            self.send_response(302)
            self.send_header('Location','/?page=leagues' if path.startswith('/leagues') else '/')
            self.end_headers()
            return
        if path=='/':
            body = PAGE.read_bytes()
            media = 'text/html; charset=utf-8'
        elif path in ('/api/feeds','/api/leagues'):
            now = datetime.now(PHT)
            snapshot = self.server.cache.snapshot(now,path=='/api/leagues')
            if path=='/api/leagues':
                snapshot['liveLeagues'] = live_leagues(snapshot['feeds'],now)
            body = json.dumps(snapshot,ensure_ascii=False).encode('utf-8')
            media = 'application/json; charset=utf-8'
        elif path=='/favicon.ico':
            self.send_response(204)
            self.end_headers()
            return
        else:
            # Serve only files inside the bundled site, never arbitrary paths.
            asset = (SITE / unquote(path).lstrip('/')).resolve()
            if not asset.is_relative_to(SITE.resolve()) or not asset.is_file():
                self.send_error(404)
                return
            body = asset.read_bytes()
            media = mimetypes.guess_type(asset.name)[0] or 'application/octet-stream'
        self.send_response(200)
        self.send_header('Content-Type',media)
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--open',action='store_true',help='Open the app in your default browser')
    parser.add_argument('--cache',type=Path,default=CACHE)
    args = parser.parse_args()
    with ThreadingHTTPServer(('127.0.0.1',args.port),Handler) as server:
        server.cache = FeedCache(args.cache)
        url = f'http://127.0.0.1:{server.server_port}/'
        print(f'Sideboard is running at {url}',flush=True)
        print('Keep this window open while using automatic updates. Press Ctrl+C to stop.',flush=True)
        if args.open:
            threading.Thread(target=webbrowser.open,args=(url,),daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass

if __name__=='__main__':
    main()
