"""Read event-specific stats from Sideboard's public sports sources."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
import json
import re
from urllib.parse import parse_qs, urlsplit

from collectors.sideboard_sources import PHT, get, html, match_text, riot, ua_clock, vlr_match


def section(title, columns, rows):
    return dict(title=title, columns=columns, rows=rows)


def highlight(label, name, detail):
    return dict(label=label, name=name, detail=detail)


def result(source, sections, highlights=(), message='', ttl=60, **scoreboard):
    return dict(source=source, sections=sections, highlights=list(highlights),
                message=message, ttl=ttl, **scoreboard)


def team_score(pairs):
    if len(pairs)!=2 or any(value is None or not str(value).isdigit() for _,value in pairs):
        return ''
    return ' · '.join(f'{name} {value}' for name,value in pairs)


BASKETBALL_COLUMNS = ('MIN', 'PTS', 'REB', 'AST', 'FG', '3PT', 'FT', 'STL', 'BLK', 'TO', '+/-')


def basketball_score(stats):
    """John Hollinger's single-game box-score metric."""
    try:
        fgm, fga = map(int, stats['FG'].split('-'))
        ftm, fta = map(int, stats['FT'].split('-'))
        pts, orb, drb, stl, ast, blk, pf, to = (
            int(stats[key]) for key in ('PTS', 'OREB', 'DREB', 'STL', 'AST', 'BLK', 'PF', 'TO'))
    except (KeyError, ValueError):
        return None
    return round(pts+.4*fgm-.7*fga-.4*(fta-ftm)+.7*orb+.3*drb+stl+.7*ast+.7*blk-.4*pf-to, 1)


def basketball_result(source, teams, warriors=False, ttl=60, **scoreboard):
    sections, highlights, scored = [], [], []
    for team, players in teams:
        rows = []
        for name, stats, curry, dnp in players:
            score = basketball_score(stats) if not dnp else None
            line = ' · '.join(f'{stats[key]} {key}' for key in ('PTS', 'REB', 'AST', '3PT') if key in stats)
            if curry and warriors:
                highlights.append(highlight('Warriors spotlight', name, dnp or line or 'No stat line published.'))
            if score is not None:
                scored.append((score, name, team, line))
            if dnp or stats:
                values = [stats.get(key, '—') for key in BASKETBALL_COLUMNS]
                if dnp:
                    values[0] = 'DNP'
                rows.append([name, *values, score if score is not None else '—'])
        if rows:
            sections.append(section(team+' box score', ('Player', *BASKETBALL_COLUMNS, 'Game Score'), rows))
    if scored:
        score, name, team, line = max(scored, key=lambda player: player[0])
        highlights.insert(0, highlight('Top performer', name, f'{team} · {score:g} Game Score · {line}'))
    return result(source, sections, highlights, 'No player box score has been published.' if not sections else '', ttl, **scoreboard)


def nba(game_id):
    url = 'https://cdn.espn.com/core/nba/boxscore?xhr=1&gameId='+game_id
    game = json.loads(get(url))['gamepackageJSON']
    teams, warriors = [], False
    for side in game.get('boxscore', {}).get('players', []):
        team = side['team']
        is_warriors = str(team.get('id')) == '9' or team.get('abbreviation') in ('GS', 'GSW')
        warriors |= is_warriors
        players = []
        for group in side.get('statistics', []):
            for athlete in group.get('athletes', []):
                player = athlete['athlete']
                stats = dict(zip(group['labels'], athlete.get('stats') or []))
                dnp = 'Did not play' if athlete.get('didNotPlay') else ''
                if dnp and athlete.get('reason'):
                    dnp += ' · '+str(athlete['reason'])
                players.append((player['displayName'], stats, is_warriors and str(player.get('id')) == '3975', dnp))
        teams.append((team.get('shortDisplayName') or team['displayName'], players))
    competition = game['header']['competitions'][0]
    clock = competition['status']['type']
    status = {'pre':'scheduled','in':'live','post':'final'}.get(clock.get('state'),'')
    score = team_score([(side['team']['abbreviation'],side.get('score')) for side in competition['competitors']])
    return basketball_result('ESPN', teams, warriors, ttl=86400 if status == 'final' and teams else 15,
                             status=status, score=score if status in ('live','final') else '',
                             clock=clock.get('shortDetail','') if status=='live' else '')


