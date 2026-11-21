'use strict';
(()=>{
 let autoBusy=false;
 $('#performance-open').onclick=()=>{location.href='/performance';};
 window.renderAutomation=s=>{
  const a=s.automation;if(!a)return;
  $('#auto-bar').classList.toggle('running',a.enabled);
  $('#auto-status').textContent=a.message;
  $('#auto-status').title=[a.last_error,...Object.entries(a.blocked).map(([k,v])=>short(k)+': '+v)].filter(Boolean).join('\n');
  $('#auto-pnl').textContent=a.funding_pending?'Hesap bekliyor':money(a.daily_net_usd);
  $('#auto-pnl').className=signClass(a.daily_net_usd);
  $('#auto-count').textContent=a.closed_pair_trades;
  $('#auto-open-count').textContent=a.active?'1':'0';
  const r=a.rules;
  $('#auto-rule-summary').textContent=`${num(r.entry_z,1)}σ giriş · ${num(r.exit_z,1)}σ çıkış · ${num(r.stop_z,1)}σ stop · toplam $${r.gross_usd}`;
  $('#auto-start').disabled=autoBusy||a.enabled||!!a.active||s.broker.mode!=='PAPER';
  $('#auto-stop').disabled=autoBusy||(!a.enabled&&!a.active&&!a.recovery);
  $('#auto-start').textContent=a.enabled?'● Otomasyon açık':'▶ Otomasyonu başlat';
  $('#auto-rules-open').disabled=autoBusy;
 };
 window.renderAutoBlotter=a=>{
  if(!a)return '<div class="empty-state">Otomasyon bilgisi bekleniyor.</div>';
  const rows=[];
  if(a.active){const t=a.active;rows.push(`<tr><td>${timeText(t.opened_ms)}</td><td>${esc(t.pair.replaceAll('USDT',''))}</td><td class="amber">${esc(t.state)}</td><td>${num(t.entry_z,2)} → ${num(t.current_z,2)}</td><td>${money(a.rules.gross_usd)}</td><td class="${signClass(t.pnl_usd)}">${money(t.pnl_usd)}</td><td>${esc(t.exit_reason||'İki bacak izleniyor')}</td></tr>`);}
  for(const t of a.trades){rows.push(`<tr><td>${timeText(t.closed_ms)}</td><td>${esc(t.pair.replaceAll('USDT',''))}</td><td>${t.had_fill?'KAPANDI':'DOLMADI'}</td><td>${num(t.entry_z,2)} → ${num(t.exit_z,2)}</td><td>${money(t.fees_usd)} ücret</td><td class="${signClass(t.net_usd)}">${t.funding_pending?'Funding bekleniyor':money(t.net_usd)}</td><td>${esc(t.exit_reason)}</td></tr>`);}
  return table(['SAAT','ÇİFT','DURUM','GİRİŞ → ŞİMDİ/ÇIKIŞ Z','TUTAR / ÜCRET','NET SANAL PNL','NEDEN'],rows,'Otomasyonu başlatınca çiftin iki bacağı burada izlenecek. Henüz otomatik işlem yok.');
 };
 $('#auto-start').onclick=async()=>{
  autoBusy=true;if(state)render();
  try{await api('auto/start');toast('PAPER otomasyonu açık. Sinyalde iki bacağı kendisi yönetecek.');tab='auto';setTab();}
  catch(e){toast(e.message,'error');}finally{autoBusy=false;if(state)render();}
 };
 $('#auto-stop').onclick=async()=>{
  autoBusy=true;if(state)render();
  try{await api('auto/stop');toast('Yeni girişler durdu; varsa açık çift kapatılıyor.');}
  catch(e){toast(e.message,'error');}finally{autoBusy=false;if(state)render();}
 };
 $('#auto-rules-open').onclick=()=>{
  const r=state?.automation?.rules;if(!r)return;
  for(const [id,key] of Object.entries({'auto-entry':'entry_z','auto-exit':'exit_z','auto-stop-z':'stop_z','auto-gross':'gross_usd','auto-trade-loss':'max_trade_loss_usd','auto-day-loss':'daily_loss_usd'}))$('#'+id).value=r[key];
  $('#auto-minutes').value=r.max_holding_seconds/60;
  $('#auto-rules-dialog').showModal();
 };
 $('#auto-rules-form').onsubmit=async e=>{
  e.preventDefault();const values={};
  for(const [id,key] of Object.entries({'auto-entry':'entry_z','auto-exit':'exit_z','auto-stop-z':'stop_z','auto-gross':'gross_usd','auto-trade-loss':'max_trade_loss_usd','auto-day-loss':'daily_loss_usd'}))values[key]=Number($('#'+id).value);
  values.max_holding_seconds=Math.round(Number($('#auto-minutes').value)*60);
  try{await api('auto/settings',values);$('#auto-rules-dialog').close();toast('Otomasyon kuralları kaydedildi.');}catch(err){toast(err.message,'error');}
 };
})();
