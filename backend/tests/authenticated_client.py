"""Legacy workflow test client that sends the token returned at session creation.

Security tests use the raw TestClient so missing and wrong credentials stay explicit.
"""
from fastapi.testclient import TestClient


class AuthenticatedClient(TestClient):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.tokens = {}

    def post(self, url, **kwargs):
        body = kwargs.get('json') or kwargs.get('data') or {}
        if url in ('/api/conversation/reflect', '/api/conversation/skip', '/api/session/end') and isinstance(body, dict):
            token = self.tokens.get(body.get('session_id'))
            if token:
                kwargs['headers'] = {'X-Voice-Session-Token': token, **kwargs.get('headers', {})}
        response = super().post(url, **kwargs)
        if url == '/api/session/start' and response.status_code == 200:
            self.tokens[response.json()['session_id']] = response.headers['x-voice-session-token']
        return response
