"""Refresh public data and notify registered devices about new events."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from urllib.request import Request, urlopen

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'collectors'))
from sideboard_server import FEEDS, PHT

LIVE_LABELS = {
    'nba':'NBA','climb':'Bouldering','skate':'Women’s figure skating','chess':'Chess',
    'lol':'League of Legends','geo':'GeoGuessr','val':'Valorant','uaap':'UAAP',
}
FOLLOW_LABELS = {
    'gsw':'Warriors','tomoa':'Tomoa Narasaki','japan':'Japan bouldering','ami':'Ami Nakai',
    't1lol':'T1 LoL','lewis':'Lewis Hamilton','sen':'Sentinels','prx':'Paper Rex',
    't1val':'T1 Valorant','secret':'Team Secret','ateneo':'Ateneo','saintjude':'Saint Jude',
}
LEAD = timedelta(minutes=15)
LIVE_TTL = timedelta(minutes=12)
STREAM_CALENDARS = {'league:climb-stream':'league:climb','league:skate-stream':'league:skate'}

def read(path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return default

def write(path, value):
    path.write_text(json.dumps(value,ensure_ascii=False,separators=(',',':'))+'\n',encoding='utf-8')

def timestamp(value):
    return datetime.fromisoformat(value.replace('Z','+00:00'))

def refresh(previous, now, force=False):
    def check(entry):
        key,(source,ids,adapter,minutes,views) = entry
        old = previous.get(key,{})
        checked = old.get('checked')
        if not force and checked and timedelta()<=now-timestamp(checked)<timedelta(minutes=(5 if old.get('error') else minutes)):
            state = old
        else:
            try:
                calendar = previous.get(STREAM_CALENDARS.get(key),{})
                day = now.date().isoformat()
                off_day = calendar.get('events') and not calendar.get('error') and not any(
                    row.get('day') and row['day']<=day<=(row.get('last') or row['day']) for row in calendar['events'])
                events = [] if off_day else adapter(now)
                state = {'events':events,'checked':now.isoformat(),'updated':now.isoformat()}
                print(f'{key}: {len(state["events"])} rows',flush=True)
            except Exception as exc:
                print(f'{key}: {type(exc).__name__}',flush=True)
                state = {**old,'checked':now.isoformat(),'error':'Source could not be refreshed'}
        return key,{'key':key,'source':source,'ids':ids,'views':views,'loading':False,**state}
    with ThreadPoolExecutor(max_workers=10) as pool:
        return dict(pool.map(check,FEEDS.items()))

def identifier(*parts):
    return sha256('|'.join(parts).encode()).hexdigest()[:24]

def candidates(feeds, now, delivered):
    out = {}
    for key,feed in feeds.items():
        if feed.get('error') or not feed.get('updated'):
            continue
        age = now-timestamp(feed['updated'])
        for row in feed.get('events',[]):
            start = timestamp(row['start']) if row.get('start') else None
            if key.startswith('league:'):
                if row.get('status')!='live' or age>LIVE_TTL:
                    continue
                league = feed['ids'][0]
                if key in {'league:nba','league:val','league:uaap-live'}:
                    # Match pages can have alternate slugs or transient labels.
                    ref = row['url'].split('?')[0] if key!='league:uaap-live' else row['url']
                    if key=='league:val':
                        ref = ref.split('/')[3]
                    event_id = identifier('live',league,ref)
                else:
                    event_id = identifier('live',league,row['url'],row['title'],row.get('start') or '')
                alert = {'id':event_id,'kind':'live','league':league,'page':'leagues',
                         'title':LIVE_LABELS[league]+' is live','body':row['title'][:210],'ttl':600}
            else:
                if row.get('view')!='upcoming' or not start or not timedelta()<start-now<=LEAD:
                    continue
                max_age = timedelta(minutes=max(15,FEEDS[key][3]*2))
                if age>max_age:
                    continue
                match = str(row.get('key') or row['url'])
                event_id = identifier('start',','.join(sorted(row['ids'])),match,row['title'],row['start'])
                name = ' / '.join(FOLLOW_LABELS.get(id,id) for id in row['ids'])
                alert = {'id':event_id,'kind':'start','ids':row['ids'],'page':'watchlist',
                         'title':f'{name} starts soon'[:100],'body':f"{row['title']} · {start.strftime('%I:%M %p').lstrip('0')} PHT"[:210],
                         'ttl':int((start-now).total_seconds())}
            if event_id not in delivered:
                out[event_id] = alert
    return list(out.values())

def dispatch(alerts):
    if not alerts:
        print('No new alerts due.',flush=True)
        return True
    endpoint = os.environ.get('SIDEB_PUSH_ENDPOINT','')
    secret = os.environ.get('SIDEB_JOB_TOKEN','')
    if not endpoint or not secret:
        print('Push service configuration missing; feed snapshots still published.',flush=True)
        return False
    body = json.dumps({'events':alerts[:50]},ensure_ascii=False).encode()
    request = Request(endpoint+'?action=tick',data=body,
                      headers={'Content-Type':'application/json','Authorization':'Bearer '+secret})
    try:
        with urlopen(request,timeout=65) as response:
            result = json.load(response)
        print(f"Push delivery requests: {result['sent']} accepted, {result['expired']} expired, {result['failed']} failed.",flush=True)
        return not result['failed']
    except (OSError,ValueError,KeyError) as exc:
        print(f'Push dispatch unavailable: {type(exc).__name__}',flush=True)
        return False

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state',required=True,type=Path)
    parser.add_argument('--seed',type=Path)
    parser.add_argument('--no-push',action='store_true')
    parser.add_argument('--force',action='store_true')
    args = parser.parse_args()
    state = args.state
    state.mkdir(parents=True,exist_ok=True)
    now = datetime.now(PHT)
    previous = read(state/'source-state.json',{})
    if not previous and args.seed:
        previous = read(args.seed,{}).get('feeds',{})
    feeds = refresh(previous,now,args.force)
    delivered = {key:value for key,value in read(state/'alert-state.json',{}).items()
                 if now-timestamp(value)<timedelta(days=30)}
    alerts = candidates(feeds,now,delivered)
    dispatched = args.no_push or dispatch(alerts)
    if not args.no_push and dispatched:
        delivered.update((item['id'],now.isoformat()) for item in alerts[:50])
    for filename,league in [('watchlist.json',False),('leagues.json',True)]:
        write(state/filename,{'generatedAt':now.isoformat(),
                              'feeds':[v for k,v in feeds.items() if k.startswith('league:')==league]})
    write(state/'source-state.json',feeds)
    write(state/'alert-state.json',delivered)
    if not dispatched:
        raise SystemExit('Alert dispatch failed. Feed snapshots are available and unsent alerts can be retried.')

if __name__=='__main__':
    main()