def basketball_reference(game_id):
    fields = dict(MIN='mp', PTS='pts', REB='trb', AST='ast', STL='stl', BLK='blk',
                  TO='tov', OREB='orb', DREB='drb', PF='pf', **{'+/-':'plus_minus'})
    teams = []
    doc = html('https://www.basketball-reference.com/boxscores/'+game_id+'.html')
    for table in doc.find('table'):
        found = re.fullmatch(r'box-([A-Z]{3})-game-basic', table.attrs.get('id', ''))
        if not found:
            continue
        team = found[1]
        players = []
        for row in table.find('tr'):
            cells = {cell.attrs.get('data-stat'): cell.text() for cell in row.cells()}
            name = cells.get('player', '')
            if not name or not any(row.find('a')):
                continue
            stats = {key: cells[field] for key, field in fields.items() if field in cells}
            for key, made, attempted in [('FG','fg','fga'), ('3PT','fg3','fg3a'), ('FT','ft','fta')]:
                if made in cells and attempted in cells:
                    stats[key] = cells[made]+'-'+cells[attempted]
            players.append((name, stats, team == 'GSW' and name == 'Stephen Curry', cells.get('reason', '')))
        teams.append((team, players))
    return basketball_result('Basketball Reference', teams, any(team == 'GSW' for team, _ in teams), ttl=86400)


def uaap(event_id):
    tournament, game_id = event_id.split(':')
    doc = html(f'https://uaap.livestats.ph/tournaments/{tournament}?game_id={game_id}')
    score = next(doc.find('table'), None)
    names = [row.cells()[0].text() for row in score.find('tr') if row.cells()] if score else []
    tile = next((a for a in doc.find('a','schedule-box')
                 if parse_qs(urlsplit(a.attrs.get('href','')).query).get('game_id')==[game_id]), None)
    status = ''
    total = ''
    clock = ''
    if tile:
        status = {'live':'live','final':'final','upcoming':'scheduled','scheduled':'scheduled'}.get(
            match_text(tile,'schedule-details').lower(),'')
        participants = [(match_text(team,'team'),team.text().removeprefix(match_text(team,'team')).strip())
                        for team in tile.find(cls='scheduled-team')]
        total = team_score(participants)
        clock = match_text(tile,'live-details')
        if status=='live':
            labels = [name for name,_ in participants]
            detail = ua_clock(doc,labels)
            if detail:
                status,scores,clock = detail
                total = team_score(list(zip(labels,scores)))
    teams = []
    for index, table in enumerate(doc.find('table', 'box-score')):
        rows = iter(table.find('tr'))
        columns = [cell.text() for cell in next(rows).cells()]
        players = []
        for row in rows:
            values = dict(zip(columns, [cell.text() for cell in row.cells()]))
            if not values.get('NO.', '').isdigit() or not values.get('PTS', '').isdigit():
                continue
            values.update(MIN=values.get('MINS', ''), OREB=values.get('OFF', ''), DREB=values.get('DEF', ''),
                          **{'3PT': values.get('3P', '')})
            if values['MIN'] in ('', '00:00', '0:00', '0'):
                continue
            players.append((values['PLAYER'], values, False, ''))
        teams.append((names[index] if index < len(names) else f'Team {index+1}', players))
    return basketball_result('UAAP LiveStats', teams, ttl=300 if status=='final' and teams else 15,
                             status=status, score=total if status in ('live','final') else '', clock=clock)


