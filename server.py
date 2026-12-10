"""Voz da Graça — servidor Python 3, sem dependências externas."""
import json, os, sqlite3, uuid, unicodedata
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT=Path(__file__).resolve().parent
DB=Path(os.environ.get('DATA_DIR',str(ROOT/'data')))/'voz-da-graca.sqlite3'
TYPES={'Quarta','Domingo','Natal','Ano Novo','Páscoa','Pule Pra Jesus','Outro culto'}
DB.parent.mkdir(parents=True,exist_ok=True)
def connection():
    c=sqlite3.connect(DB,timeout=15)
    c.execute('PRAGMA journal_mode=DELETE')
    return c
with connection() as c:
    c.execute('CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, date TEXT NOT NULL, type TEXT NOT NULL, payload TEXT NOT NULL, UNIQUE(date,type))')
    c.execute('CREATE TABLE IF NOT EXISTS catalog (id TEXT PRIMARY KEY, key TEXT UNIQUE NOT NULL, payload TEXT NOT NULL)')
def state(c):
    return {t:[json.loads(row[0]) for row in c.execute('SELECT payload FROM '+t)] for t in ('events','catalog')}
def field(o,k,n,required=True):
    v=o.get(k,'')
    if not isinstance(v,str): raise ValueError('Campo inválido: '+k)
    v=v.strip()
    if len(v)>n or (required and not v): raise ValueError('Preencha corretamente os campos obrigatórios.')
    return v
def link(o,k,required=True):
    v=field(o,k,2000,required)
    if v:
        u=urlsplit(v)
        if u.scheme not in ('http','https') or not u.netloc: raise ValueError('Informe um link http ou https válido.')
    return v
def rows(o,k,limit,required=False):
    v=o.get(k,[])
    if not isinstance(v,list) or len(v)>limit or (required and not v) or any(not isinstance(x,dict) for x in v):raise ValueError('Lista de itens inválida.')
    return v
def songs(o,poster):
    result=[]
    for s in rows(o,'songs',100,True):
        mode=field(s,'keyMode',40,False)
        if mode not in ('','Tom original','Alteração de tom'):
            raise ValueError('Selecione uma tonalidade válida.')
        key=field(s,'keyValue',40,mode=='Alteração de tom') if mode=='Alteração de tom' else ''
        result.append({'name':field(s,'name',180),'singer':field(s,'singer',180),'link':link(s,'link'),'poster':poster,'keyMode':mode,'keyValue':key,'notes':field(s,'notes',1000,False)})
    return result
def instruments(o):
    values={i.get('instrument'):field(i,'person',180,False) for i in rows(o,'instruments',50)}
    return [{'instrument':name,'person':fixed if fixed else values.get(name,'')} for name,fixed in [('Violão',None),('Guitarra',None),('Teclado','Fábio'),('Bateria','Ryan')]]
def event_fields(o):
    d=field(o,'date',10);date.fromisoformat(d)
    t=field(o,'type',40)
    if t not in TYPES:raise ValueError('Selecione um tipo de culto válido.')
    return {'date':d,'type':t,'voices':field(o,'voices',1000,False),'instruments':instruments(o)}
