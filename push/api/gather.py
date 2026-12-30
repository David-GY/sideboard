"""Collect work for the authenticated Sideboard queue consumer."""
from datetime import datetime, timedelta
from hmac import compare_digest
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from jobs.refresh import candidates, PHT, refresh, timestamp
from sideboard_widget import live_leagues

class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        token = os.environ.get('SIDEBOARD_JOB_TOKEN')
        if not token or not compare_digest(self.headers.get('Authorization',''),'Bearer '+token):
            self.send_error(403)
            return
        size = int(self.headers.get('Content-Length','0'))
        if not 0<size<=1_500_000:
            self.send_error(413)
            return
        try:
            state = json.loads(self.rfile.read(size))
            now = datetime.now(PHT)
            sources = refresh(state.get('previous',{}),now)
            delivered = {key:value for key,value in state.get('delivered',{}).items()
                         if now-timestamp(value)<timedelta(days=30)}
            result = {
                'feeds':sources,
                'liveLeagues':live_leagues(sources.values(),now),
                'generatedAt':now.isoformat(),
                'upcoming':candidates(sources,now,delivered)[:50],
                'delivered':delivered,
            }
            body = json.dumps(result,ensure_ascii=False).encode()
        except (KeyError, ValueError, TypeError):
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header('Content-Type','application/json; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(body)