def valorant(game_id):
    doc = html('https://www.vlr.gg/'+game_id)
    overall = next((node for node in doc.find(cls='vm-stats-game')
                    if node.attrs.get('data-game-id') == 'all'), None)
    sections, players = [], []
    columns = ('rating2', 'acs', 'kills', 'deaths', 'assists', 'kast', 'adr')
    if overall:
        for table in overall.find(cls='ovw-table'):
            rows = []
            for row in table.find(cls='ovw-row'):
                name, team = (match_text(row, cls) for cls in ('ovw-player-name', 'ovw-player-tag'))
                if not name:
                    continue
                stats = {node.attrs['data-col']: match_text(node, 'mod-both') for node in row.find()
                         if node.attrs.get('data-col') in columns}
                acs = stats.get('acs','')
                if not acs.isdigit():
                    continue
                rows.append([name, *(stats.get(col) or '—' for col in columns)])
                try:
                    rating = float(stats['rating2'])
                except (KeyError, ValueError):
                    rating = -1
                players.append((rating, int(acs), name, team))
            if rows:
                sections.append(section(f'{team} series stats' if team else 'Series stats',
                                        ('Player', 'Rating', 'ACS', 'K', 'D', 'A', 'KAST', 'ADR'), rows))
    highlights = []
    if players:
        rating, acs, name, team = max(players)
        metric = f'{rating:.2f} VLR rating · {acs} ACS' if rating >= 0 else f'{acs} ACS'
        highlights.append(highlight('Top performer', name, f'{team} · {metric}' if team else metric))
    status, start, score = vlr_match(doc,datetime.now(PHT))
    return result('VLR.gg', sections, highlights, 'No series player stats have been published.' if not sections else '',
                  ttl=86400 if status=='final' and sections else 15, status=status, score=score,
                  start=start.isoformat() if start else None)


