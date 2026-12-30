"""Published live statuses and schedules for Sideboard's Leagues page."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
import json
import re
from urllib.parse import urljoin, urlsplit

from sideboard_sources import (
    CLIMB, ISU, PHT, Document, RIOT_LEAGUES, SKATE_EVENT_PATH, SKATE_SITE, VLR, card, get, grade, html,
    link, match_text, next_stream, records_with, riot, stamp, ua_clock, vlr_list_time, vlr_match,
)

NBA_SCORE = 'https://www.espn.com/nba/scoreboard'
ONLINE_CHESS = 'https://www.chess.com/article/view/broadcasts'
GEO = 'https://www.geoguessr.com/world-championship'
UA_SCHEDULE = 'https://uaap.org/schedule'
UA_STATS = 'https://uaap.livestats.ph'
ATENEO = re.compile(r'\b(?:ateneo|admu|blue eagles)\b',re.I)
VAL_FOLLOWS = {'sentinels':'sen','paper rex':'prx','t1':'t1val','team secret':'secret'}

def event(status, title, detail, url, *, start=None, day=None, last=None, score=''):
    return {
        'status':status, 'title':title, 'detail':detail, 'url':url, 'score':score,
        'start':start.isoformat() if start else None,
        'day':(start.date() if start else day).isoformat() if start or day else None,
        'last':last.isoformat() if last else None,
    }

def visible(rows, now, limit=18):
    live = [r for r in rows if r['status']=='live']
    future = [r for r in rows if r['status']!='live' and
              (not r['day'] or (r['last'] or r['day'])>=now.date().isoformat())]
    return live[:24]+sorted(future,key=lambda r:(r['day'] or '',r['start'] or ''))[:limit]

def nba_live(now):
    # ESPN groups games by the US league date, which can be a day behind
    # Manila. Include both dates plus the next US slate.
    league_days = [now.date()+timedelta(days=delta) for delta in (-1,0,1)]
    def read(day):
        url = 'https://cdn.espn.com/core/nba/scoreboard?xhr=1&date='+day.strftime('%Y%m%d')
        return json.loads(get(url))['content']['sbData']['events']
    with ThreadPoolExecutor(max_workers=3) as pool:
        batches = list(pool.map(read,league_days))
    out = {}
    for game in (g for batch in batches for g in batch):
        start = stamp(game['date'])
        state = game['status']['type']
        url = next((x['href'] for x in game.get('links',[]) if 'summary' in x.get('rel',[])),
                   f"https://www.espn.com/nba/game/_/gameId/{game['id']}")
        if state['state']=='in' and -timedelta(minutes=30)<=now-start<=timedelta(hours=7):
            teams = game['competitions'][0]['competitors']
            scores = ' · '.join(f"{x['team']['abbreviation']} {x['score']}" for x in teams if x.get('score') is not None)
            row = event('live',game['name'],state.get('shortDetail','In progress'),url,start=start,score=scores)
            row['key'] = 'nba:'+str(game['id'])
            if any(str(x['team']['id'])=='9' for x in teams):
                row['ids'] = ['gsw']
            out[game['id']] = row
        elif state['state']=='pre':
            out[game['id']] = event('scheduled',game['name'],'NBA',url,start=start)
    return visible(out.values(),now)

def valorant_live(now):
    url = VLR+'/matches/'
    doc = html(url)
    tiles = list(doc.find('a','match-item'))
    if not tiles:
        raise ValueError('VLR match listing unavailable')
    candidates = []
    day = None
    for node in doc.find():
        if 'wf-label' in node.attrs.get('class','').split():
            match = re.search(r'([A-Z][a-z]+ \d{1,2}, 20\d{2})',node.text())
            if match:
                day = datetime.strptime(match[1],'%B %d, %Y').date()
        if node.tag!='a' or 'match-item' not in node.attrs.get('class','').split():
            continue
        teams = [n.text() for n in node.find(cls='match-item-vs-team-name')]
        if len(teams)!=2:
            continue
        status = match_text(node,'ml-status').upper()
        if day and day>=now.date()-timedelta(days=1) and status in ('LIVE','UPCOMING'):
            candidates.append((status,day,node,teams))

    def match_row(item):
        listed, day, node, teams = item
        url = urljoin(VLR,link(node))
        eta = match_text(node,'ml-eta')
        try:
            status, start, score = vlr_match(html(url),now,eta)
        except (OSError,ValueError):
            status, start, score = '', None, ''
        if status in ('final','inactive'):
            return None
        status = status or ('live' if listed=='LIVE' else 'scheduled')
        if status=='scheduled':
            clock = match_text(node,'match-item-time')
            start = start or vlr_list_time(now,day,clock,eta)
            if (start and start<=now) or (not start and (day<now.date() or bool(clock and eta))):
                return None
        elif not score:
            scores = [n.text() for n in node.find(cls='match-item-vs-team-score')]
            if len(scores)==2 and all(s.isdigit() for s in scores):
                score = '–'.join(scores)
        row = event(status,' vs '.join(teams),match_text(node,'match-item-event'),url,start=start,
                    day=now.date() if status=='live' else day,score=score)
        row['key'] = 'val:'+urlsplit(url).path.split('/')[1]
        row['ids'] = sorted({VAL_FOLLOWS[name.casefold()] for name in teams if name.casefold() in VAL_FOLLOWS})
        return row

    with ThreadPoolExecutor(max_workers=9) as pool:
        return visible([row for row in pool.map(match_row,candidates[:18]) if row],now,8)

LCK_EVENTS = {'lck','lck_cup'}

def lol_live(now):
    leagues = [x['id'] for x in riot('getLeagues')['leagues'] if x['slug'] in RIOT_LEAGUES]
    if not leagues:
        raise ValueError('LoL Esports league list unavailable')
    batch = riot('getSchedule','&leagueId='+','.join(leagues))['schedule']['events']
    # Codes can be shared by unrelated teams. Match both fields from Riot.
    def identity(team):
        return team.get('code'), team.get('name','').casefold()

    members = None
    rows = []
    for game in batch:
        match = game.get('match') or {}
        teams = match.get('teams') or []
        slug = game['league']['slug']
        if len(teams)!=2 or slug not in RIOT_LEAGUES:
            continue
        state = game['state']
        if state not in ('inProgress','unstarted'):
            continue
        start = stamp(game['startTime'])
        if state=='inProgress' and not -timedelta(minutes=30)<=now-start<=timedelta(hours=8):
            continue
        if slug not in LCK_EVENTS:
            if members is None:
                members = {identity(t) for t in riot('getTeams')['teams']
                           if t.get('status')=='active' and (t.get('homeLeague') or {}).get('name')=='LCK'}
                if not members:
                    raise ValueError('LCK team directory unavailable')
            if not any(identity(t) in members for t in teams):
                continue
        elif all(t.get('code') in (None,'','TBD') for t in teams):
            continue
        names = ' vs '.join(team['name'] for team in match['teams'])
        league = game['league']
        detail = league['name']+' · '+game['blockName']
        score = ' · '.join(f"{team['code']} {team['result']['gameWins']}" for team in match['teams']
                           if (team.get('result') or {}).get('gameWins') is not None)
        row = event('live' if state=='inProgress' else 'scheduled',names,detail,
                    'https://lolesports.com/en-US/leagues/'+league['slug'],start=start,score=score)
        if match.get('id'):
            row['key'] = 'lol:'+str(match['id'])
        if any(team['code']=='T1' for team in match['teams']):
            row['ids'] = ['t1lol']
        rows.append(row)
    return visible(rows,now,10)

FEATURED_CHESS = re.compile(
    r'\b(?:W?SCC|Speed Chess Championships?|Titled Tuesday|Champions Chess Tour|Chess\.com Open|'
    r'Global Championship|Freestyle Friday.*Finals?|World (?:Rapid|Blitz|Chess|Cup)|Candidates|'
    r'Grand Chess Tour|Tata Steel Chess|Norway Chess|Chess Olympiad|FIDE Grand Swiss)\b',re.I)


def chess_live(now):
    return official_youtube_live(now,'chess',lambda title:
        FEATURED_CHESS.search(title) and not re.search(r'\b(?:rerun|rebroadcast|replay|vertical)\b',title,re.I))


def chess_online(now):
    raw = get(ONLINE_CHESS)
    rows = {}
    slots = re.findall(r'\["([^"\n]{1,180})","(20\d\d-[^"]+Z)",\d+\s*,',raw)
    if not slots:
        raise ValueError('Chess.com broadcast schedule unavailable')
    for name,when in slots:
        start = stamp(when)
        if start<=now or not FEATURED_CHESS.search(name):
            continue
        name = re.sub(r'^SCC\b','Speed Chess Championship',name,flags=re.I)
        name = re.sub(r'^WSCC\b','Women’s Speed Chess Championship',name,flags=re.I)
        name = name.replace(' - Ro16 - ',' · Round of 16 · ').replace(' - QF - ',' · Quarterfinal · ')
        rows[name,when] = event('scheduled',name,'Chess.com broadcast schedule',ONLINE_CHESS,start=start)
    return visible(rows.values(),now,16)

def chess_lichess(now):
    # Lichess exposes explicit round state, unlike a channel's live-video badge.
    # Recheck the tour's finished flag: the top feed can briefly retain a final.
    data = json.loads(get('https://lichess.org/api/broadcast/top'))
    if not isinstance(data.get('active'), list):
        raise ValueError('Lichess broadcast listing unavailable')
    selected = []
    for item in data['active'] + data.get('upcoming', []):
        if not isinstance(item, dict):
            continue
        tour, rnd = item.get('tour') or {}, item.get('round') or {}
        if FEATURED_CHESS.search(tour.get('name', '')) and tour.get('id') and rnd.get('id'):
            selected.append((tour, rnd))

    def read(pair):
        tour, current = pair
        detail = json.loads(get('https://lichess.org/api/broadcast/'+tour['id']))
        rounds = detail.get('rounds')
        if not isinstance(rounds, list):
            raise ValueError('Lichess round list unavailable')
        out = []
        for rnd in rounds:
            ms = rnd.get('startsAt')
            if not isinstance(ms, (int, float)) or rnd.get('finished') or rnd.get('finishedAt'):
                continue
            start = datetime.fromtimestamp(ms/1000, PHT)
            # A top-feed ongoing flag is required; elapsed time alone is not live.
            live = (rnd.get('id')==current.get('id') and current.get('ongoing') is True
                    and timedelta(minutes=-5)<=now-start<=timedelta(hours=8))
            if not live and start<=now:
                continue
            url = rnd.get('url') or tour.get('url')
            if not url or not url.startswith('https://lichess.org/broadcast/'):
                continue
            row = event('live' if live else 'scheduled',tour['name']+' · '+rnd.get('name','Round'),
                        'Lichess broadcast · '+('live round' if live else 'scheduled round'),url,start=start)
            row['key'] = 'chess:'+str(rnd['id'])
            out.append(row)
        return out

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = [row for batch in pool.map(read,selected[:20]) for row in batch]
    return visible(rows,now,16)


def geo_schedule(raw, region, url, now):
    # The official regional pages publish semantic <time> elements. Their older
    # hydration format is no longer present; do not treat a start time as live.
    doc = Document(raw).root
    sections = [n for n in doc.find('section') if n.attrs.get('aria-label')=='Match day']
    if not sections:
        raise ValueError('GeoGuessr regional match schedule unavailable')
    rows = {}
    label = {'apac':'APAC','emea':'EMEA','americas':'Americas'}[region]
    for section in sections:
        for match in section.find('li'):
            times = [t.attrs.get('datetime') for t in match.find('time') if t.attrs.get('datetime')]
            if not times:
                continue
            start = stamp(times[0])
            # Only an explicit source live marker qualifies as live.
            live = any(n.attrs.get('data-status','').lower()=='live' or
                       n.attrs.get('aria-label','').lower() in ('live','live now')
                       for n in [match,*match.find()])
            if live and not timedelta(minutes=-5)<=now-start<=timedelta(hours=5):
                live = False
            if not live and start<=now:
                continue
            row = event('live' if live else 'scheduled','World League · '+label,
                        'Official GeoGuessr regional schedule',url,start=start)
            # Multiple matches can share a time. Show one regional session.
            row['key'] = 'geo:'+region+':'+start.isoformat()
            rows[row['key']] = row
    return list(rows.values())


def geoguessr_live(now):
    def region(name):
        url = GEO+'/'+name
        return geo_schedule(get(url),name,url,now)
    with ThreadPoolExecutor(max_workers=3) as pool:
        rows = [row for batch in pool.map(region,('apac','emea','americas')) for row in batch]
    return visible(rows,now,24)


def boulder_calendar(now):
    url = CLIMB+'/'
    doc = html(url)
    stream = next_stream(doc)
    rows = {}
    for item in records_with(stream,'type'):
        if item.get('entityCode')!='event':
            continue
        fields = item.get('fields') or {}
        name = fields.get('headline','')
        if not ('World Climbing Series' in name or 'World Climbing Championship' in name):
            continue
        if not any(t.get('slug')=='boulder' for t in item.get('tags',[])):
            continue
        opening = stamp(fields['dateFrom'])
        close = stamp(fields['dateTo'])
        if close<now:
            continue
        href = item.get('url') or fields.get('eventVideoPageUrl') or url
        day = date.fromisoformat(fields['localStartDate'])
        last = max(close.date(),date.fromisoformat(fields['localEndDate']))
        rows[name] = event('window' if opening<=now<=close else 'scheduled',name,
                           fields.get('venue','')+' · Boulder competition window',href,day=day,last=last)
    if not rows:
        # Calendar article may be published before the homepage cards.
        from sideboard_sources import climb_schedule
        for row in climb_schedule(now):
            rows[row['title']] = event('scheduled',row['title'],row['detail'],row['url'],
                                      day=date.fromisoformat(row['date']),
                                      last=date.fromisoformat(row.get('until',row['date'])))
    return visible(rows.values(),now,6)

def skating_women(now):
    calendar = SKATE_SITE+'/en/figure-skating/events/'
    doc = html(calendar)
    rows, upcoming = [], []
    for box in doc.find(cls='events-box'):
        title = next((n.text() for n in box.find('h3')), '')
        if not any(x in title for x in ('Grand Prix','Championships','Team Trophy')) or 'Junior' in title:
            continue
        href = next((urljoin(SKATE_SITE,link(a)) for a in box.find('a') if link(a).startswith(SKATE_EVENT_PATH)),None)
        date_label = next((n.text() for n in box.find('h5')),'')
        dates = re.fullmatch(r'(\d\d)\.(\d\d)-(\d\d)\.(\d\d),\s*(20\d\d)',date_label)
        if dates and href:
            d1,m1,d2,m2,year = map(int,dates.groups())
            first = date(year-(m1>m2),m1,d1)
            last = date(year,m2,d2)
            if last>=now.date()-timedelta(days=1):
                upcoming.append((first,last,title,href))
    if not upcoming:
        raise ValueError('ISU figure skating calendar unavailable')

    def sessions(item):
        first,last,title,href = item
        fallback = event('window' if first<=now.date()<=last else 'scheduled',title,
                         'Event dates · Women’s session times may be pending',href,day=first,last=last)
        if first>now.date()+timedelta(days=14):
            return [fallback]
        try:
            page = html(href)
            url = next((link(x) for x in page.find('a') if urlsplit(link(x)).hostname=='results.isu.org'
                        and '/results/season' in link(x)),None)
            if not url:
                return [fallback]
            results = html(url)
        except (OSError,ValueError):
            return [fallback]
        offset = re.search(r'Local Time, UTC\s*([+−-]\d\d:\d\d)',results.text())
        if not offset:
            return [fallback]
        tz = offset[1].replace('−','-')
        day = None
        found = []
        for row in results.find('tr'):
            cells = [c.text() for c in row.cells()]
            if len(cells)!=4:
                continue
            if re.fullmatch(r'\d\d\.\d\d\.20\d\d',cells[0]):
                day = datetime.strptime(cells[0],'%d.%m.%Y').date()
            if day and cells[2]=='Women' and re.fullmatch(r'\d\d:\d\d:\d\d',cells[1]):
                start = stamp(f'{day.isoformat()}T{cells[1]}{tz}')
                if start.date()>=now.date():
                    segment = next((urljoin(url,link(a)) for a in row.find('a') if link(a)),url)
                    found.append(event('scheduled',title+' · '+cells[3],'Women’s singles · Scheduled session',segment,start=start))
        return found or [fallback]
    with ThreadPoolExecutor(max_workers=3) as pool:
        for batch in pool.map(sessions,sorted(upcoming)[:6]):
            rows.extend(batch)
    return visible(rows,now,8)

def ua_schedule(now):
    rows = []
    for game in json.loads(get('https://uaap.org/api/schedule/list_sport')):
        day = date.fromisoformat(game['date'])
        if day<now.date():
            continue
        when = game.get('time')
        start = stamp(f'{day.isoformat()}T{when}+08:00') if when else None
        people = game.get('participants') or []
        if isinstance(people,dict):
            people = [people.get('light',''),people.get('dark','')]
        is_ateneo = any(ATENEO.search(str(name)) for name in people) or bool(ATENEO.search(game['title']))
        url = urljoin(UA_SCHEDULE,'/stats/'+game['stats_link']) if game.get('stats_link') else UA_SCHEDULE
        rows.append((is_ateneo,event('scheduled',game['title'],f"{game['sport']} · {game['location']}",url,start=start,day=day)))
    return rows

def ua_scoreboards():
    initial = html(UA_STATS+'/')
    pages = set()
    for a in initial.find('a'):
        path = link(a)
        if re.fullmatch(r'/tournaments/uaap-season-\d+-[a-z0-9-]+',path):
            pages.add(path)
    if not pages:
        raise ValueError('UAAP basketball scoreboard unavailable')
    season = max(int(path.split('-')[2]) for path in pages)
    active = sorted(path for path in pages if int(path.split('-')[2])==season)
    def rounds(path):
        board = html(UA_STATS+path)
        games = []
        label = path.split('-')[3:]
        sport = ' '.join(label).replace('women s',"women’s").replace('men s',"men’s").title()
        for a in board.find('a','schedule-box'):
            players = list(a.find(cls='scheduled-team'))
            if len(players)!=2:
                continue
            names = [match_text(p,'team') for p in players]
            scores = [p.text().removeprefix(name).strip() for p,name in zip(players,names)]
            url = urljoin(UA_STATS,link(a))
            state = match_text(a,'schedule-details').lower()
            if state in ('live','final') and all(re.fullmatch(r'\d+',s) for s in scores):
                clock = match_text(a,'live-details')
                if state=='live':
                    if not url.startswith(UA_STATS+'/tournaments/'):
                        continue
                    detail = ua_clock(html(url),names)
                    if not detail:
                        continue
                    state,scores,clock = detail
                games.append((names,scores,sport,state,url,clock))
        return games
    with ThreadPoolExecutor(max_workers=4) as pool:
        return [item for board in pool.map(rounds,active) for item in board]

def uaap_live(now):
    rows = []
    for names,scores,sport,state,url,clock in ua_scoreboards():
        if state!='live':
            continue
        row = event('live',' vs '.join(names),sport+' · '+clock,url,day=now.date(),score='–'.join(scores))
        if any(ATENEO.search(name) for name in names):
            row['ids'] = ['ateneo']
        rows.append(row)
    return rows

def uaap_calendar(now):
    return visible([game for _,game in ua_schedule(now)],now,12)

def ateneo_schedule(now):
    return grade([card('ateneo','upcoming',date.fromisoformat(game['day']),game['title'],game['detail'],game['url'],
                       'See schedule' if not game['start'] else '',note='UAAP schedule',
                       start=stamp(game['start']) if game['start'] else None)
                  for tagged,game in ua_schedule(now) if tagged],now)

def ateneo_scores(now):
    results = []
    by_sport = {}
    for names,scores,sport,state,url,_ in ua_scoreboards():
        if state!='final' or not any(ATENEO.search(n) for n in names):
            continue
        count = by_sport.get(sport,0)
        if count>=4:
            continue
        by_sport[sport] = count+1
        # The league scoreboard omits dates for many final scores.
        results.append({'ids':['ateneo'],'view':'result','date':'','title':' vs '.join(names),
                        'detail':sport+' · UAAP', 'url':url,'value':'–'.join(scores),
                        'note':'Final · Date not published'})
    return results

WNCAA = 'https://wncaaph.com/competition'

def saint_jude_wncaa(now):
    # Read the same public competition catalog used by the WNCAA site.
    # Discover its anonymous web-client credential from its published bundle.
    from urllib.parse import urlencode
    from urllib.request import Request, urlopen
    doc = html(WNCAA)
    bundle = next((s.attrs['src'] for s in doc.find('script')
                   if s.attrs.get('src','').startswith('/assets/index-')),None)
    if not bundle:
        raise ValueError('WNCAA competition catalog not found')
    public = re.search(r'`(https://[a-z0-9]+\.supabase\.co)`,`(eyJ[A-Za-z0-9_.-]+)`',get(urljoin(WNCAA,bundle)))
    if not public:
        raise ValueError('WNCAA public data configuration not found')
    base, key = public.groups()

    def catalog(table, params):
        request = Request(base+'/rest/v1/'+table+'?'+urlencode(params),
                          headers={'apikey':key,'Authorization':'Bearer '+key,'User-Agent':'Sideboard/1.1'})
        with urlopen(request,timeout=12) as response:
            return json.loads(response.read(2_000_000))

    season = catalog('seasons',{'select':'id','is_current':'eq.true','limit':1})[0]['id']
    school = catalog('schools',{'select':'id','short':'eq.SJCS','limit':1})[0]['id']
    select = ('scheduled_at,status,venue,division,home_score,away_score,sport:sports(name),'
              'home:schools!schedules_home_school_id_fkey(short),away:schools!schedules_away_school_id_fkey(short)')
    matches = catalog('schedules',{'select':select,'season_id':f'eq.{season}',
                                   'or':f'(home_school_id.eq.{school},away_school_id.eq.{school})',
                                   'order':'scheduled_at.desc','limit':120})
    rows = []
    for match in matches:
        if not match.get('scheduled_at') or not match.get('home') or not match.get('away'):
            continue
        start = stamp(match['scheduled_at'])
        title = match['home']['short']+' vs '+match['away']['short']
        detail = 'WNCAA · '+match['sport']['name']+' · '+match['division']
        if match['status']=='completed' and all(match.get(k) is not None for k in ('home_score','away_score')):
            score = f"{match['home_score']}–{match['away_score']}"
            rows.append(card('saintjude','result',start.date(),title,detail,WNCAA,score,'Final · home–away'))
        elif match['status']=='upcoming' and start>=now:
            rows.append(card('saintjude','upcoming',start.date(),title,detail,WNCAA,
                             note=match.get('venue') or 'WNCAA schedule',start=start))
        elif match['status'] in ('live','in_progress') and timedelta()<=now-start<=timedelta(hours=7):
            score = f"{match['home_score']}–{match['away_score']}" if all(match.get(k) is not None for k in ('home_score','away_score')) else ''
            rows.append(card('saintjude','live',start.date(),title,detail,WNCAA,score,'Live',start=start))
    return grade(rows,now)

def official_youtube_live(now, handle, title_filter):
    channel = 'https://www.youtube.com/@'+handle+'/streams'
    raw = get(channel)
    embedded = re.search(r'\bytInitialData\s*=\s*(\{)',raw)
    if not embedded:
        raise ValueError('Official broadcast listing unavailable')
    data,_ = json.JSONDecoder().raw_decode(raw[embedded.start(1):])
    rows = {}
    stack = [data]
    while stack:
        node = stack.pop()
        if isinstance(node,list):
            stack.extend(node)
        elif isinstance(node,dict):
            stack.extend(node.values())
            for key in ('lockupViewModel','videoRenderer','gridVideoRenderer'):
                item = node.get(key)
                if not isinstance(item,dict):
                    continue
                title = (item.get('metadata',{}).get('lockupMetadataViewModel',{}).get('title',{}).get('content')
                         or ' '.join(r.get('text','') for r in item.get('title',{}).get('runs',[])))
                ident = item.get('contentId') or item.get('videoId','')
                if not title_filter(title) or not re.fullmatch(r'[A-Za-z0-9_-]{11}',ident):
                    continue
                status = json.dumps(item)
                if not re.search(r'BADGE_STYLE_TYPE_LIVE_NOW|THUMBNAIL_OVERLAY_BADGE_STYLE_LIVE\b|"style": "LIVE"',status):
                    continue
                rows[ident] = event('live',title,'Official live broadcast','https://www.youtube.com/watch?v='+ident)
    return list(rows.values())

def boulder_broadcast(now):
    return official_youtube_live(now,'worldclimbing',lambda title:bool(re.search(r'\bboulder(?:ing)?\b',title,re.I)))

def women_skating_broadcast(now):
    return official_youtube_live(now,'SkatingISU',lambda title:bool(re.search(
        r'\bwomen(?:’s|\x27s)?\b',title,re.I)) and not re.search(r'\bjunior\b',title,re.I))
