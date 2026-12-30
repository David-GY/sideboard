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
from sideboard_widget import live_leagues

FOLLOW_LABELS = {
    'gsw':'Warriors','tomoa':'Tomoa Narasaki','japan':'Japan bouldering','ami':'Ami Nakai',
    't1lol':'T1 LoL','lewis':'Lewis Hamilton','sen':'Sentinels','prx':'Paper Rex',
    't1val':'T1 Valorant','secret':'Team Secret','ateneo':'Ateneo','saintjude':'Saint Jude',
    'wolfe':'Wolfe Glick','eala':'Alex Eala',
}
LEAD = timedelta(minutes=15)
LIVE_TTL = timedelta(minutes=12)
WATCHLIST_LIVE = 'watchlist:live'
LIVE_PARTICIPANTS = {
    'league:nba':{'gsw'}, 'league:lol-lck':{'t1lol'}, 'league:uaap-live':{'ateneo'},
    'league:val':{'sen','prx','t1val','secret'}, 'league:vgc-stream':{'wolfe'},
}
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
                if key=='league:uaap-live':
                    # Re-fetching an unchanged tile is not evidence of ongoing play.
                    progress = {}
                    state['events'] = []
                    for row in events:
                        marker = (row['detail'],row['score'])
                        prior = old.get('progress',{}).get(row['url'],{})
                        since = prior['since'] if tuple(prior.get('marker',()))==marker else now.isoformat()
                        progress[row['url']] = {'marker':marker,'since':since}
                        if now-timestamp(since)<timedelta(minutes=30):
                            state['events'].append(row)
                    state['progress'] = progress
                print(f'{key}: {len(state["events"])} rows',flush=True)
            except Exception as exc:
                print(f'{key}: {type(exc).__name__}',flush=True)
                state = {**old,'checked':now.isoformat(),'error':'Source could not be refreshed'}
        return key,{'key':key,'source':source,'ids':ids,'views':views,'loading':False,**state}
    with ThreadPoolExecutor(max_workers=10) as pool:
        feeds = dict(pool.map(check,FEEDS.items()))
    feeds[WATCHLIST_LIVE] = live_follows(feeds,now)
    return feeds


def live_follows(feeds, now):
    rows = []
    for key, feed in feeds.items():
        updated = feed.get('updated')
        if key not in LIVE_PARTICIPANTS or feed.get('error') or not updated or now-timestamp(updated)>LIVE_TTL:
            continue
        for row in feed.get('events', []):
            ids = [ident for ident in row.get('ids', []) if ident in LIVE_PARTICIPANTS[key]]
            if row.get('status')!='live' or not ids:
                continue
            rows.append({**row, 'ids':ids, 'view':'live', 'date':row['day'] or now.date().isoformat(),
                         'value':row.get('score',''), 'note':'Live', 'observed':updated})
    return {'key':WATCHLIST_LIVE, 'source':'Live scoreboards', 'ids':sorted({ident for row in rows for ident in row['ids']}),
            'views':['live'], 'loading':False, 'updated':now.isoformat(), 'events':rows}

def identifier(*parts):
    return sha256('|'.join(parts).encode()).hexdigest()[:24]

def candidates(feeds, now, delivered):
    out = {}
    for key,feed in feeds.items():
        if key.startswith('league:') or feed.get('error') or not feed.get('updated'):
            continue
        if key!=WATCHLIST_LIVE and key not in FEEDS:
            continue
        allowed = FOLLOW_LABELS if key==WATCHLIST_LIVE else FEEDS[key][1]
        # A shared Valorant match can be reported by both teams and the live feed.
        # Keep all participants on its single delivery ID, then filter per device.
        if key.startswith('vlr:'):
            allowed = LIVE_PARTICIPANTS['league:val']
        age = now-timestamp(feed['updated'])
        for row in feed.get('events',[]):
            ids = [ident for ident in row.get('ids', []) if ident in FOLLOW_LABELS and ident in allowed]
            if not ids:
                continue
            name = ' / '.join(FOLLOW_LABELS[ident] for ident in ids)
            match = str(row.get('key') or row['url'])
            if row.get('view')=='live':
                observed = timestamp(row.get('observed') or feed['updated'])
                if now-observed>LIVE_TTL:
                    continue
                # A source event ID is stable even when the matchup title or clock changes.
                unique = () if row.get('key') else (row['title'],row.get('start') or '')
                event_id = identifier('follow-live',match,*unique)
                alert = {'id':event_id,'kind':'live','ids':ids,'page':'watchlist',
                         'title':f'{name} is live'[:100],'body':row['title'][:210],'ttl':600}
            else:
                start = timestamp(row['start']) if row.get('start') else None
                if row.get('view')!='upcoming' or not start or not timedelta()<start-now<=LEAD:
                    continue
                max_age = timedelta(minutes=max(15,FEEDS[key][3]*2))
                if age>max_age:
                    continue
                event_id = identifier('start',','.join(sorted(ids)),match,row['title'],row['start'])
                alert = {'id':event_id,'kind':'start','ids':ids,'page':'watchlist',
                         'title':f'{name} starts soon'[:100],'body':f"{row['title']} · {start.strftime('%I:%M %p').lstrip('0')} PHT"[:210],
                         'ttl':int((start-now).total_seconds())}
            if event_id not in delivered:
                alert['labels'] = [FOLLOW_LABELS[ident] for ident in ids]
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
                              'feeds':[v for k,v in feeds.items() if k.startswith('league:')==league],
                              **({'liveLeagues':live_leagues(feeds.values(),now)} if league else {})})
    write(state/'source-state.json',feeds)
    write(state/'alert-state.json',delivered)
    if not dispatched:
        raise SystemExit('Alert dispatch failed. Feed snapshots are available and unsent alerts can be retried.')

if __name__=='__main__':
    main()
