"""Domestic Japanese competition data from federation calendars and entries."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import re
from urllib.parse import urljoin

from sideboard_sources import PHT, WC_ATHLETES, card, grade, html, link

JST = timezone(timedelta(hours=9))
JSF = 'https://www.jsfresults.com/'
JMA = 'https://www.jma-climbing.org'
SKATING = {
    'nationals':'Japan Championships', 'nationalsenior':'Japan Championships',
    'block1':'Regional championships · Block 1', 'block2':'Kanto Championships',
    'block3':'Tokyo Championships', 'block4':'Regional championships · Block 4',
    'block5':'Regional championships · Block 5', 'block6':'Regional championships · Block 6',
    'east':'Eastern Japan Championships', 'west':'Western Japan Championships',
    'intercollegiate':'Japan Intercollegiate Championships',
    'intercollegiate-e':'Eastern Japan Intercollegiate Championships',
    'intercollegiate-w':'Western Japan Intercollegiate Championships',
    'nationalfestival':'Japan National Sports Festival',
    'nationalsportsheat':'National Sports Festival Qualifier',
}


def nakai_row(doc):
    for tr in doc.find('tr'):
        cells = tr.cells()
        if len(cells)>=2 and any(link(a).endswith('/bios/isufs20150625.htm') or ''.join(a.text().split())=='中井亜美'
                                 for c in cells for a in c.find('a') if len(c.text())<45):
            return [c.text() for c in cells]
    return []


def nakai_event(now, url, title):
    doc = html(url)
    category = next((tr for tr in doc.find('tr') if tr.cells() and tr.cells()[0].text()=='女子'),None)
    if not category:
        return []
    links = [link(a) for a in category.find('a')]
    entries = next((href for href in links if href.endswith('EN.htm')),None)
    if not entries or not nakai_row(html(urljoin(url,entries))):
        return []
    rows = []
    day = None
    for tr in doc.find('tr'):
        cells = [c.text() for c in tr.cells()]
        if len(cells)!=4:
            continue
        if re.fullmatch(r'\d{1,2}\.\d{1,2}\.\d{4}',cells[0]):
            day = datetime.strptime(cells[0],'%d.%m.%Y').date()
        if not day or cells[2]!='女子' or cells[3] not in ('Short Program','Free Skating'):
            continue
        if not re.fullmatch(r'\d{1,2}:\d{2}:\d{2}',cells[1]):
            continue
        clock = datetime.strptime(cells[1],'%H:%M:%S').time()
        start = datetime.combine(day,clock,JST).astimezone(PHT)
        href = next((link(a) for a in tr.find('a') if re.search(r'SEG\d+\.htm$',link(a))),None)
        src = urljoin(url,href) if href else url
        name = title+' · '+cells[3]
        if start>now:
            # Free skating requires qualification and its own starting order.
            if cells[3]=='Free Skating' and (not href or not nakai_row(html(src))):
                continue
            rows.append(card('ami','upcoming',start.date(),name,'Women’s singles · Japan Skating Federation',
                             src,note='Session start (PHT)',start=start))
        elif href:
            score = nakai_row(html(src))
            if not score or not score[0].isdigit():
                continue
            points = next((i for i,v in enumerate(score) if re.fullmatch(r'\d+\.\d+',v)),None)
            if points is None or len(score)<points+4:
                continue
            row = card('ami','result',start.date(),name,'Women’s singles · JSF',src,
                       '#'+score[0],score[points]+' points',start=start)
            row['metrics'] = [['Segment',score[points]],['Technical',score[points+1]],['Components',score[points+3]]]
            rows.append(row)
    final = next((href for href in links if href.endswith('RS.htm')),None)
    if final and rows and rows[-1]['view']=='result':
        result = nakai_row(html(urljoin(url,final)))
        if len(result)>=6 and result[0].isdigit() and result[5].isdigit():
            rows[-1]['metrics'].extend([['Overall rank','#'+result[0]],['Total points',result[3]]])
    return rows


def japan_skating(now, previous=False):
    year = now.year-(now.month<7)-previous
    root = f'National/{year}-{year+1}/fs_j/'
    calendar = html(JSF+root)
    events = {}
    for node in calendar.find():
        path = node.attrs.get('value') or ''
        if not path.startswith(root) or not path.endswith('/index.htm'):
            continue
        slug = path.split('/')[-2]
        if slug in SKATING and (not previous or slug in ('nationals','nationalsenior')):
            events[JSF+path] = SKATING[slug]
    if not events:
        raise ValueError('JSF national calendar unavailable')
    def check(item):
        try:
            return nakai_event(now,*item)
        except OSError:
            if item[1]=='Japan Championships':
                raise
            return []
    with ThreadPoolExecutor(max_workers=3) as pool:
        return grade([row for group in pool.map(check,events.items()) for row in group],now)


PROFILES = {'/athlete/profile/'+name.lower().replace(' ','-')+'/':name for name in WC_ATHLETES}


def climber(tr):
    return next((PROFILES[link(a)] for a in tr.find('a') if link(a) in PROFILES),None)


def boulder_cup(now, year):
    archive = f'{JMA}/competition/archive/detail/Boulder-Japan-Cup-{year}/'
    page = html(archive)
    dates = next((n.text() for n in page.find('dd','cd-schedule')),None)
    if not dates:
        return []
    # The 2026 archive writes the month in the ending date as "2日1日".
    match = re.search(r'(\d+)年(\d+)月(\d+)日\s*[〜～]\s*(?:(\d+)[月日])?(\d+)日',dates)
    if not match:
        raise ValueError('Unrecognized Japan Cup dates')
    first = date(year,int(match[2]),int(match[3]))
    last = date(year,int(match[4] or match[2]),int(match[5]))
    title = f'Boulder Japan Cup {year}'
    base = f'{JMA}/competition/{year}/bjc/'
    rows = []
    if now.date()>=first:
        for tr in html(base+'results').find('tr'):
            cells = [c.text() for c in tr.cells()]
            name = climber(tr)
            if not name or len(cells)<7 or not cells[0].isdigit():
                continue
            ids = ['tomoa','japan'] if name=='Tomoa Narasaki' else ['japan']
            rounds = []
            for stage,value in zip(('Qualification','Semifinal','Final'),cells[4:7]):
                score = re.match(r'(\d+)位([\d.]+)pt',value)
                if score:
                    rounds.append([stage,'#'+score[1]+' · '+score[2]+' pts'])
            if not rounds:
                continue
            row = card(ids,'result',min(now.date(),last),title,name+' · '+('Men' if cells[1].startswith('M') else 'Women'),
                       base+'results','#'+cells[0],'Published standings')
            row['metrics'] = [['Climber',name],*rounds]
            rows.append(row)
    if first>=now.date() and not rows:
        entries = {climber(tr) for tr in html(base+'climbers').find('tr')}-{None}
        ids = ['japan']
        if 'Tomoa Narasaki' in entries:
            ids.insert(0,'tomoa')
        if entries:
            qualifying = False
            for tr in html(base+'schedule').find('tr'):
                if any(tr.find('th')):
                    qualifying = next(tr.find('th')).text()=='予選'
                cells = [c.text() for c in tr.cells()]
                if qualifying and len(cells)==2 and cells[1]=='男女競技' and re.match(r'\d+:\d+',cells[0]):
                    clock = datetime.strptime(cells[0].split()[0],'%H:%M').time()
                    start = datetime.combine(first,clock,JST).astimezone(PHT)
                    if start>now:
                        rows.append(card(ids,'upcoming',start.date(),title+' · Qualification',', '.join(sorted(entries)),
                                         base+'schedule',note='Session start (PHT)',start=start))
                    break
        if not rows:
            rows.append(card(ids if entries else ['japan','tomoa'],'upcoming',first,title,
                             ', '.join(sorted(entries)) or 'Japan domestic calendar',archive,
                             first.strftime('%b %d')+' – '+last.strftime('%b %d'),
                             'Published entries' if entries else 'Entries unconfirmed',until=last))
    return rows


def japan_bouldering(now):
    rows = []
    for year in (now.year-1,now.year,now.year+1):
        if year==now.year-1 and now.month>3:
            continue
        try:
            rows.extend(boulder_cup(now,year))
        except OSError:
            if year==now.year:
                raise
    if not rows:
        raise ValueError('Japan Cup unavailable')
    return rows
