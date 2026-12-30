"""Compact, read-only live league projection shared by the web and widget APIs."""
from datetime import datetime, timedelta

LABELS = {
    'nba':'NBA', 'climb':'Bouldering', 'skate':'Women’s figure skating',
    'chess':'Chess', 'lol':'League of Legends · LCK', 'geo':'GeoGuessr',
    'val':'Valorant', 'uaap':'UAAP', 'tft':'Teamfight Tactics',
    'vgc':'Pokémon VGC', 'apex':'Apex Legends',
}
LIVE_TTL = timedelta(minutes=12)


def live_leagues(feeds, now):
    """Never promote stale, failed, scheduled or inferred events to live."""
    groups = {}
    for feed in feeds:
        if not feed.get('key','').startswith('league:') or feed.get('error'):
            continue
        try:
            observed = datetime.fromisoformat(feed['updated'].replace('Z','+00:00'))
            if observed.tzinfo is None or not timedelta(minutes=-1)<=now-observed<=LIVE_TTL:
                continue
        except (KeyError, TypeError, ValueError):
            continue
        for ident in feed.get('ids', []):
            if ident not in LABELS:
                continue
            for row in feed.get('events', []):
                if row.get('status')!='live':
                    continue
                key = row.get('key') or row.get('url') or row.get('title')
                if not key:
                    continue
                group = groups.setdefault(ident, {})
                # Prefer the first source for duplicate event IDs.
                group.setdefault(key, {**row, 'observed':observed.isoformat()})
    return [{'id':ident,'label':label,'count':len(groups[ident]),
             'events':list(groups[ident].values())}
            for ident,label in LABELS.items() if ident in groups]
