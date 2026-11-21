"""Loopback terminal with manual paper/live controls and isolated PAPER automation."""
import asyncio
from contextlib import asynccontextmanager
import json
import secrets
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse
from fastapi import FastAPI,Request,WebSocket,WebSocketDisconnect,HTTPException,Query
from fastapi.responses import HTMLResponse,JSONResponse,Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel,Field,ConfigDict
from engine import ROOT,WORK,Feed,now_ms
from broker import Journal,Broker
from auto_trader import AutoTrader
from performance import report as performance_report,export_csv,DailyBackup

C=json.loads((ROOT/'config.json').read_text(encoding='utf-8'))
APP_TOKEN=secrets.token_urlsafe(32)
journal=Journal()
settings=journal.load('settings',{})
for key in ('z_threshold','rvol_threshold','order_usd','sound'):
    if key in settings:
        C[key]=settings[key]
feed=Feed(C,journal)
broker=Broker(feed,journal)
auto=AutoTrader(feed,broker,journal)
backup=DailyBackup(journal)
INSTANCE=secrets.token_hex(8)
feed.on_quote=lambda s,t:(broker.on_quote(s,t),auto.paper.on_quote(s,t))
feed.on_trade=lambda s,tr,t:(broker.on_trade(s,tr,t),auto.paper.on_trade(s,tr,t))


@asynccontextmanager
async def lifespan(app):
    journal.event('terminal_started',dict(instance=INSTANCE,mode='PAPER'))
    tasks=[asyncio.create_task(feed.run()),asyncio.create_task(broker.poll_live()),asyncio.create_task(auto.run()),asyncio.create_task(maintain_records())]
    try:
        yield
    finally:
        await auto.stop(immediate=True)
        feed.stop.set()
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)
        broker.persist()
        journal.event('terminal_stopped',dict(instance=INSTANCE))


async def maintain_records():
    while True:
        backup.ensure()
        journal.event('terminal_heartbeat',dict(instance=INSTANCE,automation_enabled=auto.enabled,
                      active_pair=auto.active['pair'] if auto.active else None,connections=feed.connections.copy()))
        await asyncio.sleep(60)


app=FastAPI(title='Relative Desk',lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost'])


def origin_ok(origin):
    if not origin:
        return False
    u=urlparse(origin)
    return u.scheme=='http' and u.hostname in ('127.0.0.1','localhost') and u.port==C['port']


@app.middleware('http')
async def security(request,call_next):
    if request.url.path.startswith('/api/'):
        if not secrets.compare_digest(request.cookies.get('rd_session',''),APP_TOKEN):
            return JSONResponse({'detail':'Terminal oturumu gerekli. Ana sayfayı aç.'},status_code=401)
        if request.method!='GET':
            if not origin_ok(request.headers.get('origin')) or not secrets.compare_digest(request.headers.get('x-terminal-token',''),APP_TOKEN):
                return JSONResponse({'detail':'Geçersiz terminal isteği.'},status_code=403)
    response=await call_next(request)
    response.headers['X-Content-Type-Options']='nosniff'
    response.headers['X-Frame-Options']='DENY'
    response.headers['Referrer-Policy']='no-referrer'
    response.headers['Cache-Control']='no-store'
    response.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self' ws://127.0.0.1:"+str(C['port'])+" ws://localhost:"+str(C['port'])+"; img-src 'self' data:; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
    return response


@app.get('/',response_class=HTMLResponse)
async def home():
    html=(ROOT/'static'/'index.html').read_text(encoding='utf-8').replace('__CSRF__',APP_TOKEN)
    response=HTMLResponse(html)
    response.set_cookie('rd_session',APP_TOKEN,httponly=True,samesite='strict')
    return response


@app.get('/health')
async def health():
    return dict(app='Relative Desk',running=True,port=C['port'],mode=broker.mode,symbols=len(feed.symbols),connections=feed.connections,
                automation_enabled=auto.enabled,automation_mode='PAPER')


@app.get('/performance',response_class=HTMLResponse)
async def performance_page():
    response=HTMLResponse((ROOT/'static'/'performance.html').read_text(encoding='utf-8'))
    response.set_cookie('rd_session',APP_TOKEN,httponly=True,samesite='strict')
    return response


@app.get('/api/performance')
async def get_performance(period:Literal['today','7d','30d','all','custom']='30d',from_date:str|None=None,
                          to_date:str|None=None,pair:str|None=None,version:str|None=None,
                          offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=200)):
    result=performance_report(auto.trades,auto.paper.orders,period=period,from_date=from_date,to_date=to_date,
                              pair=pair,version=version,offset=offset,limit=limit)
    result['runtime']=dict(automation_enabled=auto.enabled,active_pair=auto.active['pair'] if auto.active else None,
                           open_pnl_usd=auto.pnl(auto.active) if auto.active else None,connections=feed.connections.copy(),
                           backup=backup.status())
    return result


