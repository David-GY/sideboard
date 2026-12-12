"""Teamfight Tactics, Pokémon VGC, and Apex Legends competition feeds."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
import re
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sideboard_leagues import event, official_youtube_live, visible
from sideboard_sources import MONTHS, PHT, card, grade, html, link, next_stream, records_with, stamp

ALGS = 'https://algs.ea.com/en'
TFT = 'https://competetft.com/en-PH'
TFT_OPEN = 'https://tft.ninja/esports'
VICTORY_ROAD = 'https://victoryroad.pro'
WOLFE = 'https://limitlessvgc.com/players/25/results'
AMERICAN_OFFSETS = {'PST':-8,'PDT':-7,'MST':-7,'MDT':-6,'CST':-6,'CDT':-5,'EST':-5,'EDT':-4,'AST':-4,'ADT':-3}


def apex_live(now):
    stream = next_stream(html(ALGS+'/season-overview'))
    stages = [stage for stage in records_with(stream,'series')
              if stage.get('eventName') and isinstance(stage['series'],list)]
    if not stages:
        raise ValueError('ALGS season schedule unavailable')
    rows = {}
    for stage in stages:
        for series in stage['series']:
            status = series['status']
            if status not in ('pending','live') or not series.get('startsAt'):
                continue
            start = stamp(series['startsAt'])
            if status=='pending' and start<=now:
                continue
            if status=='live' and not -timedelta(minutes=30)<=now-start<=timedelta(hours=12):
                continue
            slug = series['slug']
            ident = series['id']
            url = f"{ALGS}/{slug['yearSlug']}/{slug['eventSlug']}/match/{ident}"
            title = f"ALGS {stage['eventName']} · {series['name']}"
            detail = series['region']
            if status=='live' and series.get('gamesPlayed'):
                detail += f" · Game {series['gamesPlayed']}"
            row = event('live' if status=='live' else 'scheduled',title,detail,url,start=start)
            row['key'] = 'apex:'+ident
            if series.get('isMatchPointFormat'):
                row['metrics'] = [['Format','Match point']]
            elif series.get('maxGames'):
                row['metrics'] = [['Games',str(series['maxGames'])]]
            rows[ident] = row
    return visible(rows.values(),now)


def tft_calendar(now):
    stream = next_stream(html(TFT+'/schedule'))
    tournaments, stages = {}, {}
    for row in records_with(stream,'__typename'):
        kind = row.get('__typename')
        if kind=='Tournament':
            tournaments[row['id']] = row
        elif kind=='CompeteEventScheduleItem' and row.get('sport')=='tft':
            stages[row['id']] = row
    if not stages or not tournaments:
        raise ValueError('Compete TFT schedule unavailable')
    rows = []
    for listing in stages.values():
        tournament = tournaments.get(listing['esportsTournamentId'])
        if not tournament or not listing.get('date'):
            continue
        start = stamp(listing['date'])
        if start<now:
            continue
        stage = next((stage['name'] for stage in tournament.get('stages',[])
                      if stage['id']==listing.get('esportsStageId')), '')
        title = ' · '.join(filter(None,(tournament['name'],stage)))
        detail = listing.get('eventType','').replace('_',' ').title().replace('Tacticians','Tactician’s')
        row = event('scheduled',title,detail,TFT+'/tournament/'+tournament['id'],start=start)
        row['key'] = 'tft:'+listing['id']
        rows.append(row)
    return visible(rows,now,14)


def tft_open_calendar(now):
    page = html(TFT_OPEN)
    rows = []
    recognized = False
    for script in page.find('script'):
        if script.attrs.get('type')!='application/ld+json':
            continue
        items = json.loads(script.raw())
        for item in items if isinstance(items,list) else [items]:
            if item.get('@type')!='SportsEvent':
                continue
            recognized = True
            if not re.search(r'^TFT\b.*\bOpen\b',item.get('name',''),re.I):
                continue
            if not item.get('eventStatus','').endswith('/EventScheduled'):
                continue
            first = date.fromisoformat(item['startDate'][:10])
            last = date.fromisoformat(item.get('endDate',item['startDate'])[:10])
            if last<now.date():
                continue
            location = item.get('location') or {}
            detail = location.get('name','') if isinstance(location,dict) else str(location)
            rows.append(event('window' if first<=now.date() else 'scheduled',item['name'],detail,
                              urljoin(TFT_OPEN,item.get('url') or TFT_OPEN),day=first,last=last))
    if not recognized and not any(page.find('h1')):
        raise ValueError('TFT open calendar unavailable')
    return visible(rows,now,3)


def tft_broadcast(now):
    return official_youtube_live(now,'playtft',lambda title:bool(
        re.search(r'\b(?:TFT\b.*\bOpen|Tactician[’\x27]s|Pro Circuit|Regional Finals)\b',title,re.I))
        and not re.search(r'\b(?:vertical|rerun|rebroadcast|rebroadcasting)\b',title,re.I))


def pokemon_broadcast(now):
    rows = official_youtube_live(now,'playpokemon',lambda title:bool(
        re.search(r'\b(?:VGC|Pokémon Champions|Video Game Championships)\b',title,re.I))
        and bool(re.search(r'\b(?:regional|international|worlds?|championships?|special event)\b',title,re.I)))
    for row in rows:
        if re.search(r'\b(?:Wolfe Glick|WolfeyVGC)\b',row['title'],re.I):
            row['ids'] = ['wolfe']
            row['key'] = 'vgc-stream:'+row['url'].split('v=')[-1]
    return rows


def pokemon_dates(text):
    match = re.fullmatch(
        r'(\d{1,2})(?:\s+([A-Za-z.]+))?(?:\s+(20\d{2}))?'
        r'(?:\s*[-–—]\s*(\d{1,2})(?:\s+([A-Za-z.]+))?)?\s+(20\d{2})',text)
    if not match:
        return None
    first_day, first_month, first_year, last_day, last_month, year = match.groups()
    if not first_month and not last_month:
        return None
    try:
        left = MONTHS[(first_month or last_month)[:3].lower()]
        right = MONTHS[(last_month or first_month)[:3].lower()]
        start_year = int(first_year) if first_year else int(year)-(left>right)
        return date(start_year,left,int(first_day)),date(int(year),right,int(last_day or first_day))
    except (KeyError,ValueError):
        return None


def pokemon_events(now):
    season = now.year+(now.month>=9)
    url = f'{VICTORY_ROAD}/{season}-season-calendar/'
    tables = list(html(url).find('table','infobox2'))
    if not tables:
        raise ValueError('Victory Road VGC calendar unavailable')
    rows = {}
    for table in tables:
        for line in table.find('tr'):
            cells = line.cells()
            if len(cells)!=4:
                continue
            dates = pokemon_dates(cells[0].text())
            title = cells[1].text()
            if not dates or dates[1]<now.date() or not title or title.startswith('Season M-'):
                continue
            name_link = next((link(a) for a in cells[1].find('a') if link(a)),url)
            roster = ''
            for a in cells[2].find('a'):
                registration = urlsplit(link(a))
                if registration.hostname in ('www.rk9.gg','rk9.gg') and re.fullmatch(
                        r'/tournament/[A-Za-z0-9-]{7,50}/?',registration.path):
                    roster = 'https://www.rk9.gg/roster/'+registration.path.strip('/').split('/')[-1]
                    break
            format_ = re.search(r'M-[A-Z]',cells[3].text())
            detail = 'Regulation '+format_[0] if format_ else 'Pokémon video game competition'
            first,last = dates
            row = event('window' if first<=now.date() else 'scheduled',title,detail,
                        urljoin(url,name_link),day=first,last=last)
            row['key'] = 'vgc:'+first.isoformat()+':'+title
            rows[row['key']] = (row,roster)
    return sorted(rows.values(),key=lambda item:item[0]['day'])


def pokemon_calendar(now):
    return visible([row for row,_ in pokemon_events(now)],now,12)


def confirmed_wolfe_entry(fixture):
    """Read only Wolfe's entry from a public RK9 VGC roster."""
    row,url = fixture
    page = html(url)
    table = next((node for node in page.find('table') if node.attrs.get('id')=='dtLiveRoster'),None)
    if not table:
        return None
    roster_rows = iter(table.find('tr'))
    header = [cell.text().casefold() for cell in next(roster_rows).cells()]
    if 'first name' not in header or 'last name' not in header:
        return None
    first,last = header.index('first name'),header.index('last name')
    matching = any(len(cells)>max(first,last) and cells[first].text().casefold()=='wolfe'
                   and cells[last].text().casefold()=='glick'
                   for cells in (line.cells() for line in roster_rows))
    if not matching:
        return None
    start = None
    for heading in page.find('h5'):
        timing = re.fullmatch(r'([A-Za-z]+ \d{1,2}, 20\d{2}) at (\d{1,2}:\d{2} [AP]M) Time zone: ([A-Za-z0-9_+/.-]+)(?: ([A-Z]+))?',
                              heading.text())
        if timing:
            try:
                local = datetime.strptime(f'{timing[1]} {timing[2]}','%B %d, %Y %I:%M %p')
                start = local.replace(tzinfo=ZoneInfo(timing[3])).astimezone(PHT)
            except ZoneInfoNotFoundError:
                # Windows may lack an IANA zone database. RK9 gives the event's offset as an abbreviation too.
                if timing[3].startswith('America/') and timing[4] in AMERICAN_OFFSETS:
                    offset = timezone(timedelta(hours=AMERICAN_OFFSETS[timing[4]]))
                    start = local.replace(tzinfo=offset).astimezone(PHT)
            except ValueError:
                pass
            break
    when = start.date() if start else date.fromisoformat(row['day'])
    until = max(when,date.fromisoformat(row['last']))
    entry = card('wolfe','upcoming',when,row['title'],'Pokémon VGC · Public entrant roster',url,
                 'Time TBA' if not start else '',note='Entry confirmed by RK9',start=start,until=until)
    entry['key'] = row['key']
    return entry


