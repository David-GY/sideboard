"""On-demand event stats for the Sideboard Pages app."""
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from collectors.sideboard_stats import STATS


class handler(BaseHTTPRequestHandler):
    def reply(self, status, data, origin=None, ttl=0):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('X-Content-Type-Options', 'nosniff')
        if origin:
            self.send_header('Access-Control-Allow-Origin', origin)
        self.send_header('Vary', 'Origin')
        self.send_header('Cache-Control', f'public, max-age={min(ttl, 120)}, s-maxage={ttl}' if ttl else 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        origin = self.headers.get('Origin')
        if origin and origin != os.environ.get('SIDEBOARD_ORIGIN'):
            self.reply(403, {'message': 'Origin not permitted.'})
            return
        try:
            query = parse_qs(urlsplit(self.path).query, max_num_fields=2)
        except ValueError:
            query = {}
        provider = query.get('provider', [''])[0]
        event_id = query.get('id', [''])[0]
        rule = STATS.get(provider)
        if not rule or not re.fullmatch(rule[0], event_id):
            self.reply(400, {'message': 'Unsupported event.'}, origin)
            return
        try:
            data = rule[1](event_id)
        except (OSError, ValueError, KeyError, IndexError, StopIteration, TypeError) as error:
            print(f'{provider} event {event_id}: {type(error).__name__}: {error}')
            self.reply(502, {'message': 'Could not load player stats from the source.'}, origin)
            return
        self.reply(200, data, origin, data['ttl'])
