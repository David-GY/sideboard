"""Philippine competition coverage and Alex Eala's match history."""
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import re
from urllib.parse import quote, urljoin
from xml.etree import ElementTree

from sideboard_sources import PHT, card, get, html, link

TENNIS = 'https://www.tennisexplorer.com/player/eala/'


def reports(now, topic):
    query = f'("Philippines" OR "Filipino" OR "Team Philippines") "{topic}"'
    url = 'https://news.google.com/rss/search?q='+quote(query)+'&hl=en-PH&gl=PH&ceid=PH:en'
    channel = ElementTree.fromstring(get(url)).find('channel')
    rows = {}
    for item in channel.findall('item'):
        source = item.findtext('source','')
        title = item.findtext('title','').removesuffix(' - '+source)
        if 'Interactive Philippines' in title or source in ('Facebook','Instagram','YouTube','TikTok') or topic.lower() not in title.lower():
            continue
        if not re.search(r'\b(?:philippin\w*|filipin\w*|pinoy\w*|pinay\w*|PHL?|Gilas)\b',title,re.I):
            continue
        published = parsedate_to_datetime(item.findtext('pubDate')).astimezone(PHT)
        if not timedelta()<=now-published<timedelta(days=365):
            continue
        href = item.findtext('link','')
        if href.startswith('https://news.google.com/'):
            rows[title.casefold()] = dict(title=title,source=source,url=href,published=published.isoformat())
    return sorted(rows.values(),key=lambda r:r['published'],reverse=True)[:6]


def eala(now):
    doc = html(TENNIS)
    schedule = next(doc.find('table','gamedetail'))
    offset = re.search(r'GMT([+-]\d+)',doc.text())
    zone = timezone(timedelta(hours=int(offset[1]))) if offset else None
    rows = []
    for tr in schedule.find('tr'):
        cells = [c.text() for c in tr.cells()]
        if len(cells)<4 or 'Eala' not in cells[3]:
            continue
        clock = re.search(r'(\d+)\.\s*(\d+)\.\s*(\d+):(\d+)',cells[2])
        if not clock or not zone:
            continue
        day,month,hour,minute = map(int,clock.groups())
        start = datetime(now.year,month,day,hour,minute,tzinfo=zone).astimezone(PHT)
        if now.month==12 and month==1:
            start = start.replace(year=now.year+1)
        if start>now:
            rows.append(card('eala','upcoming',start.date(),cells[3],' · '.join(cells[:2]),TENNIS,start=start))
    for table in doc.find('table','balance'):
        year = None
        for tr in table.find('tr'):
            cells = tr.cells()
            if not cells:
                continue
            if 'flags' in tr.attrs.get('class','').split():
                tournament = cells[0].text()
                year = re.search(r'/(20\d\d)/',link(next(cells[0].find('a'))))
                continue
            if not year or len(cells)<5 or 'Eala A.' not in cells[2].text():
                continue
            day = datetime.strptime(cells[0].text()+year[1],'%d.%m.%Y').date()
            score = next(cells[4].find('a'),None)
            if not score or day>now.date():
                continue
            for sup in score.find('sup'):
                sup.parts = ['('+sup.text()+')']
            won = cells[2].text().startswith('Eala')
            rows.append(card('eala','result',day,cells[2].text().replace(' - ',' vs '),
                             tournament+' · '+cells[3].text(),urljoin(TENNIS,link(score)),
                             ('W ' if won else 'L ')+score.text(),'Winner listed first'))
            if len(rows)>=16:
                return rows
    return rows