def wolfe_schedule(now):
    nearby = [(row,url) for row,url in pokemon_events(now)
              if url and now.date()<=date.fromisoformat(row['day'])<=now.date()+timedelta(days=45)]
    def check(fixture):
        try:
            entry = confirmed_wolfe_entry(fixture)
        except (OSError,ValueError,StopIteration):
            return None
        if entry and (not entry.get('start') or stamp(entry['start'])>now):
            return entry
        return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        return grade([entry for entry in pool.map(check,nearby[:8]) if entry],now)


def wolfe_results(now):
    table = next(html(WOLFE).find('table','data-table'),None)
    if not table:
        raise ValueError('Wolfe Glick’s tournament history unavailable')
    rows = []
    for line in table.find('tr'):
        cells = line.cells()
        if len(cells)<7:
            continue
        try:
            day = datetime.strptime(cells[0].text(),'%d %b %y').date()
        except ValueError:
            continue
        title,place = cells[1].text(),cells[2].text()
        tournament = next((link(a) for a in cells[1].find('a') if link(a)),WOLFE)
        if not title or not place:
            continue
        row = card('wolfe','result',day,title,'Pokémon VGC · Wolfe Glick',urljoin(WOLFE,tournament),place,'Published placement')
        points = cells[6].text()
        team = [a.attrs['data-tooltip'] for a in cells[3].find('a') if a.attrs.get('data-tooltip')]
        row['metrics'] = [['Placement',place]]
        if points.isdigit():
            row['metrics'].append(['Limitless points',points])
        if team:
            row['metrics'].append(['Team',' · '.join(team)])
        rows.append(row)
    if not rows:
        raise ValueError('No published Wolfe Glick results found')
    return grade(rows,now)