def norm(v):return ''.join(x for x in unicodedata.normalize('NFD',v.casefold()) if unicodedata.category(x)!='Mn')
class Handler(BaseHTTPRequestHandler):
    def send(self,status,body,ctype='application/json; charset=utf-8'):
        if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type',ctype);self.send_header('Content-Length',str(len(body)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.end_headers();self.wfile.write(body)
    def do_GET(self):
        path=urlsplit(self.path).path
        if path in ('/','/index.html'):self.send(200,(ROOT/'index.html').read_bytes(),'text/html; charset=utf-8')
        elif path=='/api/data':
            with connection() as c:self.send(200,state(c))
        elif path=='/health':self.send(200,{'ok':True})
        else:self.send(404,{'error':'Página não encontrada.'})
    def do_POST(self):
        path=urlsplit(self.path).path
        if path not in ('/api/events','/api/songs','/api/catalog','/api/scale','/api/edit','/api/catalog-edit'):return self.send(404,{'error':'Página não encontrada.'})
        try:
            if self.headers.get_content_type()!='application/json':raise ValueError('Formato inválido.')
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<=256000:return self.send(413,{'error':'Publicação muito grande.'})
            o=json.loads(self.rfile.read(length))
            if not isinstance(o,dict):raise ValueError('Publicação inválida.')
            poster=field(o,'poster',100)
            with connection() as c:
                c.execute('BEGIN IMMEDIATE')
                if path=='/api/events':
                    item={'id':str(uuid.uuid4()),'poster':poster,**event_fields(o),'songs':songs(o,poster)}
                    d,t=item['date'],item['type']
                    if c.execute('SELECT 1 FROM events WHERE date=? AND type=?',(d,t)).fetchone():raise ValueError('Já existe um repertório para este culto. Use + Músicas no repertório existente.')
                    c.execute('INSERT INTO events VALUES (?,?,?,?)',(item['id'],d,t,json.dumps(item,ensure_ascii=False)))
                elif path in ('/api/songs','/api/scale','/api/edit'):
                    id=field(o,'id',100);r=c.execute('SELECT payload FROM events WHERE id=?',(id,)).fetchone()
                    if not r:raise ValueError('Repertório não encontrado.')
                    item=json.loads(r[0]);item['updatedBy']=poster
                    if path=='/api/songs':
                        item['songs'].extend(songs(o,poster))
                        if len(item['songs'])>200:raise ValueError('Limite de 200 músicas por culto.')
                    elif path=='/api/edit':
                        changes=event_fields(o)
                        d,t=changes['date'],changes['type']
                        if c.execute('SELECT 1 FROM events WHERE date=? AND type=? AND id<>?',(d,t,id)).fetchone():raise ValueError('Já existe um repertório para este culto.')
                        revised=songs(o,poster)
                        for song in revised:
                            old=next((x for x in item['songs'] if all(x.get(k)==song[k] for k in ('name','singer','link'))),None)
                            if old:song['poster']=old.get('poster') or poster
                        item.update(changes);item['songs']=revised
                    else:
                        item['voices']=field(o,'voices',1000,False);item['instruments']=instruments(o)
                    c.execute('UPDATE events SET date=?,type=?,payload=? WHERE id=?',(item['date'],item['type'],json.dumps(item,ensure_ascii=False),id))
                elif path=='/api/catalog-edit':
                    id=field(o,'id',100)
                    r=c.execute('SELECT payload FROM catalog WHERE id=?',(id,)).fetchone()
                    if not r:raise ValueError('Música não encontrada.')
                    item=json.loads(r[0])
                    item.update(name=field(o,'name',180),author=field(o,'author',180),theme=field(o,'theme',100),link=link(o,'link',False),updatedBy=poster)
                    key=norm(item['name'])+'\x1f'+norm(item['author'])
                    if c.execute('SELECT 1 FROM catalog WHERE key=? AND id<>?',(key,id)).fetchone():raise ValueError('Esta música já está no catálogo.')
                    c.execute('UPDATE catalog SET key=?,payload=? WHERE id=?',(key,json.dumps(item,ensure_ascii=False),id))
                else:
                    item={'id':str(uuid.uuid4()),'poster':poster,'name':field(o,'name',180),'author':field(o,'author',180),'theme':field(o,'theme',100),'link':link(o,'link',False)}
                    key=norm(item['name'])+'\x1f'+norm(item['author'])
                    if c.execute('SELECT 1 FROM catalog WHERE key=?',(key,)).fetchone():raise ValueError('Esta música já está no catálogo.')
                    c.execute('INSERT INTO catalog VALUES (?,?,?)',(item['id'],key,json.dumps(item,ensure_ascii=False)))
                result=state(c)
            self.send(201,{'data':result})
        except (ValueError,TypeError,KeyError) as e:self.send(400,{'error':str(e) or 'Publicação inválida.'})
        except sqlite3.Error:self.send(503,{'error':'Banco de dados indisponível. Tente novamente.'})
if __name__=='__main__':
    port=int(os.environ.get('PORT','8000'))
    print(f'Voz da Graça disponível em http://localhost:{port}',flush=True)
    ThreadingHTTPServer(('0.0.0.0',port),Handler).serve_forever()
