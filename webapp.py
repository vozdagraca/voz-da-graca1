"""Adaptador WSGI para o PythonAnywhere. Reutiliza a API original."""
from email.message import Message
from http import HTTPStatus
from server import Handler
import json

class WSGIHandler(Handler):
    def __init__(self, environ):
        self.path = environ.get('PATH_INFO', '/')
        self.headers = Message()
        self.headers['Content-Type'] = environ.get('CONTENT_TYPE') or 'application/octet-stream'
        self.headers['Content-Length'] = environ.get('CONTENT_LENGTH') or '0'
        self.rfile = environ['wsgi.input']
        self.response = None

    def send(self, status, body, ctype='application/json; charset=utf-8'):
        if not isinstance(body, bytes):
            body = json.dumps(body, ensure_ascii=False).encode('utf-8')
        self.response = (f'{status} {HTTPStatus(status).phrase}', [
            ('Content-Type', ctype), ('Content-Length', str(len(body))),
            ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff'),
            ('Referrer-Policy', 'no-referrer')], body)

def application(environ, start_response):
    h = WSGIHandler(environ)
    method = environ.get('REQUEST_METHOD', 'GET')
    if method == 'GET':
        h.do_GET()
    elif method == 'POST':
        h.do_POST()
    elif method == 'HEAD':
        h.do_GET()
    else:
        h.send(405, {'error': 'Método não permitido.'})
    status, headers, body = h.response
    start_response(status, headers)
    return [b'' if method == 'HEAD' else body]
