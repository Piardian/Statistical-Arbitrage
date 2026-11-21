'use strict';
const q=s=>document.querySelector(s);
const escapeText=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const number=(v,n=2)=>v==null||!Number.isFinite(v)?'—':v.toLocaleString('en-US',{minimumFractionDigits:n,maximumFractionDigits:n});
const dollars=v=>v==null?'—':'$'+number(v);
const color=v=>v==null?'':v<0?'negative':v>0?'positive':'';
const shortPair=s=>s.replaceAll('USDT','');
const outcome={win:'Kazanç',loss:'Zarar',flat:'Başa baş',pending:'Hesap bekliyor',no_fill:'Dolmadı'};
let offset=0,lastReport=null,generation=0;
const limit=50;

function params(paging=true){
 const p=new URLSearchParams({period:q('#period').value});
 if(q('#period').value==='custom'){p.set('from_date',q('#from-date').value);p.set('to_date',q('#to-date').value);}
 if(q('#pair').value)p.set('pair',q('#pair').value);
 if(q('#version').value)p.set('version',q('#version').value);
 if(paging){p.set('offset',offset);p.set('limit',limit);}
 return p;
}
function fillSelect(el,options,all,label){
 const selected=el.value;
 el.innerHTML=`<option value="">${all}</option>`+options.map(v=>`<option value="${escapeText(v)}" ${v===selected?'selected':''}>${escapeText(label(v))}</option>`).join('');
}
function table(head,rows,empty){return rows.length?`<table><thead><tr>${head.map(v=>'<th>'+v+'</th>').join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`:`<div class="empty">${empty}</div>`;}
function setValue(id,text,kind){const el=q('#'+id);el.textContent=text;if(kind!==undefined)el.className=kind;}
function chart(points){
 if(!points.length){q('#chart').innerHTML='<div class="empty">Bu dönemde hesabı tamamlanmış, dolumlu kapanış yok.<br>İşlem oluşmadıysa sonuç uydurulmaz.</div>';return;}
 const width=760,height=205,left=62,right=20,top=12,bottom=38,pw=width-left-right,ph=height-top-bottom;
 const values=[0,...points.map(p=>p.net_usd)],min=Math.min(...values),max=Math.max(...values),span=max-min||1;
 const low=min-span*.12,high=max+span*.12;
 const y=v=>top+(high-v)/(high-low)*ph;
 const x=i=>left+i/points.length*pw;
 const coords=values.map((v,i)=>x(i)+','+y(v)).join(' ');
 const ticks=Array.from({length:4},(_,i)=>low+(high-low)*i/3);
 const grids=ticks.map(v=>`<line x1="${left}" x2="${width-right}" y1="${y(v)}" y2="${y(v)}" stroke="#243442"/><text x="${left-8}" y="${y(v)+3}" text-anchor="end">${number(v)}</text>`).join('');
 const dots=points.length<350?points.map((p,i)=>`<circle cx="${x(i+1)}" cy="${y(p.net_usd)}" r="3" fill="${p.net_usd>=0?'#43d4af':'#ef8796'}"><title>${escapeText(new Date(p.t).toLocaleString('tr-TR',{timeZone:'Europe/Istanbul'}))} · Birikmiş ${dollars(p.net_usd)} · İşlem ${dollars(p.trade_net_usd)}</title></circle>`).join(''):'';
 q('#chart').innerHTML=`<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Kapanış sırasına göre birikmiş net sanal sonuç">${grids}<line x1="${left}" x2="${width-right}" y1="${y(0)}" y2="${y(0)}" stroke="#839aab" stroke-dasharray="3 5"/><polyline points="${coords}" fill="none" stroke="${points.at(-1).net_usd>=0?'#43d4af':'#ef8796'}" stroke-width="2"/>${dots}<text x="${left}" y="${height-10}">Başlangıç</text><text x="${width-right}" y="${height-10}" text-anchor="end">${points.length} hesaplanmış kapanış · kapanış sırası</text></svg>`;
}
function render(d){
 lastReport=d;const s=d.stats;
 fillSelect(q('#pair'),d.pair_options,'Tüm çiftler',shortPair);
 fillSelect(q('#version'),d.version_options,'Tüm sürümler',v=>v==='legacy'?'Önceki kayıtlar':v.slice(0,8));
 setValue('net',s.pending_count?'Hesap bekliyor':dollars(s.net_usd),color(s.net_usd));
 setValue('net-note',s.pending_count?`${s.pending_count} eksik hesap · bilinen ara toplam ${dollars(s.known_net_usd)}`:'Ücret ve gerçekleşmiş funding sonrası');
 setValue('profit',dollars(s.total_profit_usd),'positive');setValue('wins',`${s.wins} kazanan işlem`);
 setValue('loss',dollars(s.total_loss_usd),'negative');setValue('losses',`${s.losses} kaybeden işlem`);
 setValue('win-rate',s.win_rate_pct==null?'—':number(s.win_rate_pct,1)+'%');
 setValue('win-note',`${s.settled_count} hesabı tamam · ${s.flats} başa baş · ${s.pending_count} bekleyen`);
 setValue('closed',String(s.closed_with_fills));
 setValue('completion-note',`${s.full_pairs} tam çift · ${s.partial_entries} kısmi${s.unknown_entry_completion?' · '+s.unknown_entry_completion+' belirsiz':''}`);
 setValue('targets',String(s.target_closes));setValue('target-note',`${s.target_wins} kârlı · ${s.target_losses} zararlı hedef kapanışı`);
 setValue('stops',String(s.stop_closes));setValue('unfilled',String(s.unfilled_attempts));
 setValue('expectancy',dollars(s.mean_net_usd));setValue('pf',s.no_losses?'Zarar yok':number(s.profit_factor));setValue('dd',dollars(s.closed_drawdown_usd));
 setValue('fees',dollars(s.fees_usd));setValue('funding',dollars(s.funding_usd));
 const date=t=>new Date(t).toLocaleDateString('tr-TR',{timeZone:'Europe/Istanbul'});
 setValue('range-label',`${d.start_ms?date(d.start_ms):'İlk kayıttan'} → ${date(d.end_ms-1)}`);
 chart(d.equity_curve);
 const total=s.closed_with_fills;
 q('#reasons').innerHTML=d.by_reason.filter(r=>r.closed_with_fills).map(r=>`<div class="reason ${r.category}"><div class="reason-label">${escapeText(r.label)}<span>${r.closed_with_fills} / ${total} · ${number(r.closed_with_fills/total*100,0)}%</span></div><div class="reason-track"><i style="width:${r.closed_with_fills/total*100}%"></i></div></div>`).join('')||'<div class="empty">Henüz dolumlu kapanış yok.</div>';
 setValue('pair-count',d.by_pair.length+' çift');
 q('#pair-table').innerHTML=table(['ÇİFT','KAPANIŞ','KAZANAN / KAYBEDEN','NET','HEDEF / STOP','ÜCRET'],d.by_pair.map(r=>`<tr><td>${escapeText(shortPair(r.pair))}</td><td>${r.closed_with_fills}</td><td>${r.wins} / ${r.losses}</td><td class="${color(r.net_usd)}">${dollars(r.net_usd)}</td><td>${r.target_closes} / ${r.stop_closes}</td><td>${dollars(r.fees_usd)}</td></tr>`),'Bu filtrede işlem kaydı yok.');
 q('#day-table').innerHTML=table(['GÜN','KAPANIŞ','KAZANAN / KAYBEDEN','NET','ÜCRET'],[...d.by_day].reverse().map(r=>`<tr><td>${r.day}</td><td>${r.closed_with_fills}</td><td>${r.wins} / ${r.losses}</td><td class="${color(r.net_usd)}">${dollars(r.net_usd)}</td><td>${dollars(r.fees_usd)}</td></tr>`),'Günlük sonuç henüz oluşmadı.');
 const time=t=>new Date(t).toLocaleString('tr-TR',{timeZone:'Europe/Istanbul',day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});
 q('#history-table').innerHTML=table(['KAPANIŞ','ÇİFT','GİRİŞ','SONUÇ','NEDEN','NET','ÜCRET','SÜRE','SÜRÜM'],d.rows.map(r=>`<tr><td>${time(r.closed_ms)}</td><td>${escapeText(shortPair(r.pair))}</td><td>${!r.had_fill?'Dolmadı':r.entry_complete===true?'Tam çift':r.entry_complete===false?'Kısmi':'Bilinmiyor'}</td><td class="${color(r.had_fill?r.net_usd:null)}">${outcome[r.outcome]}</td><td class="text"><span class="chip ${r.category}">${escapeText(r.exit_reason)}</span></td><td class="${color(r.had_fill?r.net_usd:null)}">${dollars(r.net_usd)}</td><td>${dollars(r.fees_usd)}</td><td>${number(r.holding_seconds/60,1)} dk</td><td>${r.rule_version==='legacy'?'Önceki':escapeText(r.rule_version.slice(0,8))}</td></tr>`),'Seçili dönemde kaydedilmiş işlem yok.');
 setValue('row-count',d.total_rows+' kayıt');setValue('page-label',d.total_rows?`${offset+1}–${Math.min(offset+limit,d.total_rows)} / ${d.total_rows}`:'0 kayıt');
 q('#previous').disabled=offset===0;q('#next').disabled=offset+limit>=d.total_rows;
 q('#csv').href='/api/performance/export.csv?'+params(false);
 const rt=d.runtime,b=rt.backup,open=rt.active_pair?' · Açık çift: '+shortPair(rt.active_pair):'';
 setValue('runtime',`${rt.automation_enabled?'● Otomasyon açık':'○ Otomasyon kapalı'} · ${Object.values(rt.connections).every(Boolean)?'Piyasa bağlı':'Veri bağlantısı bekleniyor'}${open}`);
 setValue('backup',b.error||`Yerel yedek: ${b.last_backup_day||'henüz yok'} · ${b.backup_count} günlük dosya`);
 setValue('updated','Son güncelleme '+new Date(d.generated_ms).toLocaleTimeString('tr-TR',{timeZone:'Europe/Istanbul'}));
 const warnings=[];
 if(s.pending_count)warnings.push(`${s.pending_count} dolumlu kaydın hesabı tamamlanmadı. Net toplam ve düşüş kesinleştirilmedi; kazanan/kaybeden sayıları yalnız tamamlanan kayıtlardır.`);
 if(s.accounting_errors)warnings.push(`${s.accounting_errors} kayıtta muhasebe tutarsızlığı var; bunlar net sonuca sayılmadı.`);
 if(d.mixed_versions)warnings.push('Bu dönem birden fazla kural sürümü içeriyor. Karşılaştırmak için sürüm filtresini kullan.');
 if(b.error)warnings.push(b.error);
 q('#warning').hidden=!warnings.length;q('#warning').textContent=warnings.join(' ');
}
async function load(){
 const own=++generation;
 try{const response=await fetch('/api/performance?'+params(),{cache:'no-store'});if(response.status===401){location.reload();return;}const d=await response.json();if(!response.ok)throw Error(typeof d.detail==='string'?d.detail:'Rapor yüklenemedi.');if(own!==generation)return;render(d);}
 catch(error){if(own!==generation)return;q('#warning').hidden=false;q('#warning').textContent=error.message;}
}
q('#period').onchange=()=>{const custom=q('#period').value==='custom';q('#from-wrap').hidden=q('#to-wrap').hidden=!custom;offset=0;load();};
for(const id of ['pair','version','from-date','to-date'])q('#'+id).onchange=()=>{offset=0;load();};
q('#previous').onclick=()=>{offset=Math.max(0,offset-limit);load();};q('#next').onclick=()=>{offset+=limit;load();};q('#refresh').onclick=load;
const localDate=t=>new Intl.DateTimeFormat('en-CA',{timeZone:'Europe/Istanbul',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date(t));
q('#to-date').value=localDate(Date.now());q('#from-date').value=localDate(Date.now()-30*86400000);
load();setInterval(()=>{if(!document.hidden)load();},10000);
