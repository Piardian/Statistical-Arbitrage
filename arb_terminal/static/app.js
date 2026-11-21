'use strict';
const $=s=>document.querySelector(s);
const token=$('meta[name="terminal-token"]').content;
let state=null,pairName='ARBUSDT-OPUSDT',activeSymbol='ARBUSDT',tab='orders',keysOn=true,sorted=false,ws=null,retry=0,busy=false;
const seenAlerts=new Set();let initialState=true;
const activeStatuses=new Set(['PENDING','NEW','PARTIALLY_FILLED','UNKNOWN']);
const short=s=>(s||'').replace(/USDT(_\d+)?$/,(_,q)=>q||'');
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const num=(v,n=2)=>v===null||v===undefined||!Number.isFinite(Number(v))?'—':Number(v).toLocaleString('en-US',{minimumFractionDigits:n,maximumFractionDigits:n});
const price=v=>v==null||!v?'—':num(v,v>=10000?1:v>=100?2:v>=1?3:v>=.01?5:7);
const qty=v=>v==null?'—':num(v,Math.abs(v)>=1000?0:Math.abs(v)>=10?2:4);
const money=v=>v==null?'—':'$'+num(v,2);
const usdCompact=v=>v>=1e6?num(v/1e6,1)+'m':v>=1000?num(v/1000,1)+'k':num(v,0);
const timeText=t=>new Date(t).toLocaleTimeString('tr-TR',{hour12:false});
const selectedPair=()=>state?.pairs.find(p=>p.name===pairName)||state?.pairs[0];
const signClass=v=>v>=0?'positive':'negative';

