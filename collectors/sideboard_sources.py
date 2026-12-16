"""Source adapters for the local Sideboard app."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
import json
import re
from urllib.parse import quote, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

PHT = timezone(timedelta(hours=8))
NBA = 'https://www.espn.com/nba/team/schedule/_/name/gs'
VLR = 'https://www.vlr.gg'
F1 = 'https://www.formula1.com'
JOLPI = 'https://api.jolpi.ca/ergast/f1'
CLIMB = 'https://www.worldclimbing.com'
ISU = 'https://results.isu.org'
BIO = ISU + '/bios/isufs00111516.htm'
AMI = 'isufs00111516.htm'
MONTHS = {datetime(2000, month, 1).strftime('%b').lower():month for month in range(1,13)}

def get(url):
    request = Request(url, headers={'User-Agent':'Sideboard/1.1', 'Accept':'*/*'})
    with urlopen(request, timeout=12) as response:
        payload = response.read(12_000_001)
        if len(payload) > 12_000_000:
            raise ValueError('Source response exceeds size limit')
        return payload.decode(response.headers.get_content_charset() or 'utf-8', errors='replace')

class Node:
    def __init__(self, tag='', attrs=()):
        self.tag = tag
        self.attrs = dict(attrs)
        self.parts = []

    def find(self, tag=None, cls=None):
        for part in self.parts:
            if isinstance(part, Node):
                if (tag is None or part.tag == tag) and (cls is None or cls in part.attrs.get('class','').split()):
                    yield part
                yield from part.find(tag, cls)

    def raw(self):
        return ''.join(part if isinstance(part, str) else part.raw() for part in self.parts)

    def text(self):
        return ' '.join(self.raw().split())

    def cells(self):
        return [part for part in self.parts if isinstance(part, Node) and part.tag in ('td','th')]

class Document(HTMLParser):
    void = set('area base br col embed hr img input link meta param source track wbr'.split())

    def __init__(self, source):
        super().__init__()
        self.root = Node()
        self.stack = [self.root]
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        if tag in ('td','th') and self.stack[-1].tag in ('td','th'):
            self.stack.pop()
        node = Node(tag, attrs)
        self.stack[-1].parts.append(node)
        if tag not in self.void:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.void:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        self.stack[-1].parts.append(data)

def html(url):
    return Document(get(url)).root

def link(node):
    return node.attrs.get('href') or ''

def match_text(node, cls):
    return next((n.text() for n in node.find(cls=cls)), '')

def ua_clock(doc,names):
    board = next((n for n in doc.find() if n.attrs.get('id')=='scoreboard'),None)
    if not board or [n.text() for n in board.find(cls='team_code')]!=names:
        return None
    scores = [n.text() for n in board.find(cls='team_score')]
    period = match_text(board,'period').upper()
    clock = match_text(board,'clock')
    if len(scores)!=2 or not all(s.isdigit() for s in scores):
        return None
    ended = re.search(r'\b(?:PERIOD [4-9]|OT\d*|OVERTIME)\b',period) and re.fullmatch(r'0+:00(?:\.0+)?',clock)
    if 'FINAL' in period or (ended and scores[0]!=scores[1]):
        return 'final',scores,'Final'
    if not period or not clock:
        return None
    return 'live',scores,period+' '+clock


def stamp(value):
    dt = datetime.fromisoformat(value.replace('Z','+00:00'))
    if dt.tzinfo is None:
        raise ValueError('Missing source timezone')
    return dt.astimezone(PHT)

def card(ids, view, day, title, detail, url, value='', note='', start=None, until=None):
    if isinstance(ids, str):
        ids = [ids]
    row = dict(ids=ids, view=view, date=day.isoformat(), title=title[:180],
               detail=detail[:220], url=url, value=value[:55], note=note[:100])
    if start:
        row['start'] = start.isoformat()
    if until:
        row['until'] = until.isoformat()
    return row

def next_stream(doc):
    decoder = json.JSONDecoder()
    chunks = []
    for script in doc.find('script'):
        source = script.raw()
        marker = 'self.__next_f.push([1,'
        if source.startswith(marker):
            try:
                chunks.append(decoder.raw_decode(source[len(marker):])[0])
            except ValueError:
                continue
    return ''.join(chunks)

def records_with(source, marker):
    decoder = json.JSONDecoder()
    for item in re.finditer(re.escape('{"' + marker + '":'), source):
        try:
            value, _ = decoder.raw_decode(source[item.start():])
        except ValueError:
            continue
        if isinstance(value, dict):
            yield value

def grade(rows, now, result_limit=12, upcoming_limit=14):
    rows = list(rows)
    recent = sorted((r for r in rows if r['view']=='result' and r['date']<=now.date().isoformat()),
                    key=lambda r:(r['date'],r.get('start','')), reverse=True)[:result_limit]
    future = sorted((r for r in rows if r['view']=='upcoming' and
                    (r.get('until',r['date'])>=now.date().isoformat())),
                    key=lambda r:(r['date'],r.get('start','')))[:upcoming_limit]
    return [r for r in rows if r['view']=='live']+recent+future

def warriors(now):
    season = now.year + (now.month>=8)
    url = f'{NBA}/season/{season}?country=us'
    try:
        doc = html(url)
    except OSError:
        return warriors_reference(now,season)
    data = '\n'.join(n.raw() for n in doc.find('script'))
    rows = []
    seen = set()
    for game in records_with(data,'date'):
        if not isinstance(game.get('date'),dict) or 'opponent' not in game:
            continue
        tip = stamp(game['date']['date'])
        game_time = game['time']
        game_url = game_time.get('link') or url
        if game_url in seen:
            continue
        seen.add(game_url)
        opponent = game['opponent']
        title = 'Warriors '+('at' if opponent.get('homeAwaySymbol')=='@' else 'vs')+' '+opponent['displayName']
        detail = 'NBA · '+game['seasonType']['name']
        result = game.get('result') or {}
        if game['status'].get('completed') and result.get('currentTeamScore') is not None:
            score = f"{result['winLossSymbol']} {result['currentTeamScore']}–{result['opponentTeamScore']}"
            rows.append(card('gsw','result',tip.date(),title,detail,game_url,score,game['status']['description']))
        elif game_time.get('tbd') or game['date'].get('isTimeTBD'):
            rows.append(card('gsw','upcoming',tip.date(),title,detail,game_url,'Time TBA','ESPN schedule'))
        elif game['status']['state']=='pre':
            rows.append(card('gsw','upcoming',tip.date(),title,detail,game_url,note='Tipoff (PHT)',start=tip))
    if not rows:
        return warriors_reference(now,season)
    return grade(rows,now)

def warriors_reference(now,season):
    reference = 'https://www.basketball-reference.com'
    url = f'{reference}/teams/GSW/{season}_games.html'
    eastern = ZoneInfo('America/New_York')
    rows = []
    for tr in html(url).find('tr'):
        nodes = {c.attrs.get('data-stat'):c for c in tr.cells()}
        if not {'date_game','opp_name','game_start_time'}.issubset(nodes):
            continue
        game_day = nodes['date_game'].text()
        opponent = nodes['opp_name'].text()
        if not game_day or not opponent:
            continue
        value = {key:item.text() for key,item in nodes.items()}
        day = datetime.strptime(game_day,'%a, %b %d, %Y').date()
        time = value.get('game_start_time','')
        moment = datetime.strptime(time.upper()+'M','%I:%M%p').time() if re.fullmatch(r'\d{1,2}:\d\d[ap]',time) else None
        start = datetime.combine(day,moment,eastern).astimezone(PHT) if moment else None
        title = 'Warriors '+('at' if value.get('game_location')=='@' else 'vs')+' '+opponent
        box = next((link(a) for a in tr.find('a') if link(a).startswith('/boxscores/') and link(a).endswith('.html')),'')
        game_url = urljoin(reference,box) if box and value.get('game_result') else url
        if value.get('game_result') in ('W','L') and value.get('pts') and value.get('opp_pts'):
            score = f"{value['game_result']} {value['pts']}–{value['opp_pts']}"
            rows.append(card('gsw','result',start.date() if start else day,title,'NBA · Basketball Reference',
                             game_url,score,'Final'))
        elif (start and start>now) or (not start and day>=now.date()):
            rows.append(card('gsw','upcoming',start.date() if start else day,title,'NBA · Basketball Reference',
                             game_url,'' if start else 'Time TBA','Tipoff (PHT)' if start else 'Schedule',start=start))
    if not rows:
        raise ValueError('Warriors schedule and results unavailable')
    return grade(rows,now)

VAL_TEAMS = {'sen':'2/sentinels','prx':'624/paper-rex','t1val':'14/t1','secret':'6199/team-secret'}
VAL_TAGS = {'SEN':'sen','PRX':'prx','T1':'t1val','TS':'secret'}

VLR_OFFSETS = {'UTC':0,'GMT':0,'PST':-8,'PDT':-7,'EST':-5,'EDT':-4,'PHT':8}


def vlr_time(now, eta, *, absolute=None, wall=None, zone=None):
    """Use the match countdown to verify the displayed local time."""
    units = {'d':86400,'h':3600,'m':60,'s':1}
    parts = re.findall(r'(\d+)([dhms])',eta) if re.fullmatch(r'(?:\d+[dhms]\s*)+',eta) else []
    zoned = wall.replace(tzinfo=timezone(timedelta(hours=VLR_OFFSETS[zone]))) if wall and zone in VLR_OFFSETS else None
    if parts:
        estimated = now+timedelta(seconds=sum(int(value)*units[unit] for value,unit in parts))
        candidates = [time for time in (absolute,zoned,wall.replace(tzinfo=PHT) if wall else None) if time]
        if candidates:
            closest = min(candidates,key=lambda time:abs(time-estimated))
            if abs(closest-estimated)<=timedelta(seconds=min(units[unit] for _,unit in parts)+120):
                return closest.astimezone(PHT)
        return None
    if absolute and (not wall or zoned==absolute):
        return absolute.astimezone(PHT)
    return None


def vlr_list_time(now, day, clock, eta):
    match = re.fullmatch(r'\d{1,2}:\d{2}\s+[AP]M',clock,re.I)
    if not match:
        return None
    wall = datetime.combine(day,datetime.strptime(clock.upper(),'%I:%M %p').time())
    return vlr_time(now,eta,wall=wall)


def vlr_match(page, now, eta=''):
    header = next(page.find(cls='match-header-vs-score'),None)
    phase = match_text(header,'match-header-vs-note').lower() if header else ''
    status = {'live':'live','final':'final','completed':'final','upcoming':'scheduled',
              'cancelled':'inactive','canceled':'inactive','postponed':'inactive'}.get(phase,'')
    if re.fullmatch(r'(?:\d+[dhms]\s*)+',phase):
        status, eta = 'scheduled', phase
    elif status in ('live','final','inactive'):
        eta = ''
    tally = re.fullmatch(r'(\d+)\s*:\s*(\d+)',match_text(header,'sp-hide')) if header else None
    teams = [match_text(team,'wf-title-med') for team in page.find(cls='match-header-link-name')]
    score = ' · '.join(f'{name} {value}' for name,value in zip(teams,tally.groups())) if tally and len(teams)==2 else ''
    date_area = next(page.find(cls='match-header-date'),None)
    if not date_area:
        return status, None, score
    markers = {node.attrs.get('data-moment-format'):node for node in date_area.find(cls='moment-tz-convert')}
    clock = markers.get('h:mm A z')
    day = markers.get('dddd, MMMM D')
    value = (clock.attrs.get('data-utc-ts') or clock.attrs.get('data-timestamp')) if clock else None
    absolute = None
    if value:
        try:
            if value.isdigit():
                absolute = datetime.fromtimestamp(int(value),timezone.utc)
            else:
                parsed = datetime.fromisoformat(value)
                absolute = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except (ValueError,OverflowError,OSError):
            pass
    display = re.fullmatch(r'(\d{1,2}:\d\d [AP]M) ([A-Z]+)',clock.text()) if clock else None
    wall = None
    if display and day:
        year = (absolute or now).year
        try:
            wall = datetime.strptime(f'{year} {day.text()} {display[1]}','%Y %A, %B %d %I:%M %p')
            if wall.date().month==1 and (absolute or now).month==12:
                wall = wall.replace(year=year+1)
            elif wall.date().month==12 and (absolute or now).month==1:
                wall = wall.replace(year=year-1)
        except ValueError:
            pass
    return status, vlr_time(now,eta,absolute=absolute,wall=wall,zone=display[2] if display else None), score

def valorant(now, team):
    url = f'{VLR}/team/{VAL_TEAMS[team]}'
    doc = html(url)
    matches = list(doc.find('a','m-item'))
    if not any('team-header' in n.attrs.get('class','') for n in doc.find('div')) or not matches:
        raise ValueError('VLR team match listing unavailable')
    rows, upcoming = [], []
    def check_match(item):
        when, ids, title, event, match_url, clock, eta = item
        try:
            status, start, score = vlr_match(html(match_url),now,eta)
        except (OSError, ValueError):
            status, start, score = '', None, ''
        if not start and status not in ('live','final','inactive'):
            start = vlr_list_time(now,when,clock,eta)
        day = start.date() if start else when
        if status=='final':
            row = card(ids,'result',min(day,now.date()),title,event,match_url,score,'Final',start=start)
        elif status=='live':
            row = card(ids,'live',now.date(),title,event,match_url,score,'Live',start=start)
        elif status=='inactive' or (start and start<=now) or (
                not start and (day<now.date() or bool(clock and eta))):
            return None
        else:
            note = 'Scheduled start (PHT)' if start else 'Start time TBA'
            row = card(ids,'upcoming',day,title,event,match_url,note=note,start=start)
        row['key'] = 'val:'+urlsplit(match_url).path.split('/')[1]
        return row
    for tile in matches:
        names = [n.text() for n in tile.find(cls='m-item-team-name')]
        tags = [n.text() for n in tile.find(cls='m-item-team-tag')]
        ids = sorted({VAL_TAGS[t] for t in tags if t in VAL_TAGS})
        raw_date = match_text(tile,'m-item-date')
        match_day = re.search(r'\d{4}/\d{2}/\d{2}',raw_date)
        score_node = next(tile.find(cls='m-item-result'),None)
        match_url = urljoin(VLR,link(tile))
        if len(names)!=2 or len(tags)!=2 or team not in ids or not match_day or score_node is None:
            continue
        when = date.fromisoformat(match_day[0].replace('/','-'))
        event = match_text(tile,'m-item-event')
        title = ' vs '.join(names)
        score = re.fullmatch(r'(\d+)\s*:\s*(\d+)',score_node.text())
        classes = score_node.attrs.get('class','').split()
        if score and ('mod-win' in classes or 'mod-loss' in classes):
            value = f'{tags[0]} {score[1]}–{score[2]} {tags[1]}'
            row = card(ids,'result',when,title,event,match_url,value,'Final · VLR date')
            row['key'] = 'val:'+urlsplit(match_url).path.split('/')[1]
            rows.append(row)
        elif ('mod-tbd' in classes or score) and when>=now.date()-timedelta(days=1):
            clock = raw_date.removeprefix(match_day[0]).strip()
            eta = match_text(score_node,'rm-item-score-eta')
            upcoming.append((when,ids,title,event,match_url,clock,eta))
    if not rows and not upcoming:
        raise ValueError('VLR team rows could not be read')
    with ThreadPoolExecutor(max_workers=4) as pool:
        rows.extend(row for row in pool.map(check_match,upcoming[:5]) if row)
    return grade(rows,now,result_limit=8,upcoming_limit=5)

def f1_results(now):
    url = f'{JOLPI}/{now.year}/drivers/hamilton/results/?limit=40'
    races = json.loads(get(url))['MRData']['RaceTable']['Races']
    if not races and now.month<=4:
        races = json.loads(get(f'{JOLPI}/{now.year-1}/drivers/hamilton/results/?limit=40'))['MRData']['RaceTable']['Races']
    if not races:
        raise ValueError('No Hamilton results returned')
    rows = []
    for race in races:
        result = race['Results'][0]
        value = ('P'+result['position'] if result['positionText'].isdigit()
                 else result.get('status','Unclassified'))
        row = card('lewis','result',date.fromisoformat(race['date']),race['raceName'],
                   result['Constructor']['name']+' · '+race['Circuit']['circuitName'],
                   race['url'],value,result['points']+' championship points')
        grid = result.get('grid')
        fields = [('Driver', 'Lewis Hamilton'), ('Started', 'P'+grid if grid and grid != '0' else None),
                  ('Finish', value), ('Laps', result.get('laps')), ('Points', result.get('points')),
                  ('Status', result.get('status')), ('Time or gap', (result.get('Time') or {}).get('time'))]
        row['metrics'] = [[label, stat] for label, stat in fields if stat is not None]
        rows.append(row)
    return grade(rows,now)

def published_range(value, year, default_month=None):
    value = value.replace('–','-').replace('—','-').strip()
    found = re.fullmatch(r'(\d{1,2})(?:\s+([A-Za-z]+))?(?:\s*-\s*(\d{1,2})(?:\s+([A-Za-z]+))?)?', value)
    if not found:
        return None
    d1,m1,d2,m2 = found.groups()
    first_month = MONTHS[(m1 or m2)[:3].lower()] if m1 or m2 else default_month
    last_month = MONTHS[m2[:3].lower()] if m2 else first_month
    if not first_month:
        return None
    return date(year,first_month,int(d1)), date(year,last_month,int(d2 or d1))

def f1_schedule(now):
    rows = []
    for year in (now.year,now.year+1):
        url = f'{F1}/en/racing/{year}'
        try:
            doc = html(url)
        except OSError:
            if year==now.year:
                raise
            continue
        for a in doc.find('a'):
            href = link(a)
            if not re.fullmatch(fr'/en/racing/{year}/[a-z-]+',href):
                continue
            text = a.text()
            label = re.search(r'(ROUND\s*\d+).*?(FORMULA\s*1\s+.*?\b'+str(year)+r')\s*(\d{1,2}(?:\s+[A-Za-z]{3})?\s*-\s*\d{1,2}\s+[A-Za-z]{3})',text,re.I)
            if not label:
                continue
            dates = published_range(label[3],year)
            if not dates:
                continue
            first,last = dates
            title = label[2].title().replace('Formula 1 ','').removesuffix(' '+str(year))
            rows.append(card('lewis','upcoming',first,title,'Formula 1 · '+label[1].title(),
                             urljoin(F1,href),label[3],'Race weekend · Driver entry subject to change',until=last))
    if not rows:
        raise ValueError('Formula 1 calendar not recognized')
    calendar = grade(rows,now,upcoming_limit=8)
    def race_sessions(row):
        try:
            stream = next_stream(html(row['url']))
            sessions = {}
            for session in records_with(stream,'shortName'):
                name = session.get('shortName')
                if name not in {'Race','Sprint','Qualifying','Sprint Qualifying'} or not session.get('gmtOffset'):
                    continue
                start = stamp(session['startTime']+session['gmtOffset'])
                if start>=now:
                    sessions[name] = card('lewis','upcoming',start.date(),row['title']+' · '+name,
                                          'Formula 1 · Published session time',row['url'],
                                          note='Session start (PHT)',start=start)
            return list(sessions.values()) or [row]
        except (OSError,KeyError,ValueError):
            return [row]
    with ThreadPoolExecutor(max_workers=2) as pool:
        timed = [r for batch in pool.map(race_sessions,calendar[:2]) for r in batch]
    return grade(timed+calendar[2:],now,upcoming_limit=12)

RIOT_GATEWAY = 'https://esports-api.lolesports.com/persisted/gw'
# This is the published LoL Esports web-client identifier. It is shared by the
# public viewer, may be rotated by Riot, and grants no account access.
RIOT_VIEWER_KEY = '0TvQnueqKa5mxJntVWt0w4LpLfEkrV1Ta8rQBb9Z'
RIOT_LEAGUES = ('lck','worlds','msi','first_stand','lck_cup')

def riot(resource, args=''):
    url = f'{RIOT_GATEWAY}/{resource}?hl=en-US{args}'
    headers = {'x-api-key':RIOT_VIEWER_KEY,'User-Agent':'Sideboard/1.1'}
    with urlopen(Request(url,headers=headers),timeout=12) as response:
        return json.loads(response.read(4_000_000))['data']

def t1_lol(now):
    leagues = [item['id'] for item in riot('getLeagues')['leagues'] if item['slug'] in RIOT_LEAGUES]
    if not leagues:
        raise ValueError('LoL Esports league list unavailable')
    args = '&leagueId='+','.join(leagues)
    schedule = riot('getSchedule',args)['schedule']
    matches = list(schedule['events'])
    # The main feed window can roll entirely into the next season.
    if schedule.get('pages',{}).get('older'):
        older = quote(schedule['pages']['older'],safe='')
        matches += riot('getSchedule',args+'&pageToken='+older)['schedule']['events']
    rows = {}
    for game in matches:
        match = game.get('match') or {}
        teams = match.get('teams',[])
        if len(teams)!=2 or not any(team.get('code')=='T1' for team in teams):
            continue
        start = stamp(game['startTime'])
        ident = match['id']
        league = game['league']
        url = f"https://lolesports.com/en-US/leagues/{league['slug']}"
        title = ' vs '.join(team['name'] for team in teams)
        detail = league['name']+' · '+game['blockName']
        if game['state']=='completed' and all(team.get('result') for team in teams):
            value = '–'.join(str(team['result']['gameWins']) for team in teams)
            rows[ident] = card('t1lol','result',start.date(),title,detail,url,value,'Final · team order above')
            rows[ident]['key'] = 'lol:'+ident
        elif game['state']=='unstarted':
            rows[ident] = card('t1lol','upcoming',start.date(),title,detail,url,note='Scheduled start (PHT)',start=start)
            rows[ident]['key'] = 'lol:'+ident
    if not rows:
        raise ValueError('No T1 matches were present in the LoL Esports schedule window')
    return grade(rows.values(),now)

WC_ATHLETES = {
    'Tomoa Narasaki':'2276/tomoa-narasaki', 'Sorato Anraku':'13040/-',
    'Mao Nakamura':'2327/mao-nakamura','Anon Matsufuji':'12297/anon-matsufuji',
    'Miho Nonaka':'2294/miho-nonaka','Futaba Ito':'2357/futaba-ito',
}

def climb_profile(now, name):
    url = CLIMB+'/athlete/'+WC_ATHLETES[name]
    source = next_stream(html(url))
    rows = []
    for item in records_with(source,'season'):
        if item.get('discipline')!='boulder' or not item.get('rank') or 'event_id' not in item:
            continue
        day = date.fromisoformat(item['date'])
        ids = ['tomoa','japan'] if name=='Tomoa Narasaki' else ['japan']
        placement = '#'+str(item['rank'])
        row = card(ids,'result',day,item['event_name'],
                   f"{name} · {item['category_name']} Boulder · {item['event_location']}",url,
                   placement,'Published athlete placement')
        row['metrics'] = [['Climber',name], ['Placement',placement], ['Category',item['category_name']+' Boulder']]
        rows.append(row)
    if not rows:
        raise ValueError('World Climbing boulder profile results unavailable')
    return grade(rows,now,result_limit=6)

def climb_schedule(now):
    # Published calendars give competition dates. They do not confirm entries.
    cal_url = CLIMB+'/calendar'
    doc = html(cal_url)
    rows = []
    for listing in doc.find(cls='card__event-horizontal'):
        if not any(listing.find(cls='text-discipline-boulder')):
            continue
        a = next((a for a in listing.find('a') if '/events/' in link(a) and
                  ('World Climbing Series' in a.text() or 'World Climbing Championship' in a.text())),None)
        if not a:
            continue
        title = a.text()
        caption = match_text(listing,'d3-ty-caption')
        day_range = match_text(listing,'d3-ty-caption-large')
        datestr = re.fullmatch(r'([A-Za-z]+) (20\d{2})',caption)
        if not datestr:
            continue
        dates = published_range(day_range+' '+datestr[1],int(datestr[2]))
        if dates:
            rows.append(card(['tomoa','japan'],'upcoming',dates[0],title,'International bouldering calendar',
                             link(a),day_range+' '+datestr[1],'Entries unconfirmed',until=dates[1]))
    # World Climbing sometimes publishes the next calendar as a news table
    # before switching the main calendar to the new season.
    year = now.year+1 if now.month>=9 else now.year
    announcement = CLIMB+f'/news/world-climbing-unveils-{year}-international-competition-calendar'
    try:
        article = html(announcement)
    except OSError:
        article = None
    if article is not None:
        for tr in article.find('tr'):
            cells = [c.text() for c in tr.cells()]
            if len(cells)!=3 or 'Boulder' not in cells[2] or 'Para' in cells[2]:
                continue
            dates = published_range(cells[0],year)
            if dates and not any(r['date']==dates[0].isoformat() and cells[1].split(' (')[0] in r['title'] for r in rows):
                rows.append(card(['tomoa','japan'],'upcoming',dates[0],cells[1]+' · Boulder',
                                 'World Climbing international calendar',announcement,cells[0],'Entries unconfirmed',until=dates[1]))
    if not rows:
        raise ValueError('World Climbing calendar layout unavailable')
    return grade(rows,now,result_limit=0,upcoming_limit=6)

SKATE_SITE = 'https://isu-skating.com'
SKATE_EVENT_PATH = '/en/figure-skating/events/eventdetail/'

def isu_score_rows(now, url, event, document):
    offset = re.search(r'Local Time, UTC\s*([+−-]\d\d:\d\d)',document.text())
    rows, day = [], None
    if not offset:
        return rows
    offset = offset[1].replace('−','-')
    entries = [urljoin(url,link(a)) for a in document.find('a') if a.text()=='Entries' and link(a)]
    # Scan only the senior women's entry list. Its index row is immediately
    # followed by that category's Short Program and Free Skating rows.
    entry = None
    for row in document.find('tr'):
        cells = row.cells()
        if cells and cells[0].text()=='Women':
            entry = next((urljoin(url,link(a)) for a in row.find('a') if a.text()=='Entries' and link(a)),None)
            if entry:
                break
    if not entry or entry not in entries:
        return rows
    if not any(link(a).endswith(AMI) for a in html(entry).find('a')):
        return rows
    for r in document.find('tr'):
        values = [c.text() for c in r.cells()]
        if len(values)==4 and re.fullmatch(r'\d\d\.\d\d\.\d{4}',values[0]):
            day = datetime.strptime(values[0],'%d.%m.%Y').date()
        if not day or len(values)!=4 or values[2]!='Women' or not re.fullmatch(r'\d\d:\d\d:\d\d',values[1]):
            continue
        source = next((urljoin(url,link(a)) for a in r.find('a') if link(a)),url)
        start = stamp(f'{day.isoformat()}T{values[1]}{offset}')
        title = event+' · '+values[3]
        if start>now:
            rows.append(card('ami','upcoming',start.date(),title,'Women’s singles · ISU entry list',source,
                             note='Session start (PHT)',start=start))
        elif now-start<timedelta(days=170):
            try:
                segment = html(source)
            except OSError:
                continue
            for result in segment.find('tr'):
                cells = [c.text() for c in result.cells()]
                if len(cells)>3 and any(link(a).endswith(AMI) for a in result.find('a')) and re.fullmatch(r'\d+\.\d+',cells[3]):
                    rows.append(card('ami','result',start.date(),title,'Women’s singles · ISU',source,'#'+cells[0],cells[3]+' points'))
    return rows

def ami_skating(now):
    season_start = now.year-(now.month<7)
    url = SKATE_SITE+'/en/figure-skating/events/?'+urlencode(
        {'eventLevel':'ISU','month':'All','season':f'{season_start}/{season_start+1}'})
    doc = html(url)
    links = list(dict.fromkeys(link(a) for a in doc.find('a') if link(a).startswith(SKATE_EVENT_PATH)
                              and not any(x in link(a) for x in ('junior','isu-jgp','european','team-trophy'))))
    if not links:
        raise ValueError('ISU competition calendar unavailable')
    def event(path):
        public_url = urljoin(SKATE_SITE,path)
        try:
            page = html(public_url)
            result = next((link(a) for a in page.find('a') if
                           urlsplit(link(a)).hostname=='results.isu.org' and '/results/season' in link(a)
                           and '/results/' in link(a)),None)
            if not result:
                return []
            detail = html(result)
            title = next((n.text() for n in detail.find('title')),path.split('/')[-2])
            return isu_score_rows(now,result,title,detail)
        except (OSError,ValueError):
            return []
    with ThreadPoolExecutor(max_workers=5) as pool:
        batches = list(pool.map(event,links[-10:]))
    rows = [r for batch in batches for r in batch]
    if not rows:
        raise ValueError('No Ami Nakai entries or segment results verified in available ISU pages')
    return grade(rows,now,upcoming_limit=8)