@app.get('/api/performance/export.csv')
async def get_performance_csv(period:Literal['today','7d','30d','all','custom']='30d',from_date:str|None=None,
                              to_date:str|None=None,pair:str|None=None,version:str|None=None):
    data=export_csv(auto.trades,auto.paper.orders,period=period,from_date=from_date,to_date=to_date,pair=pair,version=version)
    return Response(content=data,media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition':'attachment; filename="relative-desk-performance.csv"'})


def snapshot():
    return dict(**feed.snapshot(),broker=broker.snapshot(),automation=auto.snapshot())


@app.get('/api/state')
async def state():
    return snapshot()


@app.websocket('/ws')
async def websocket(ws:WebSocket):
    if not origin_ok(ws.headers.get('origin')) or not secrets.compare_digest(ws.cookies.get('rd_session',''),APP_TOKEN):
        await ws.close(code=1008)
        return
    await ws.accept()
    try:
        while True:
            await ws.send_json(snapshot())
            await asyncio.sleep(.25)
    except (WebSocketDisconnect,RuntimeError):
        pass


class Input(BaseModel):
    model_config=ConfigDict(extra='forbid')


class Order(Input):
    symbol:str=Field(min_length=5,max_length=25,pattern=r'^[A-Z0-9_]+$')
    side:Literal['BUY','SELL']
    usd:float=Field(gt=0,le=1000,allow_inf_nan=False)
    request_id:str=Field(min_length=8,max_length=80,pattern=r'^[a-zA-Z0-9_-]+$')


class Credentials(Input):
    key:str=Field(min_length=16,max_length=256)
    secret:str=Field(min_length=16,max_length=256)
    save:bool=True


class Mode(Input):
    mode:Literal['PAPER','LIVE']


class Settings(Input):
    z_threshold:float=Field(ge=.5,le=10,allow_inf_nan=False)
    rvol_threshold:float=Field(ge=1,le=100,allow_inf_nan=False)
    order_usd:float=Field(gt=0,le=1000,allow_inf_nan=False)
    sound:bool


class AutoRules(Input):
    entry_z:float=Field(ge=.5,le=5,allow_inf_nan=False)
    exit_z:float=Field(ge=.05,le=2,allow_inf_nan=False)
    stop_z:float=Field(ge=1,le=10,allow_inf_nan=False)
    gross_usd:float=Field(ge=20,le=1000,allow_inf_nan=False)
    max_trade_loss_usd:float=Field(ge=.1,le=100,allow_inf_nan=False)
    daily_loss_usd:float=Field(ge=.1,le=500,allow_inf_nan=False)
    max_holding_seconds:int=Field(ge=60,le=7200)


@app.exception_handler(ValueError)
async def value_error(request,exc):
    return JSONResponse({'detail':str(exc)},status_code=400)


@app.exception_handler(RuntimeError)
async def runtime_error(request,exc):
    return JSONResponse({'detail':str(exc)[:200]},status_code=400)


@app.exception_handler(__import__('fastapi').exceptions.RequestValidationError)
async def validation_error(request,exc):
    # Default validation errors can echo credential inputs. Never return request bodies.
    return JSONResponse({'detail':'Alanları kontrol et; değer biçimi veya aralığı geçersiz.'},status_code=422)


@app.post('/api/order')
async def order(data:Order):
    return await broker.place(data.symbol,data.side,data.usd,data.request_id)


@app.post('/api/cancel/{ident}')
async def cancel(ident:str):
    await broker.cancel(ident)
    return {'ok':True}


@app.post('/api/panic')
async def panic():
    automation=await auto.stop(immediate=True)
    result=await broker.panic()
    if automation['active'] or automation['broker']['positions']:
        result['errors'].append('Otomatik işlemde kalan risk var; güncel fiyatla kapanış izleniyor.')
        result['remaining_positions']+=len(automation['broker']['positions'])
    feed.message('PANİK: emirler iptal edildi; kapanış sonuçlarını kontrol et.','error' if result['errors'] else 'info')
    return result


@app.post('/api/resume')
async def resume():
    if auto.active or auto.paper.active() or any(abs(p['qty'])>1e-10 for p in auto.paper.positions.values()):
        raise ValueError('Otomatik çiftin kapanışı henüz tamamlanmadı; önce kalan riski kapat.')
    if any(o['status'] in broker.ACTIVE for o in broker.orders.values()) or any(abs(p['qty'])>1e-10 for p in broker.positions.values()):
        raise ValueError('Önce kalan emir/pozisyonları kapat; gerekirse Space ile yeniden dene.')
    broker.paused=False
    broker.persist()
    return {'ok':True}


@app.post('/api/credentials')
async def credentials(data:Credentials):
    async with broker.lock:
        if broker.active('LIVE') or any(p['mode']=='LIVE' and abs(p['qty'])>1e-10 for p in broker.positions.values()):
            raise ValueError('Açık canlı emir/pozisyon varken hesap değiştirilemez.')
        await broker.client.connect(data.key,data.secret,data.save)
        broker.sync_error=None
    return dict(connected=True,hedge=broker.client.hedge)


@app.post('/api/reconnect')
async def reconnect():
    async with broker.lock:
        await broker.client.connect()
        broker.sync_error=None
    return {'connected':True}


@app.post('/api/mode')
async def mode(data:Mode):
    async with auto.lock:
        if auto.enabled or auto.active:
            raise ValueError('Mod değiştirmeden önce otomasyonu durdur ve kapanışını bekle.')
        await broker.set_mode(data.mode)
    return {'mode':broker.mode}


@app.post('/api/settings')
async def update_settings(data:Settings):
    values=data.model_dump()
    feed.c.update(values)
    feed.sound=values['sound']
    journal.put('settings',values)
    return values


@app.post('/api/sound-test')
async def sound_test():
    await feed.beep('test')
    return {'ok':True}


@app.post('/api/auto/start')
async def auto_start():
    await auto.start()
    return auto.snapshot()


@app.post('/api/auto/stop')
async def auto_stop():
    return await auto.stop()


@app.post('/api/auto/settings')
async def auto_settings(data:AutoRules):
    return await auto.configure(data.model_dump())


app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')


if __name__=='__main__':
    import uvicorn
    uvicorn.run(app,host='127.0.0.1',port=C['port'],access_log=False,log_level='warning')