function toast(text,kind='info'){
 const el=document.createElement('div');el.className='toast '+(kind==='error'?'error':kind==='alarm'?'alarm':'');el.textContent=text;
 $('#toast-stack').append(el);setTimeout(()=>el.remove(),kind==='error'?8500:5000);
}
async function api(path,data={}){
 let response;
 try{response=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-Terminal-Token':token},body:JSON.stringify(data)});}catch{throw Error('Terminal bağlantısı yok. İşlemin sonucunu kontrol et.');}
 let result;try{result=await response.json();}catch{throw Error('Terminal yanıtı okunamadı.');}
 if(!response.ok)throw Error(typeof result.detail==='string'?result.detail:'İstek tamamlanamadı.');return result;
}
function svg(values){
 if(!values?.length)return '';
 const lo=Math.min(...values,-2),hi=Math.max(...values,2),range=hi-lo||1;
 const points=values.map((v,i)=>`${i/(values.length-1)*68},${12-(v-lo)/range*11}`).join(' ');
 return `<svg viewBox="0 0 68 13" aria-hidden="true"><polyline points="${points}" fill="none" stroke="#74bdb4" stroke-width="1"/></svg>`;
}
function setHTML(el,html){if(el.innerHTML!==html)el.innerHTML=html;}
function renderPairs(){
 let pairs=[...state.pairs];if(sorted)pairs.sort((a,b)=>Math.abs(b.z??0)-Math.abs(a.z??0));
 setHTML($('#pairs'),pairs.map(p=>{
  const rv=Math.max(p.rvol_y??0,p.rvol_x??0),z=p.z;
  return `<button class="pair-row ${p.name===pairName?'selected':''} ${p.above?'alarm':''}" data-pair="${esc(p.name)}" title="${esc(p.direction)}"><div class="pair-name">${esc(short(p.y))} <span>/ ${esc(short(p.x))}</span>${svg(p.spark)}</div><span class="z-value ${z==null?'muted':''}">${z==null?'—':(z>0?'+':'')+num(z,2)}</span><span class="rvol-value ${rv>=state.thresholds.rvol_threshold?'alarm':''}">${p.rvol_y==null&&p.rvol_x==null?'—':num(rv,1)+'x'}</span></button>`;
 }).join(''));
 $('#models-ready').textContent=state.pairs.filter(p=>p.ready).length+' / '+state.pairs.length+' model hazır';
 $('#threshold-label').textContent=`Z ±${num(state.thresholds.z_threshold,1)} · RVOL ≥${num(state.thresholds.rvol_threshold,1)}x`;
 $('#alarm-count').textContent=state.alerts.length;
 setHTML($('#alerts'),state.alerts.length?state.alerts.slice(0,30).map(a=>`<div class="alert-item"><time>${timeText(a.t)}</time><b>${a.kind==='rvol'?'HACİM':'SAPMA'}</b><p>${esc(a.text)}</p></div>`).join(''):'<div class="empty-state small">Eşik geçişleri burada görünecek.</div>');
 for(const a of state.alerts){if(!seenAlerts.has(a.id)){if(!initialState)toast(a.text,'alarm');seenAlerts.add(a.id);}}
}
function renderDOM(target,s){
 const m=state.markets[s];if(!m)return;
 target.classList.toggle('active',s===activeSymbol);
 const count=innerHeight<900?6:8;
 const asks=m.asks.slice(0,count).reverse(),bids=m.bids.slice(0,count);
 const max=Math.max(...[...asks,...bids].map(r=>r[1]),1e-12);
 const owned=state.broker.orders.filter(o=>o.symbol===s&&o.mode===state.broker.mode&&activeStatuses.has(o.status));
 const row=(level,side,i)=>{let [p,q]=level,own=owned.filter(o=>o.price===p).reduce((a,o)=>a+o.qty-o.filled,0);
 return `<div class="level ${side} ${side==='bid'&&i===0||side==='ask'&&i===asks.length-1?'best':''}"><i class="bar" style="width:${Math.max(2,q/max*95)}%"></i><span>${side==='bid'?qty(q):own?'<b class="own-order">● '+qty(own)+'</b>':''}</span><span class="price">${price(p)}</span><span>${side==='ask'?qty(q):own?'<b class="own-order">● '+qty(own)+'</b>':''}</span></div>`;};
 const levels=asks.length?asks.map((r,i)=>row(r,'ask',i)).join('')+`<div class="dom-mid"><span>${price(m.mid)}</span><small>${num(m.spread_bps,2)} bp</small></div>`+bids.map((r,i)=>row(r,'bid',i)).join(''):'<div class="empty-state">Defter bağlanıyor…</div>';
 setHTML(target,`<button class="dom-title" data-leg="${esc(s)}"><strong>${esc(short(s))} <span class="muted">/ USDT</span></strong><small>${s===activeSymbol?'● AKTİF BACAK':'SEÇ'}</small></button><div class="dom-labels"><span>BID · ADET</span><span>FİYAT</span><span>ASK · ADET</span></div><div class="levels">${levels}</div><div class="dom-bottom"><span>${m.fresh?'● AKIŞ GÜNCEL':'○ AKIŞ BEKLENİYOR'}</span><span>LEVEL 2 / 20 KADEME</span></div>`);
}
function renderTape(p){
 const min=Number($('#tape-min').value)||0;
 const trades=[...(state.markets[p.y]?.tape||[]).map(t=>({...t,s:p.y})),...(state.markets[p.x]?.tape||[]).map(t=>({...t,s:p.x}))].sort((a,b)=>b.t-a.t);
 const visible=trades.filter(t=>t.usd>=min).slice(0,40);
 setHTML($('#tape'),visible.length?visible.map(t=>`<div class="tape-row ${t.side.toLowerCase()}"><span><span class="tr-time">${timeText(t.t)}</span>${esc(short(t.s))} <small>${t.side==='BUY'?'↗':'↘'}</small></span><span class="tr-price">${price(t.p)}</span><span class="tr-usd">${usdCompact(t.usd)}</span></div>`).join(''):'<div class="empty-state">Bu filtrede işlem bekleniyor…</div>');
 const total=trades.reduce((a,t)=>a+t.usd,0),buy=trades.filter(t=>t.side==='BUY').reduce((a,t)=>a+t.usd,0),ratio=total?buy/total*100:50;
 $('#buy-flow').textContent=total?num(ratio,1)+'%':'—';$('#flow-fill').style.width=ratio+'%';
}
function table(headers,rows,empty){return rows.length?`<table><thead><tr>${headers.map(h=>'<th>'+h+'</th>').join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`:`<div class="empty-state">${empty}</div>`;}
function renderBlotter(){
 const b=state.broker,mode=b.mode;
 const orders=b.orders.filter(o=>o.mode===mode),positions=b.positions.filter(p=>p.mode===mode),fills=b.fills.filter(f=>f.mode===mode);
 $('#open-count').textContent=orders.filter(o=>activeStatuses.has(o.status)).length;$('#position-count').textContent=positions.length;
 let html='';
 if(tab==='orders')html=table(['SAAT','KONTRAT','YÖN','TİP','FİYAT','MİKTAR / DOLAN','DURUM',''],orders.slice(0,30).map(o=>`<tr><td>${timeText(o.t)}</td><td>${esc(short(o.symbol))}</td><td class="${o.side==='BUY'?'positive':'negative'}">${o.side==='BUY'?'LONG / AL':'SHORT / SAT'}</td><td>${esc(o.type)}</td><td>${price(o.price)}</td><td>${qty(o.qty)} / ${qty(o.filled)}</td><td title="${esc(o.error||'')}"><span class="status-chip">${esc(o.status)}</span></td><td>${activeStatuses.has(o.status)?`<button data-cancel="${esc(o.id)}">İptal</button>`:''}</td></tr>`),'Henüz emir yok. Aktif DOM bacağını seç; W ile bid’e, S ile ask’e pasif emir koy.');
 if(tab==='positions')html=table(['KONTRAT','YÖN / MOD','MİKTAR','ORT. FİYAT','AÇIK PNL','GÜNCELLİK'],positions.map(p=>`<tr><td>${esc(short(p.symbol))}</td><td class="${p.qty>0?'positive':'negative'}">${p.qty>0?'LONG':'SHORT'} / ${esc(p.positionSide)}</td><td>${qty(Math.abs(p.qty))}</td><td>${price(p.avg)}</td><td class="${signClass(p.unrealized)}">${money(p.unrealized)}</td><td>${p.fresh?'Güncel':'Eski fiyat'}</td></tr>`),'Açık pozisyon yok. Space, bu terminalin tüm emir ve pozisyonları için panik düğmesidir.');
 if(tab==='fills')html=table(['SAAT','KONTRAT','YÖN','MİKTAR','FİYAT','UYGULAMA','KOMİSYON'],fills.slice(0,40).map(f=>`<tr><td>${timeText(f.t)}</td><td>${esc(short(f.symbol))}</td><td class="${f.side==='BUY'?'positive':'negative'}">${esc(f.side)}</td><td>${qty(f.qty)}</td><td>${price(f.price)}</td><td>${f.maker?'MAKER':'TAKER'}</td><td>${f.fee==null?'Uzlaştırılmadı':money(f.fee)}</td></tr>`),'Henüz dolum yok. Pasif emir, yalnız fiyat değdiği için dolmuş sayılmaz.');
 if(tab==='system')html=`<div class="system-grid"><div><b class="${state.connections.public?'positive':'negative'}">PUBLIC ${state.connections.public?'BAĞLI':'BEKLİYOR'}</b><span>Emir defteri ve bid/ask</span></div><div><b class="${state.connections.market?'positive':'negative'}">MARKET ${state.connections.market?'BAĞLI':'BEKLİYOR'}</b><span>Gerçekleşen işlemler ve hacim</span></div><div><b>${b.connected?'HESAP BAĞLI':'API BAĞLI DEĞİL'}</b><span>${b.connected?(b.hedge?'Hedge modu':'Tek yön modu'):'Paper emirler kullanılabilir'}</span></div><div><b>${(state.counts.public||0)+(state.counts.market||0)} MESAJ</b><span>${esc(state.messages[0]?.text||'Veri yükleniyor')}</span></div></div>`;
 if(tab==='auto'&&window.renderAutoBlotter)html=window.renderAutoBlotter(state.automation);
 setHTML($('#blotter-content'),html);
}
function render(){
 if(!state)return;
 const p=selectedPair();if(p&&!state.markets[activeSymbol])activeSymbol=p.y;
 const both=state.connections.public&&state.connections.market;
 $('#feed-dot').className=both?'good':'';$('#feed-label').textContent=both?'Piyasa akışı bağlı':'Akış bağlanıyor';
 $('#universe').textContent=Object.keys(state.markets).length+' VARLIK / '+state.pairs.length+' ÇİFT';
 const b=state.broker,live=b.mode==='LIVE';
 $('#paper-mode').className=live?'':'active';$('#live-mode').className=live?'live-active':'';
 $('#mode-description').textContent=live?'Gerçek piyasa verisi · GERÇEK EMİRLER':'Gerçek piyasa verisi · Simüle emirler';
 $('#connect-open').innerHTML=b.connected?'Hesap bağlı <span>●</span>':'Hesap bağla <span>↗</span>';
 $('#sound').textContent=state.sound?'♪ Ses açık':'♪ Ses kapalı';
 $('#sync-error').textContent=b.sync_error||'';$('#sync-error').title=b.sync_error||'';
 $('#order-mode-tag').textContent=live?'CANLI / TERMİNAL EMİRLERİ':'PAPER EMİRLER';
 const unreal=b.positions.filter(p=>p.mode===b.mode).reduce((a,p)=>a+(p.unrealized||0),0),pnl=(b.realized[b.mode]||0)+unreal;
 $('#pnl').textContent=money(pnl);$('#pnl').className=signClass(pnl);$('#fee-label').textContent=live?'KOMİSYON / FUNDING HARİÇ':'PAPER / ÜCRET TAHMİNİ DAHİL';
 $('#resume').hidden=!b.paused;
 $('#panic').classList.toggle('latched',b.paused);
  if(p){
  $('#selected-pair').innerHTML=esc(short(p.y))+' <span>/</span> '+esc(short(p.x));
  $('#pair-z').textContent=p.z==null?'—':(p.z>0?'+':'')+num(p.z,2);$('#pair-z').className=p.above?'amber':'';
  $('#pair-beta').textContent=num(p.beta,3);
  const stats=(p.ready&&p.half_life!=null)?` · HL ${num(p.half_life,1)}dk · ADF ${num(p.adf_stat,2)}${p.cointegrated===false?' (Durağan değil)':''}${p.flow_score!=null?' · OFI '+num(p.flow_score,2):''}`:'';
  $('#pair-comment').textContent=p.ready?p.direction+stats:'Model ve güncel kotasyon bekleniyor…';
  renderDOM($('#dom-y'),p.y);renderDOM($('#dom-x'),p.x);renderTape(p);
 }
 const amount=Number($('#order-usd').value)||100;
 $('#buy-symbol').textContent=short(activeSymbol)+' · $'+amount;$('#sell-symbol').textContent=short(activeSymbol)+' · $'+amount;
 $('#active-leg-label').textContent='Aktif bacak: '+short(activeSymbol);
 $('#buy').disabled=busy||b.paused;$('#sell').disabled=busy||b.paused;
 $('#hotkeys-toggle').textContent=keysOn?'⌨ Kısayollar açık':'⌨ Kısayollar kapalı';$('#hotkeys-toggle').classList.toggle('off',!keysOn);
 $('#event-count').textContent=num((state.counts.public||0)+(state.counts.market||0),0)+' mesaj';
 renderPairs();renderBlotter();initialState=false;
 if(window.renderAutomation)window.renderAutomation(state);
}
function connect(){
 ws=new WebSocket((location.protocol==='https:'?'wss:':'ws:')+'//'+location.host+'/ws');
 ws.onopen=()=>{retry=0;$('#ws-dot').className='good';$('#ws-label').textContent='Terminal bağlı';};
 ws.onmessage=e=>{try{state=JSON.parse(e.data);if(initialState&&state.thresholds)$('#order-usd').value=state.thresholds.order_usd;render();}catch(error){console.error('Arayüz güncellemesi başarısız',error.message);}};
 ws.onclose=async e=>{if(e.code===1008){location.reload();return;}$('#ws-dot').className='';$('#ws-label').textContent='Terminale yeniden bağlanılıyor';try{const session=await fetch('/api/state',{cache:'no-store'});if(session.status===401){location.reload();return;}}catch{}setTimeout(connect,Math.min(1000*2**retry++,10000));};
 ws.onerror=()=>{$('#ws-label').textContent='Terminal bağlantısı bekleniyor';};
}
async function place(side){
 if(busy||!state)return;busy=true;render();
 try{const o=await api('order',{symbol:activeSymbol,side,usd:Number($('#order-usd').value),request_id:crypto.randomUUID()});toast(`${short(o.symbol)} ${o.side} · ${qty(o.qty)} @ ${price(o.price)} · ${o.mode}`);tab='orders';setTab();}
 catch(error){toast(error.message,'error');}finally{busy=false;render();}
}
async function panic(){
 try{const result=await api('panic');keysOn=false;toast(result.errors.length?result.errors.join(' / '):'Emirler iptal edildi; terminal pozisyonları kapalı.',''+(result.errors.length?'error':'info'));render();}
 catch(error){toast(error.message,'error');}
}
function setTab(){document.querySelectorAll('.tab').forEach(t=>t.classList.toggle('active',t.dataset.tab===tab));if(state)renderBlotter();}
document.addEventListener('click',async e=>{
 const pair=e.target.closest('[data-pair]');if(pair){pairName=pair.dataset.pair;const p=selectedPair();if(p&&!([p.y,p.x].includes(activeSymbol)))activeSymbol=p.y;render();}
 const leg=e.target.closest('[data-leg]');if(leg){activeSymbol=leg.dataset.leg;render();}
 const tb=e.target.closest('[data-tab]');if(tb){tab=tb.dataset.tab;setTab();}
 const cancel=e.target.closest('[data-cancel]');if(cancel){try{await api('cancel/'+cancel.dataset.cancel);toast('İptal isteği işlendi.');}catch(err){toast(err.message,'error');}}
 if(e.target.closest('.close-dialog'))e.target.closest('dialog').close();
});
document.addEventListener('keydown',e=>{
 if(e.code==='Escape'){keysOn=false;render();return;}
 if(e.repeat||e.ctrlKey||e.altKey||e.metaKey||!keysOn||document.hidden||document.querySelector('dialog[open]'))return;
 if(e.target.closest('input,textarea,select,[contenteditable="true"]'))return;
 if(e.code==='KeyW'){e.preventDefault();place('BUY');}
 else if(e.code==='KeyS'){e.preventDefault();place('SELL');}
 else if(e.code==='Space'){e.preventDefault();panic();}
});
$('#buy').onclick=()=>place('BUY');$('#sell').onclick=()=>place('SELL');$('#panic').onclick=panic;
$('#resume').onclick=async()=>{try{await api('resume');keysOn=true;toast('Emir kontrolü yeniden açık.');}catch(e){toast(e.message,'error');}};
$('#hotkeys-toggle').onclick=()=>{keysOn=!keysOn;render();};
$('#sort-toggle').onclick=()=>{sorted=!sorted;$('#sort-toggle').textContent=sorted?'Sabit sıra ↕':'|Z| sırala ↓';renderPairs();};
$('#tape-min').oninput=()=>{const p=selectedPair();if(p)renderTape(p);};
$('#order-usd').oninput=()=>render();
$('#settings-open').onclick=()=>{if(!state)return;$('#setting-z').value=state.thresholds.z_threshold;$('#setting-rvol').value=state.thresholds.rvol_threshold;$('#setting-usd').value=$('#order-usd').value;$('#setting-sound').checked=state.sound;$('#settings-dialog').showModal();};
$('#settings-form').onsubmit=async e=>{e.preventDefault();try{await api('settings',{z_threshold:Number($('#setting-z').value),rvol_threshold:Number($('#setting-rvol').value),order_usd:Number($('#setting-usd').value),sound:$('#setting-sound').checked});$('#order-usd').value=$('#setting-usd').value;$('#settings-dialog').close();toast('Ayarlar kaydedildi.');}catch(err){toast(err.message,'error');}};
$('#sound').onclick=async()=>{if(!state)return;try{await api('settings',{...state.thresholds,model_minutes:undefined,sound:!state.sound});}catch(e){toast(e.message,'error');}};
$('#test-sound').onclick=async()=>{try{await api('sound-test');toast('Bilgisayarda test sesi çalındı.');}catch(e){toast(e.message,'error');}};
$('#connect-open').onclick=()=>{$('#connect-result').textContent=state?.broker.connected?'Bağlantı açık. Hesap değiştirmek için açık pozisyonları kapat.':'';$('#connect-dialog').showModal();};
$('#connect-form').onsubmit=async e=>{e.preventDefault();$('#connect-submit').disabled=true;$('#connect-result').textContent='Bağlantı doğrulanıyor…';const key=$('#api-key').value,secret=$('#api-secret').value;$('#api-key').value='';$('#api-secret').value='';try{await api('credentials',{key,secret,save:$('#save-key').checked});$('#connect-result').textContent='Hesap bağlı. Canlı modu üst çubuktan açabilirsin.';}catch(err){$('#connect-result').textContent=err.message;}finally{$('#connect-submit').disabled=false;}};
$('#reconnect').onclick=async()=>{try{await api('reconnect');$('#connect-result').textContent='Kayıtlı hesap bağlandı.';}catch(e){$('#connect-result').textContent=e.message;}};
$('#paper-mode').onclick=async()=>{try{await api('mode',{mode:'PAPER'});toast('Paper modu açık.');}catch(e){toast(e.message,'error');}};
$('#live-mode').onclick=()=>{if(state?.broker.mode==='LIVE')return;if(!state?.broker.connected){$('#connect-dialog').showModal();return;}$('#live-summary').textContent=`${short(activeSymbol)} / USDT · ${money(Number($('#order-usd').value))} · POST-ONLY` ;$('#live-dialog').showModal();};
$('#enable-live').onclick=async()=>{try{await api('mode',{mode:'LIVE'});keysOn=false;$('#live-dialog').close();toast('Canlı mod açık. Kısayolları kullanmadan önce aktif bacağı ve tutarı kontrol et.');}catch(e){toast(e.message,'error');}};
setInterval(()=>{$('#clock').textContent=new Date().toLocaleTimeString('tr-TR',{hour12:false});},1000);
connect();
