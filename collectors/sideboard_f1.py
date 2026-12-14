"""Hamilton results dated by session, not by the Sunday GP date on result records."""

import json

from sideboard_sources import JOLPI, card, get, stamp


def f1_sessions(now):
    def fetch(year, path=''):
        url = f'{JOLPI}/{year}/{path}?limit=40'
        return json.loads(get(url))['MRData']['RaceTable']['Races']

    year = now.year
    calendar = fetch(year)
    if now.month<=4 and not any(r.get('Qualifying',{}).get('date','9999')<now.date().isoformat() for r in calendar):
        year -= 1
        calendar = fetch(year)
    rounds = {r['round']:r for r in calendar}
    if not rounds:
        raise ValueError('F1 calendar unavailable')
    rows = []
    for path, name in [('qualifying','Qualifying'),('sprint','Sprint')]:
        for race in fetch(year,'drivers/hamilton/'+path+'/'):
            session = rounds.get(race['round'],{}).get(name)
            if not session:
                continue
            start = stamp(session['date']+'T'+session['time'])
            result = race[name+'Results'][0]
            position = 'P'+result['position']
            if name=='Qualifying':
                fields = [(q,result[q]) for q in ('Q1','Q2','Q3') if result.get(q)]
                note = fields[-1][1] if fields else 'Qualifying classification'
            else:
                if not result['positionText'].isdigit():
                    position = result['status']
                fields = [('Grid','P'+result['grid'] if result['grid']!='0' else 'Pit lane'),
                          ('Laps',result['laps']),('Points',result['points']),('Status',result['status']),
                          ('Time or gap',(result.get('Time') or {}).get('time'))]
                note = result['points']+' pts'
            row = card('lewis','result',start.date(),race['raceName']+' · '+name,
                       result['Constructor']['name']+' · '+race['Circuit']['circuitName'],
                       f"{JOLPI}/{year}/{race['round']}/drivers/hamilton/{path}/",position,note,start=start)
            row['metrics'] = [['Position',position]]+[[k,v] for k,v in fields if v]
            rows.append(row)
    return rows


def sprint_qualifying(now):
    base = 'https://api.openf1.org/v1/'
    def sessions(year):
        return [s for s in json.loads(get(base+f'sessions?year={year}&session_name=Sprint%20Qualifying'))
                if not s.get('is_cancelled') and stamp(s['date_end'])<=now]
    stages = sessions(now.year)
    if not stages and now.month<=4:
        stages = sessions(now.year-1)
    if not stages:
        return []
    first = min(s['session_key'] for s in stages)
    data = json.loads(get(base+f'session_result?driver_number=44&session_key>={first}'))
    results = {r['session_key']:r for r in data if r['driver_number']==44}
    rows = []
    for s in stages:
        r = results.get(s['session_key'])
        if not r or not r.get('position'):
            continue
        start = stamp(s['date_start'])
        metrics = [['Position','P'+str(r['position'])]]
        for i,seconds in enumerate(r.get('duration') or [],1):
            if isinstance(seconds,(float,int)):
                minutes,ms = divmod(round(seconds*1000),60000)
                metrics.append([f'SQ{i}',f'{minutes}:{ms/1000:06.3f}'])
        row = card('lewis','result',start.date(),s['country_name']+' · Sprint Qualifying',
                   'Formula 1 · '+s['circuit_short_name'],base+'session_result?session_key='+str(s['session_key']),
                   metrics[0][1],metrics[-1][1] if len(metrics)>1 else 'Classification',start=start)
        row['metrics'] = metrics
        rows.append(row)
    return rows