def lol_frames(game_id, start):
    time = datetime.fromtimestamp(int(start)//10*10, timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.000Z')
    return json.loads(get(f'https://feed.lolesports.com/livestats/v1/window/{game_id}?startingTime={time}'))


def lol_game(game):
    game_id = str(game['id'])
    if not re.fullmatch(r'\d{10,24}', game_id):
        return None
    complete = game['state'] == 'completed'
    if complete:
        vods = [vod for vod in game.get('vods', []) if vod.get('firstFrameTime') and vod.get('endMillis')]
        vod = next((item for item in vods if item.get('locale') == 'en-US'), vods[0] if vods else None)
        if not vod:
            return None
        end = datetime.fromisoformat(vod['firstFrameTime'].replace('Z', '+00:00')).timestamp()+vod['endMillis']/1000
        starts = (end+30, end+10, end-10)
    else:
        now = datetime.now(timezone.utc).timestamp()
        starts = (now-20, now-50)
    for start in starts:
        try:
            data = lol_frames(game_id, start)
        except (OSError, ValueError):
            continue
        if str(data.get('esportsGameId')) != game_id:
            continue
        for frame in reversed(data.get('frames', [])):
            if frame['gameState'] == 'finished' or not complete and frame['gameState'] in ('in_game','paused'):
                return data['gameMetadata'], frame
    return None


def lol(match_id):
    match = riot('getEventDetails', '&id='+match_id)['event']['match']
    codes = {team['id']: team['code'] for team in match['teams']}
    games = [game for game in match['games'] if game['state'] in ('completed','inProgress','in_progress')][:5]
    wins = [(team['code'],(team.get('result') or {}).get('gameWins')) for team in match['teams']]
    score = team_score(wins)
    needed = (match.get('strategy',{}).get('count') or 5)//2+1
    if any(isinstance(value,int) and value>=needed for _,value in wins) or (
            games and all(game['state'] in ('completed','unneeded') for game in match['games'])):
        status = 'final'
    else:
        status = 'live' if games else 'scheduled'
    if not games:
        return result('LoL Esports', [], message='No player stats have been published.', ttl=15, status=status, score=score)
    players = {}
    game_sections = []
    current_score, current_leader = '', None
    with ThreadPoolExecutor(max_workers=min(5,len(games))) as pool:
        for game, data in zip(games, pool.map(lol_game, games)):
            if not data:
                continue
            meta, frame = data
            in_play = frame['gameState']!='finished'
            kills_by_team, leaders = [], []
            for side in ('blue', 'red'):
                rows = []
                team = side+'Team'
                team_meta = meta[team+'Metadata']
                code = codes.get(team_meta['esportsTeamId'], side.title())
                participants = {p['participantId']:p for p in frame[team]['participants']}
                kills_by_team.append((code,frame[team].get('totalKills')))
                for player in team_meta['participantMetadata']:
                    stats = participants[player['participantId']]
                    name = player['summonerName']
                    kills, deaths, assists = (stats[k] for k in ('kills','deaths','assists'))
                    leaders.append(((kills+assists)/max(1,deaths),stats['totalGold'],name,code,kills,deaths,assists))
                    rows.append([name, player['championId'], kills, deaths, assists, stats['creepScore'], stats['totalGold']])
                    ident = code, player.get('esportsPlayerId') or name
                    total = players.setdefault(ident, [name, code, 0, 0, 0, 0])
                    for index, value in enumerate((kills, deaths, assists, stats['totalGold']), 2):
                        total[index] += value
                game_sections.append(section(f"Game {game['number']} · {code}"+(' · live' if frame['gameState'] != 'finished' else ''),
                                             ('Player', 'Champion', 'K', 'D', 'A', 'CS', 'Gold'), rows))
            if in_play:
                current_score = f"Game {game['number']} kills · "+team_score(kills_by_team)
                current_leader = (game['number'],max(leaders)) if leaders else None
    if not players:
        return result('LoL Esports', [], message='No player stats have been published.', ttl=15, status=status, score=score)
    summaries = sorted(players.values(), key=lambda p: ((p[2]+p[4])/max(1,p[3]), p[5]), reverse=True)
    count = len(game_sections)//2
    name, code, k, d, a, _ = summaries[0]
    scope = f'{count} '+('game' if count == 1 else 'games')
    highlights = [highlight('Top performer', name, f'{code} · {k}/{d}/{a} K/D/A · {(k+a)/max(1,d):.2f} KDA over {scope}')] if k+a else []
    if current_leader:
        number,(kda,_,name,code,k,d,a) = current_leader
        if k+a:
            highlights = [highlight('Top performer',name,f'Game {number} · {code} · {k}/{d}/{a} K/D/A · {kda:.2f} KDA')]
    summary = section('Player totals · '+scope, ('Player', 'Team', 'K', 'D', 'A', 'Gold'), summaries)
    message = f'Stats available for {count} of {len(games)} games so far.' if count != len(games) else ''
    return result('LoL Esports', [summary, *game_sections], highlights, message,
                  ttl=86400 if status=='final' and not message else 15, status=status, score=score,
                  gameScore=current_score)


def skating(segment):
    doc = html('https://results.isu.org/results/'+segment)
    rows, highlights = [], []
    for item in doc.find('tr'):
        values = [cell.text() for cell in item.cells()]
        if len(values) < 12 or not values[0].isdigit() or not re.fullmatch(r'\d+\.\d+', values[3]):
            continue
        rank, name, country, total, technical, _, components, _, _, _, deduction, *_ = values
        rows.append([rank, name, country, total, technical, components, deduction])
        if name.casefold() == 'ami nakai':
            highlights.append(highlight('Athlete spotlight', 'Ami Nakai',
                                        f'#{rank} · {total} points · {technical} technical · {components} components'))
    sections = [section('Segment results', ('Place','Skater','Nation','Total','Technical','Components','Deductions'), rows)] if rows else []
    return result('ISU', sections, highlights, 'No segment scores have been published.' if not rows else '', ttl=300)


def chess(round_id):
    raw = get('https://lichess.org/api/broadcast/round/'+round_id+'.pgn')
    rows, tags = [], {}
    for line in raw.splitlines()+['']:
        found = re.fullmatch(r'\[(\w+) "(.*)"\]', line)
        if found:
            tags[found[1]] = found[2]
        elif tags:
            if 'White' in tags and 'Black' in tags:
                white = ' '.join(filter(None,(tags['White'],tags.get('WhiteElo'))))
                black = ' '.join(filter(None,(tags['Black'],tags.get('BlackElo'))))
                outcome = tags.get('Result')
                rows.append([white, black, outcome if outcome and outcome != '*' else 'Open'])
            tags = {}
    sections = [section('Published boards', ('White','Black','Result'), rows[:36])] if rows else []
    message = f'Showing 36 of {len(rows)} boards. Open the event source for the rest.' if len(rows) > 36 else ''
    return result('Lichess Broadcast', sections, message=message, ttl=45)


SCC_NAMES = {'magnuscarlsen': 'Carlsen', 'sina-movahed': 'Movahed', 'vincentkeymer': 'Keymer', 'chesswarrior7197': 'Abdusattorov', 'hikaru': 'Nakamura', 'nihalsarin': 'Sarin', 'denlaz': 'Lazavik', 'rpragchess': 'Praggnanandhaa', 'firouzja2003': 'Firouzja', 'javokhir_sindarov05': 'Sindarov', 'fabianocaruana': 'Caruana', 'hansontwitch': 'Niemann', 'gmwso': 'So', 'sibelephant': 'Artemiev', 'legendisback1': 'Erdogmus', 'fairchess_on_youtube': 'Andreikin'}


def scc(event_id):
    handles = event_id.split('.')
    if len(set(handles))!=2 or not all(h in SCC_NAMES for h in handles):
        raise ValueError('Unrecognized match')
    names = [SCC_NAMES[h] for h in handles]
    now = datetime.now(timezone.utc)
    since = now-timedelta(hours=5)
    games = {}
    for month in sorted({t.strftime('%Y/%m') for t in (since,now)}):
        for handle in handles:
            try:
                url = f'https://api.chess.com/pub/player/{handle}/games/{month}'
                archive = json.loads(get(url))['games']
                break
            except (OSError,KeyError,ValueError):
                if handle==handles[-1]:
                    raise
        for g in archive:
            if g['end_time']<since.timestamp() or g['end_time']>now.timestamp() or g.get('rules')!='chess':
                continue
            if sorted(g[side]['username'].lower() for side in ('white','black'))==handles:
                games[g['url']] = g
    blocks = {'300+1':['5+1',0,0],'180+1':['3+1',0,0],'60+1':['1+1',0,0]}
    total = [0,0]
    count = 0
    for g in games.values():
        block = blocks.get(g['time_control'])
        if not block:
            continue
        players = sorted([g['white'],g['black']],key=lambda p:p['username'].lower())
        points = [int(p['result']=='win') for p in players]
        if not any(points):
            if '[Result "1/2-1/2"]' not in g.get('pgn',''):
                continue
            points = [0.5,0.5]
        for i,point in enumerate(points):
            block[i+1] += point
            total[i] += point
        count += 1
    rows = [b if sum(b[1:]) else [b[0],'—','—'] for b in blocks.values()]
    rows.append(['Total',*total])
    return dict(score=f'{names[0]} {total[0]:g} – {total[1]:g} {names[1]}',count=count,
                clock=f'{count} completed game'+('s' if count!=1 else ''),ttl=15,
                sections=[section('Score by time control',['Clock',*names],rows)],
                message='Based on completed Chess.com games. Checks every 25 seconds while open.')


STATS = {
    'scc': (r'[a-z0-9_-]{2,30}\.[a-z0-9_-]{2,30}', scc),
    'nba': (r'\d{5,12}', nba),
    'bref': (r'\d{9}[A-Z]{3}', basketball_reference),
    'uaap': (r'uaap-season-\d{1,3}-[a-z0-9-]{3,90}:\d{1,10}', uaap),
    'val': (r'\d{4,10}', valorant),
    'lol': (r'\d{10,24}', lol),
    'skate': (r'season\d{4}/[a-z0-9-]{2,60}/SEG\d{3}\.htm', skating),
    'chess': (r'[A-Za-z0-9]{8}', chess),
}
