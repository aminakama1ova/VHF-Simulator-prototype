/* MB-VHF-DSC, версия 14: вкладки по ролям, кабинет инструктора, проверка записей, отчёты, администрирование,
   «Обучение», «Справка», «Результаты», связь с инструктором во время упражнения.
   Подключается после app.js и пользуется его функциями ($, A, S, api, log, rx, draw, ...).
   Права проверяет сервер (ТЗ 4.2.1): здесь вкладки только показываются или прячутся. */

/* ---------- помощники ---------- */
function el(tag,attrs,...kids){const e=document.createElement(tag);
 if(attrs)for(const k in attrs){const v=attrs[k];if(v==null||v===false)continue;
  if(k==='class')e.className=v;else if(k==='text')e.textContent=v;else if(k.startsWith('on'))e[k]=v;else if(k==='style')e.style.cssText=v;else e.setAttribute(k,v===true?'':v)}
 kids.flat().forEach(c=>{if(c==null||c===false)return;e.appendChild(typeof c==='object'?c:document.createTextNode(String(c)))});return e}
const ROLE_RU={listener:'слушатель',instructor:'инструктор',examiner:'экзаменатор',admin:'администратор'};
const VERD={pass:'зачтено',fail:'не зачтено (критическая)',low:'не зачтено (<80)',review:'требует проверки',missing:'не выполнено'};
const DEC={pass:'ЗАЧТЕНО',fail:'НЕ ЗАЧТЕНО',retake:'НОВАЯ ПОПЫТКА',resume:'ВОЗОБНОВЛЕНА'};
const STAT={in_progress:'идёт',finished:'завершена',abandoned:'прервана',tech:'техническое прерывание'};
const fmtT=iso=>{if(!iso)return'—';const d=new Date(iso);return isNaN(d)?iso:d.toLocaleString('ru-RU',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'})};
const mmss=s=>String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0');
const roles=()=>(A.user&&A.user.roles)||[];const has=r=>roles().includes(r);
function msg(box,t,bad){box.textContent=t||'';box.className='vmsg'+(bad?' bad':'')}
async function act(box,fn,okText){try{const r=await fn();if(box)msg(box,okText||'Готово');return r}catch(e){if(box)msg(box,e.message,1);else alert(e.message);return null}}
async function dl(path,box){ /* скачивание с токеном: протокол PDF, CSV, архив доказательств */
 try{const r=await fetch(path,{headers:{Authorization:'Bearer '+A.token}});
  if(!r.ok){const d=await r.json().catch(()=>({}));throw new Error(typeof d.detail==='string'?d.detail:'Ошибка '+r.status)}
  const b=await r.blob();const cd=r.headers.get('Content-Disposition')||'';const m=/filename="([^"]+)"/.exec(cd);
  const a=el('a',{href:URL.createObjectURL(b),download:m?m[1]:'file'});document.body.appendChild(a);a.click();setTimeout(()=>{URL.revokeObjectURL(a.href);a.remove()},2000);
  if(box)msg(box,r.headers.get('X-Protocol-Format')==='html'?'Скачан протокол HTML (на сервере не установлен reportlab): откройте его и «Печать → Сохранить как PDF».':'Файл скачан: '+(m?m[1]:''))}
 catch(e){if(box)msg(box,e.message,1)}}
function scenOptions(sel,withEmpty){sel.innerHTML='';if(withEmpty)sel.appendChild(el('option',{value:''},'—'));(A.scList||[]).forEach(s=>sel.appendChild(el('option',{value:s.id},s.title)))}
function varOptions(sel,sid,random){sel.innerHTML='';if(random)sel.appendChild(el('option',{value:'random'},'случайный'));const s=(A.scList||[]).find(x=>x.id===sid);
 (s&&s.variants||[]).forEach(v=>sel.appendChild(el('option',{value:v.id},v.label)));if(!sel.options.length)sel.appendChild(el('option',{value:''},'без вариантов'))}

/* ---------- вкладки ---------- */
const V={tab:'trainer',timer:null,detail:null};let restored=0;
function tabList(){const t=[['trainer','Тренажёр'],['learn','Обучение'],['results','Результаты'],['help','Справка']];
 if(has('instructor'))t.push(['groups','Группы']);if(has('examiner'))t.push(['review','Проверка записей']);
 if(has('instructor')||has('examiner'))t.push(['reports','Отчёты']);if(has('admin'))t.push(['admin','Настройки']);return t}
function renderTabs(){const nav=$('tabs');if(!nav)return;nav.innerHTML='';nav.hidden=!A.user;if(!A.user){showTab('trainer');return}
 tabList().forEach(([k,n])=>nav.appendChild(el('button',{'aria-pressed':String(V.tab===k),onclick:()=>showTab(k)},n)))}
function showTab(k){V.tab=k;clearInterval(V.timer);V.timer=null;V.detail=null;stopReplay();
 document.querySelectorAll('#tabs button').forEach(b=>b.setAttribute('aria-pressed',String(b.textContent===(tabList().find(x=>x[0]===k)||[])[1])));
 const tr=k==='trainer';document.querySelector('main').hidden=!tr;$('view').hidden=tr;document.querySelector('.modes').hidden=!tr;
 if(tr){draw();return}
 const v=$('view');v.innerHTML='';({learn:viewLearn,results:viewResults,help:viewHelp,groups:viewGroups,review:viewReview,reports:viewReports,admin:viewAdmin}[k]||(()=>{}))(v)}

/* ---------- вход: роли, назначения, смена пароля, выход ---------- */
/* /api/me уже отдаёт роли (staff.me_extra); запоминаем назначения и настройки из того же ответа */
const _api14=api;
api=async function(path,opts){const d=await _api14(path,opts);if(path==='/api/me'&&d&&d.user){A.assign=d.assignments||[];A.cfg=d.settings||{};A.appVer=d.app_version}return d};
function renderMine(){const box=$('auth-in');if(!box||!A.user)return;
 const g=A.user.group?(' · '+A.user.group):'';const r=roles().filter(x=>x!=='listener').map(x=>ROLE_RU[x]).join(', ');
 $('who').textContent=(A.user.full_name||A.user.username)+g+(r?' · '+r:'');
 let w=$('mine');if(!w){w=el('div',{id:'mine'});$('hist').before(w)}w.innerHTML='';
 const list=(A.assign||[]).filter(a=>a.kind==='training'||!S.exam);
 if(list.length){w.appendChild(el('p',{class:'note'},'Назначено инструктором:'));
  const ul=el('ul',{class:'asg'});list.forEach(a=>ul.appendChild(el('li',null,
   (a.kind==='exam'?'Практический экзамен':(a.scenario_id+(a.variant?' · '+a.variant:'')+' · '+a.mode))+(a.note?' · '+a.note:'')+(a.due?' · до '+a.due:'')+(a.done?' · выполнено: '+a.done:''),
   a.kind==='training'?el('button',{class:'k mini',disabled:!!A.attempt,onclick:()=>startAssigned(a)},'Начать'):
   el('button',{class:'k mini',disabled:!!A.attempt,onclick:()=>{setMode('Практ. экзамен');updVar();modeUi()}},'К экзамену'))));w.appendChild(ul)}
 let h=$('helpreq');if(!h){h=el('div',{id:'helpreq',class:'arow'},el('input',{id:'hr-t',placeholder:'Вопрос инструктору (необязательно)',maxlength:200}),
  el('button',{class:'k',onclick:helpReq},'Позвать инструктора'));$('hist').before(h)}
 h.hidden=!A.attempt||!!S.exam;
 if(A.user.must_change&&!$('pwforce')){const c=el('div',{class:'card',id:'pwforce'},el('h2',null,'Смените временный пароль'),
  el('p',{class:'note'},'Пароль выдан администратором. Придумайте свой (не короче 6 символов).'),pwForm(()=>{c.remove();A.user.must_change=false}));$('auth').after(c)}}
async function helpReq(){if(!A.attempt)return;const t=$('hr-t').value;try{await api('/api/attempts/'+A.attempt+'/help',{method:'POST',body:JSON.stringify({text:t})});$('hr-t').value='';logLocal('Запрос отправлен инструктору'+(t?': '+t:''))}catch(e){authMsg(e.message)}}
async function startAssigned(a){if(A.attempt)return;restored=1;setMode(a.mode);$('scn').value=a.scenario_id;updVar();modeUi();
 try{const d=await api('/api/attempts',{method:'POST',body:JSON.stringify({scenario_id:a.scenario_id,mode:a.mode,variant:a.variant||null,assignment_id:a.id})});
  A.attempt=d.id;S.liveAfter=-1;resetLog();clearExtras();applyScenario(d.scenario);showTask(d.scenario);showHint(d.hint);
  log('Попытка №'+d.id+' начата по назначению, сценарий '+a.scenario_id+', режим «'+a.mode+'»','attempt_start',{assignment:a.id});authMsg('');await loadMe()}
 catch(e){authMsg(e.message)}}
function pwForm(done){const o=el('input',{type:'password',placeholder:'Текущий пароль',autocomplete:'current-password'}),n=el('input',{type:'password',placeholder:'Новый пароль',autocomplete:'new-password'}),m=el('p',{class:'vmsg'});
 return el('div',{class:'frm'},o,n,el('button',{class:'k',onclick:async()=>{const r=await act(m,()=>api('/api/password',{method:'POST',body:JSON.stringify({old:o.value,new:n.value})}),'Пароль изменён');if(r){o.value='';n.value='';if(done)done()}}},'Сменить пароль'),m)}
$('logout').onclick=async()=>{try{if(A.attempt&&!S.exam)await api('/api/attempts/'+A.attempt+'/finish',{method:'POST'})}catch(e){}
 try{await api('/api/logout',{method:'POST'})}catch(e){}try{localStorage.removeItem('mbtoken')}catch(e){}location.reload()};

/* ---------- связь с сервером во время работы: инструктор, пауза, обстановка, потеря связи (ТЗ SIM03, INS02, TEC08, EX06) ---------- */
S.liveAfter=-1;const LV={fail:0,lostAt:0,mismatch:0,busy:0,focusSent:0,lastFocus:0,hold:0};
/* пока браузер сам начинает или завершает попытку, расхождение с сервером — не повод перезагружать упражнение */
const _fin14=finishAttempt;finishAttempt=async function(){LV.hold++;try{return await _fin14()}finally{LV.hold--;LV.mismatch=0}};
const _start14=startAttempt;startAttempt=async function(){LV.hold++;restored=1;S.liveAfter=-1;try{return await _start14()}finally{LV.hold--;LV.mismatch=0}};
$('finish').onclick=finishAttempt;$('start').onclick=startAttempt;$('again').onclick=()=>{$('result').hidden=true;startAttempt()};
function micState(){return SP.stream?'ok':(SP.asked?'нет доступа':'не включён')}
async function livePoll(){if(!A.token||!A.user||LV.busy)return;if(!restored){if(A.attempt)await restoreOnce();restored=1}LV.busy=1;
 try{const d=await _api14('/api/live',{method:'POST',body:JSON.stringify({attempt:A.attempt,after:A.attempt?S.liveAfter:-1,st:snap(),mic:micState(),focus:document.hasFocus()})});
  if(LV.fail){const lost=Math.round((Date.now()-LV.lostAt)/1000);connBar(false);if(A.attempt&&lost>=4)log('Связь с сервером восстановлена (не было '+lost+' с)','conn_restored',{s:lost})}LV.fail=0;
  if((d.active_attempt||null)!==(A.attempt||null)&&!LV.hold){if(++LV.mismatch>=2){LV.mismatch=0;await adopt(d)}}else LV.mismatch=0;
  if(A.attempt&&d.active_attempt===A.attempt){setPaused(!!d.paused);S.ctl=d.ctl||{};noiseUpd();
   (d.events||[]).forEach(liveEvent);if(typeof d.last_id==='number')S.liveAfter=d.last_id}
  else{setPaused(false);S.ctl={};noiseUpd()}}
 catch(e){if(!LV.fail){LV.lostAt=Date.now()}LV.fail++;if(LV.fail>=2)connBar(true)}
 finally{LV.busy=0}}
setInterval(livePoll,2000);
function connBar(on){let b=$('connbar');if(!b){b=el('div',{id:'connbar',role:'alert'},'Нет связи с сервером. Ваши действия могут не сохраниться: проверьте сеть. Попытка продолжится, когда связь вернётся.');document.body.prepend(b)}b.hidden=!on}
async function adopt(d){ /* инструктор запустил, повторил или остановил упражнение; экзаменатор возобновил попытку */
 const was=A.attempt;restored=1;
 if(!d.active_attempt){A.attempt=null;S.exam=null;resetLog();clearExtras();$('task').hidden=true;await loadMe();
  if(d.ended&&d.ended.status==='tech')authMsg('Попытка №'+was+' прервана по технической причине'+(d.ended.tech_reason?': '+d.ended.tech_reason:'')+'. Решение примет экзаменатор.');
  else if(was){authMsg('Инструктор завершил упражнение №'+was+'.');if(d.ended&&d.ended.status==='finished')showAttempt(was)}return}
 A.attempt=d.active_attempt;S.liveAfter=-1;
 try{const x=await api('/api/attempts/'+d.active_attempt);resetLog();clearExtras();setMode(x.attempt.mode);
  if(x.scenario){applyScenario(x.scenario);showTask(x.scenario);applyState(x.state)}showHint(x.hint||null);
  x.events.forEach((e,i)=>{const div=document.createElement('div');div.textContent=String(i+1).padStart(3,'0')+' '+e.ts.slice(11,19)+' '+e.text;$('log').prepend(div)});S.seq=x.events.length;
  await loadMe();authMsg(x.attempt.exam_id?'Экзаменатор возобновил попытку: продолжайте с того же места.':'Инструктор запустил упражнение №'+d.active_attempt+'.')}
 catch(e){authMsg(e.message)}}
function liveEvent(e){const m=e.data||{};
 if(e.code==='instr_say'){const heard=S.on&&(S.ch===m.ch||(S.dw&&m.ch===16)||S.scan);if(heard)rx({ch:m.ch,from:m.from,text:m.text,weak:S.ctl&&S.ctl.weak})}
 else if(e.code==='shore_query'){if(m.text)rx(m)}
 else if(e.code==='instr_dsc'){if(!S.on)return;S.dscIn=m;S.calls.push('Принят DSC '+m.cat+' от '+m.from);
  logLocal('ПРИЁМ DSC '+m.cat+' от '+m.from+(m.mmsi?' (MMSI '+m.mmsi+')':'')+(m.wch?', рабочий канал '+m.wch:'')+(m.text?': '+m.text:''));beep(m.cat);
  let p=$('t-rx');if(!p){p=el('p',{id:'t-rx',class:'note'});$('t-hint').before(p)}p.textContent='Принят вызов DSC '+m.cat+' от '+m.from+(m.wch?', рабочий канал '+m.wch:'')+(m.text?' · '+m.text:'');draw();
  setTimeout(()=>{if(S.dscIn===m){S.dscIn=null;draw()}},20000)}
 else if(e.code==='instr_hint'){$('t-hint').textContent='Подсказка инструктора: '+(m.text||'')}
 else if(e.code==='instr_gnss'){if(m.fault){S.gnssFault=1;S.gnss=0;S.pos='нет позиции GNSS'}else{S.gnssFault=0;S.gnss=1;S.pos=S.basePos}$('gnss').setAttribute('aria-pressed',!!S.gnss);logLocal(m.fault?'GNSS: отказ приёмника (позиции нет)':'GNSS: приёмник снова работает');draw()}
 else if(e.code==='instr_rollback'){const st=m.st||{};S.on=st.on?1:0;S.ch=st.ch||16;S.gnss=st.gnss==null?S.gnss:(st.gnss?1:0);S.dw=st.dw?1:0;S.scan=st.scan?1:0;S.dist=st.dist?2:0;S.busy=st.busy?1:0;
  S.menu=null;S.leaf=null;S.urg=null;S.tx=0;$('pwr').setAttribute('aria-pressed',!!S.on);$('gnss').setAttribute('aria-pressed',!!S.gnss);['dw','scan'].forEach(x=>$(x).setAttribute('aria-pressed',!!S[x]));
  if(typeof posClose==='function')posClose();reloadLog().then(()=>logLocal('Инструктор вернул упражнение к контрольной точке'));draw()}}
function applyState(st){if(!st)return;S.on=st.on?1:0;S.ch=st.ch||S.ch;if(st.gnss!=null&&!S.gnssFault)S.gnss=st.gnss?1:0;S.dw=st.dw?1:0;S.scan=st.scan?1:0;S.dist=st.dist?2:0;
 $('pwr').setAttribute('aria-pressed',!!S.on);$('gnss').setAttribute('aria-pressed',!!S.gnss);['dw','scan'].forEach(k=>$(k).setAttribute('aria-pressed',!!S[k]));draw()}
/* ТЗ TEC08: после перезагрузки страницы попытка продолжается из последнего подтверждённого состояния станции */
async function restoreOnce(){if(restored||!A.attempt)return;restored=1;try{const x=await _api14('/api/attempts/'+A.attempt);if(x.scenario&&x.attempt.status==='in_progress'){clearExtras();applyScenario(x.scenario);applyState(x.state);showTask(x.scenario);if(x.hint)showHint(x.hint)}}catch(e){}}
async function reloadLog(){if(!A.attempt)return;try{const x=await api('/api/attempts/'+A.attempt);resetLog();x.events.forEach((e,i)=>{const div=document.createElement('div');div.textContent=String(i+1).padStart(3,'0')+' '+e.ts.slice(11,19)+' '+e.text;$('log').prepend(div)});S.seq=x.events.length;if(x.hint)showHint(x.hint)}catch(e){}}
function setPaused(p){S.paused=p;let o=$('pausebox');if(!o){o=el('div',{id:'pausebox',role:'status'},el('b',null,'ПАУЗА'),el('span',null,'Инструктор приостановил упражнение. Подождите.'));document.querySelector('.radio').appendChild(o)}o.hidden=!p;if(p&&S.tx)ptt(0)}
document.addEventListener('keydown',e=>{if(S.paused&&(e.code==='Space'||e.key.startsWith('Arrow')||e.key==='Enter')){e.stopImmediatePropagation();e.preventDefault()}},true);
/* приём: «слабый сигнал» тише, DSC — короткий сигнал */
const _say14=say;say=function(t){if(S.ctl&&S.ctl.weak){try{if(!window.speechSynthesis||!S.on)return;const u=new SpeechSynthesisUtterance(t);u.lang='en-GB';u.rate=0.9;u.volume=$('vol').value/30;speechSynthesis.cancel();speechSynthesis.speak(u)}catch(e){}}else _say14(t)};
const _rx14=rx;rx=function(m){if(m.weak)m=Object.assign({},m,{text:m.text+' (слабый сигнал)'});_rx14(m)};
let AC=null,NZ=null;function audio(){if(!AC){try{AC=new (window.AudioContext||window.webkitAudioContext)()}catch(e){}}if(AC&&AC.state==='suspended')AC.resume().catch(()=>{});return AC}
document.addEventListener('pointerdown',()=>{if(AC)AC.resume().catch(()=>{})});
function beep(cat){const ac=audio();if(!ac||!S.on)return;const o=ac.createOscillator(),g=ac.createGain();o.frequency.value=cat==='DISTRESS ACK'||cat==='URGENCY'?1300:880;g.gain.value=0.05*$('vol').value/10;o.connect(g).connect(ac.destination);o.start();o.stop(ac.currentTime+0.6)}
function noiseUpd(){const lvl=(S.ctl&&S.ctl.noise)||0;const audible=lvl&&S.on&&A.attempt&&(+$('sql').value)<lvl*3;
 if(audible&&!NZ){const ac=audio();if(!ac)return;const b=ac.createBuffer(1,ac.sampleRate*2,ac.sampleRate),d=b.getChannelData(0);for(let i=0;i<d.length;i++)d[i]=Math.random()*2-1;
  const s=ac.createBufferSource();s.buffer=b;s.loop=true;const g=ac.createGain();s.connect(g).connect(ac.destination);s.start();NZ={s,g}}
 if(NZ){if(!audible){NZ.s.stop();NZ=null}else NZ.g.gain.value=0.012*lvl*$('vol').value/10}}
['sql','vol'].forEach(id=>$(id).addEventListener('input',noiseUpd));
const _draw14=draw;draw=function(){_draw14();if(!S.on||S.menu)return;const L=$('lcd');
 const lvl=(S.ctl&&S.ctl.noise)||0;if(lvl&&A.attempt){const d=el('div',{class:'bar',style:'font-size:18px;margin-top:2px'},'ПОМЕХИ '+'▮'.repeat(lvl)+((+$('sql').value)>=lvl*3?' · SQL подавляет шум':''));L.insertBefore(d,L.querySelector('.sim'))}
 if(S.dscIn){const d=el('div',{class:'alert',style:'font-size:18px;display:block;margin-top:2px'},'DSC '+S.dscIn.cat+' · '+S.dscIn.from+(S.dscIn.wch?' · CH'+S.dscIn.wch:''));L.insertBefore(d,L.querySelector('.sim'))}};
/* технические события (ТЗ EX06): фиксируются, но не считаются нарушением */
function focusLost(){if(!A.attempt||Date.now()-LV.lastFocus<10000)return;LV.lastFocus=Date.now();LV.focusSent=1;log('Окно тренажёра потеряло фокус','focus_lost',{})}
window.addEventListener('blur',focusLost);document.addEventListener('visibilitychange',()=>{if(document.hidden)focusLost()});
window.addEventListener('focus',()=>{if(LV.focusSent&&A.attempt){LV.focusSent=0;log('Окно тренажёра снова активно','focus_back',{})}});
window.addEventListener('pagehide',()=>{if(!A.attempt||!A.token)return;try{fetch('/api/attempts/'+A.attempt+'/events',{method:'POST',keepalive:true,headers:{'Content-Type':'application/json',Authorization:'Bearer '+A.token},body:JSON.stringify({text:'Окно тренажёра закрыто или перезагружено',code:'window_close',channel:S.ch,data:{st:snap()}})})}catch(e){}});
const _micInit14=micInit;micInit=async function(){const had=SP.asked;const s=await _micInit14();if(!s&&!had&&A.attempt)log('Микрофон недоступен','mic_fail',{});return s};

/* ---------- «Обучение» и «Справка»: общий показ разделов ---------- */
function renderBlocks(body){const box=el('div',{class:'doc'});(body||[]).forEach(b=>{
 if(typeof b==='string')box.appendChild(el('p',null,b));
 else if(b.list)box.appendChild(el(b.ordered?'ol':'ul',null,b.list.map(x=>el('li',null,x))));
 else if(b.table)box.appendChild(el('table',{class:'tb'},b.table.map((r,i)=>el('tr',null,r.map(c=>el(i===0&&b.head!==false?'th':'td',null,c))))));
 else if(b.sample)box.appendChild(el('pre',{class:'sample'},b.sample));
 else if(b.note)box.appendChild(el('p',{class:'note'},b.note));
 else if(b.scenario)box.appendChild(el('button',{class:'k mini',onclick:()=>openScenario(b.scenario)},'Открыть '+b.scenario+' в тренажёре (режим «Обучение»)'))});return box}
function openScenario(sid){showTab('trainer');if(A.attempt){authMsg('Сначала завершите текущую попытку');return}setMode('Обучение');$('scn').value=sid;updVar();modeUi();clearExtras();authMsg('Выбран сценарий '+sid+': нажмите «Начать».')}
function docView(v,title,sections,extra){const nav=el('nav',{class:'toc'}),main=el('div',{class:'docmain'});
 sections.forEach((s,i)=>{nav.appendChild(el('button',{class:'tocb','aria-pressed':String(i===0),onclick:e=>{nav.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed','false'));e.target.setAttribute('aria-pressed','true');show(s)}},s.title))});
 function show(s){main.innerHTML='';main.appendChild(el('h2',null,s.title));if(s.intro)main.appendChild(el('p',{class:'note'},s.intro));
  (s.items||[]).forEach(it=>{const d=el('details',{class:'art',open:(s.items.length<=3)||null},el('summary',null,it.title),renderBlocks(it.body));main.appendChild(d)});if(s.after)s.after(main)}
 v.appendChild(el('div',{class:'vhead'},el('h1',null,title),extra||null));v.appendChild(el('div',{class:'docwrap'},nav,main));if(sections[0])show(sections[0])}
async function viewLearn(v){try{const d=await api('/api/content/learn');docView(v,'Обучение',d.sections,el('p',{class:'note'},d.note||''))}catch(e){v.appendChild(el('div',{class:'card'},el('h2',null,'Обучение'),el('p',null,e.message)))}}
async function viewHelp(v){try{const d=await api('/api/content/help');const secs=d.sections.slice();
 secs.push({title:'Моя учётная запись',items:[],after:m=>{m.appendChild(el('p',null,'Логин: '+A.user.username+' · роли: '+roles().map(r=>ROLE_RU[r]).join(', ')+(A.user.group?' · группа: '+A.user.group:'')));m.appendChild(pwForm())}});
 docView(v,'Справка',secs,d.exam?el('p',{class:'vmsg bad'},'Идёт экзамен: доступны только опубликованные правила оценки и техническая помощь.'):null)}catch(e){v.appendChild(el('p',null,e.message))}}

/* ---------- «Результаты» слушателя ---------- */
async function viewResults(v){v.appendChild(el('div',{class:'vhead'},el('h1',null,'Результаты')));const m=el('p',{class:'vmsg'});v.appendChild(m);
 try{const d=await api('/api/my/results');
  v.appendChild(el('div',{class:'card'},el('h2',null,'Теоретический экзамен'),el('p',null,'Не проводился: модуль теоретического экзамена в разработке.')));
  const ex=el('div',{class:'card'},el('h2',null,'Практические экзамены'));
  if(!d.exams.length)ex.appendChild(el('p',{class:'note'},'Экзаменов ещё не было.'));
  else ex.appendChild(tbl(['№','Начало','Итог (машинный)','',''],d.exams.map(x=>[x.id,fmtT(x.started_at),x.overall+(x.status==='timeout'?' · время истекло':''),'',
   el('button',{class:'k mini',onclick:()=>dl('/api/protocol/exam/'+x.id,m)},'Протокол')])));v.appendChild(ex);
  const at=el('div',{class:'card'},el('h2',null,'Попытки'));
  at.appendChild(tbl(['№','Дата','Сценарий','Режим','Итог','Заключение','Решение экзаменатора',''],d.attempts.map(a=>[a.id,fmtT(a.started_at),a.scenario_id+(a.variant?' · '+a.variant:''),a.mode+(a.exam_id?' · экз. №'+a.exam_id+', задание '+(a.exam_pos+1):''),
   a.total!=null?a.total+' / 100':(a.earned!=null?'панель '+a.earned:'—'),a.status==='finished'?(VERD[a.verdict]||'—')+(a.critical.length?' · '+a.critical.join('; '):''):STAT[a.status],
   a.decision?a.decision.title+' ('+a.decision.by+', '+fmtT(a.decision.ts)+')':(a.mode==='Практ. экзамен'?'ожидает утверждения':'—'),
   el('span',null,el('button',{class:'k mini',onclick:()=>{showTab('trainer');showAttempt(a.id)}},'Разбор'),a.status==='finished'?el('button',{class:'k mini',onclick:()=>dl('/api/protocol/attempt/'+a.id,m)},'Протокол'):null)])));
  v.appendChild(at)}catch(e){msg(m,e.message,1)}}
function tbl(head,rows,cls){return el('div',{class:'tbw'},el('table',{class:'tb '+(cls||'')},el('tr',null,head.map(h=>el('th',null,h))),rows.map(r=>el('tr',null,r.map(c=>el('td',null,c))))))}

/* ---------- кабинет инструктора «Группы» (ТЗ INS01, INS02, USR02, SIM03) ---------- */
function viewGroups(v){
 const top=el('div',{class:'vhead'},el('h1',null,'Кабинет инструктора'),el('p',{class:'note'},'Сеансы обновляются каждые 3 секунды. Видны только ваши группы (ТЗ INS01).'));
 const ses=el('div',{class:'card'},el('h2',null,'Сеансы слушателей'),el('div',{id:'ses'}));
 const det=el('div',{id:'det'});const grp=el('div',{class:'card',id:'grpbox'});const asg=el('div',{class:'card',id:'asgbox'});
 v.append(top,ses,det,el('div',{class:'two'},grp,asg));
 const tick=async()=>{try{renderSessions(await api('/api/staff/sessions'))}catch(e){$('ses').textContent=e.message}if(V.detail)loadDetail(V.detail,true)};
 tick();V.timer=setInterval(tick,3000);renderGroupsBox();renderAssignBox()}
function renderSessions(groups){const box=$('ses');if(!box)return;box.innerHTML='';
 if(!groups.length){box.appendChild(el('p',{class:'note'},'У вас нет групп. Создайте группу ниже или попросите администратора назначить вас на группу.'));return}
 groups.forEach(g=>{box.appendChild(el('h3',null,g.name+' · слушателей: '+g.members.length));
  box.appendChild(tbl(['Слушатель','Связь','Микрофон','Упражнение','Этап','Время','Станция','Запросы','Сбои',''],g.members.map(u=>{const a=u.attempt;const st=(a&&a.st)||{};
   return[el('button',{class:'lnk',onclick:()=>userHistory(u)},u.name),u.online?'✔ на связи':'— нет',u.mic||'—',
    a?(a.scenario_id+(a.variant?' · '+a.variant:'')+' · '+a.mode+(a.paused?' · ПАУЗА':'')):(u.tech?'техн. прерывание №'+u.tech.id:'—'),
    a?el('span',{class:'stage'},a.stage||''):'',a?mmss(a.elapsed)+(a.exam_left!=null?' (осталось '+mmss(a.exam_left)+')':''):'',
    a?(st.on?'ВКЛ · CH'+st.ch+(st.dw?' · DW':'')+(st.scan?' · SCAN':'')+(st.gnss===0?' · NO GNSS':'')+(st.dist?' · DISTRESS':''):'ВЫКЛ'):'',
    a&&a.requests.length?el('b',{class:'req'},a.requests.length+': '+a.requests[a.requests.length-1].replace('Запрос инструктору: ','')):'',a?String(a.failures||''):'',
    el('span',null,a?el('button',{class:'k mini',onclick:()=>loadDetail(a.id)},'Открыть'):null,!a||a.mode!=='Практ. экзамен'?el('button',{class:'k mini',onclick:()=>startForm(u)},'Запустить'):null)]}),'ses'))})}
function startForm(u){const d=$('det');d.innerHTML='';V.detail=null;const sc=el('select'),va=el('select'),mo=el('select',null,['Обучение','Свободная практика'].map(x=>el('option',{value:x},x))),m=el('p',{class:'vmsg'});
 scenOptions(sc);varOptions(va,sc.value,true);sc.onchange=()=>varOptions(va,sc.value,true);
 d.appendChild(el('div',{class:'card'},el('h2',null,'Запустить упражнение: '+u.name),el('div',{class:'frm'},el('label',null,'Сценарий',sc),el('label',null,'Вариант',va),el('label',null,'Режим',mo),
  el('button',{class:'k',onclick:async()=>{const r=await act(m,()=>api('/api/staff/start',{method:'POST',body:JSON.stringify({user_id:u.id,scenario_id:sc.value,variant:va.value,mode:mo.value})}),'Упражнение запущено: у слушателя оно откроется через 2–4 секунды');if(r)loadDetail(r.id)}},'Запустить')),
  el('p',{class:'note'},'Текущая учебная попытка слушателя будет прервана. Экзамен инструктор не запускает: его начинает слушатель.'),m))}
async function userHistory(u){const d=$('det');d.innerHTML='';V.detail=null;const m=el('p',{class:'vmsg'});
 try{const r=await api('/api/staff/users/'+u.id+'/attempts');d.appendChild(el('div',{class:'card'},el('h2',null,'Попытки: '+u.name),m,
  tbl(['№','Дата','Сценарий','Режим','Статус','Итог','Решение',''],r.attempts.map(a=>[a.id,fmtT(a.started_at),a.scenario_id+(a.variant?' · '+a.variant:''),a.mode,STAT[a.status]||a.status,a.total!=null?a.total:'—',a.decision?a.decision.title:'—',
   el('span',null,el('button',{class:'k mini',onclick:()=>loadDetail(a.id)},'Разбор'),a.status!=='in_progress'?el('button',{class:'k mini',onclick:()=>dl('/api/protocol/attempt/'+a.id,m)},'PDF'):null)]))))}catch(e){msg(m,e.message,1);d.appendChild(m)}}
async function loadDetail(id,quiet){if(quiet&&RP.t)return;V.detail=id;const d=$('det');if(!d)return;
 if(quiet&&d.contains(document.activeElement)&&/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName))return; /* не мешаем печатать */
 try{const x=await api('/api/staff/attempts/'+id);if(V.detail!==id)return;const keep=d.querySelector('.evlist');const sc=keep?keep.scrollTop:0;d.innerHTML='';d.appendChild(attemptCard(x));const nl=d.querySelector('.evlist');if(nl)nl.scrollTop=sc;
  if(x.attempt.status!=='in_progress'&&quiet)V.detail=null}catch(e){d.innerHTML='';d.appendChild(el('p',{class:'vmsg bad'},e.message));V.detail=null}}
function attemptCard(x){const a=x.attempt,u=x.user||{},m=el('p',{class:'vmsg'});const exam=x.can.exam;
 const card=el('div',{class:'card det'});
 card.appendChild(el('div',{class:'dhead'},el('h2',null,'Попытка №'+a.id+' · '+(u.full_name||u.username)+(u.group_name?' · '+u.group_name:'')),
  el('span',{class:'note'},a.scenario_id+(a.variant?' · вариант '+a.variant:'')+' · '+a.mode+' · '+(STAT[a.status]||a.status)+(x.started_by?' · запустил '+x.started_by:'')+(a.content_ver?' · '+a.content_ver:'')),
  el('button',{class:'k mini',onclick:()=>{V.detail=null;$('det').innerHTML=''}},'Закрыть')));
 if(x.live)card.appendChild(el('p',{class:'note'},'Этап: '+(x.live.stage||'—')+' · время '+mmss(x.live.elapsed)+(x.live.exam_left!=null?' · до конца экзамена '+mmss(x.live.exam_left):'')+' · микрофон: '+(x.live.mic||'—')+' · окно активно: '+(x.live.focus===false?'нет':'да')));
 if(x.can.control||(exam&&x.attempt.status==='in_progress'&&(has('examiner')||x.can.control)))card.appendChild(controls(x,m));
 card.appendChild(m);
 const ev=el('div',{class:'evlist'});x.events.slice().reverse().forEach(e=>ev.appendChild(el('div',{class:'ev'+(e.voided?' void':'')+(e.actor?' staff':'')},
  el('span',{class:'evt'},'№'+e.id+' '+fmtT(e.ts).slice(12)),' ',e.text,e.actor?el('i',null,' — '+e.actor):null,
  e.audio?el('button',{class:'k mini',onclick:()=>playAudio(e.id,m)},'▶ аудио'):null,
  x.can.control&&!exam&&!e.voided&&e.code!=='instr_rollback'?el('button',{class:'k mini',title:'Вернуть упражнение к состоянию после этого события',onclick:()=>ctl(x,{action:'rollback',event_id:e.id},m)},'↩ сюда'):null)));
 card.appendChild(el('h3',null,'Хронология (новые сверху; зачёркнуто — отменено возвратом)'));card.appendChild(ev);
 if(x.attempt.status!=='in_progress')card.appendChild(el('div',{class:'arow'},el('button',{class:'k mini',onclick:()=>dl('/api/protocol/attempt/'+a.id,m)},'Протокол PDF'),
  x.can.evidence?el('button',{class:'k mini',onclick:()=>dl('/api/review/attempts/'+a.id+'/evidence',m)},'Архив доказательств'):null,
  el('button',{class:'k mini',onclick:()=>replay(x,card)},'Воспроизвести попытку')));
 if(x.effective)card.appendChild(resultBox(x,m));
 else if(x.attempt.status==='tech'){card.appendChild(el('p',{class:'vmsg bad'},'Техническое прерывание: '+(x.attempt.tech_reason||'')+'. Оценки нет, нужно решение экзаменатора (ТЗ EX06).'));
  if(x.reviews.length)card.appendChild(tbl(['Время','Экзаменатор','Решение','Причина'],x.reviews.map(r=>[fmtT(r.ts),r.examiner,DEC[r.new_value]||r.new_value,r.reason])));
  if(x.can.review)card.appendChild(decisionForm(x,m))}
 return card}
async function ctl(x,body,m){const r=await act(m,()=>api('/api/staff/attempts/'+x.attempt.id+'/control',{method:'POST',body:JSON.stringify(body)}),'Выполнено: '+(CTL_OK[body.action]||body.action));
 if(r){if(r.new_attempt){loadDetail(r.new_attempt)}else loadDetail(x.attempt.id)}}
const CTL_OK={pause:'пауза',resume:'продолжение',hint:'подсказка отправлена',checkpoint:'контрольная точка поставлена',rollback:'возврат выполнен',restart:'упражнение начато заново',stop:'упражнение остановлено',mark:'эпизод отмечен',tech_stop:'попытка прервана технически',say:'реплика передана',dsc:'вызов DSC передан',noise:'помехи',weak:'слабый сигнал',noanswer:'режим «нет ответа»',delay:'задержка ответа',gnss:'GNSS'};
const CF={};/* поля формы инструктора не сбрасываются при обновлении карточки каждые 3 с */
function keep(e,key){if(CF[key]!=null)e.value=CF[key];e.addEventListener('input',()=>{CF[key]=e.value});e.addEventListener('change',()=>{CF[key]=e.value});return e}
function controls(x,m){const box=el('div',{class:'ctlbox'});const exam=x.can.exam,c=x.ctl||{};
 const inp=(ph,w,key)=>{const e=el('input',{placeholder:ph,style:w?'width:'+w:null,maxlength:300});return key?keep(e,key):e};
 if(exam){const t=inp('Что произошло (для протокола)',null,'mark');const r=inp('Причина технического прерывания',null,'tech');
  box.append(el('p',{class:'note'},'Экзамен: инструктор только наблюдает. Доступны отметка эпизода и техническое прерывание; всё фиксируется в протоколе (ТЗ INS02, EX06).'),
   el('div',{class:'arow'},t,el('button',{class:'k mini',onclick:()=>ctl(x,{action:'mark',text:t.value},m)},'Отметить эпизод')),
   el('div',{class:'arow'},r,el('button',{class:'k mini danger',onclick:()=>{if(r.value.trim().length<3){msg(m,'Укажите причину прерывания',1);return}ctl(x,{action:'tech_stop',text:r.value},m)}},'Техническое прерывание')));return box}
 const hint=inp('Текст подсказки слушателю',null,'hint'),mark=inp('Комментарий к эпизоду',null,'mark');
 box.appendChild(el('div',{class:'arow'},
  x.attempt.paused?el('button',{class:'k mini',onclick:()=>ctl(x,{action:'resume'},m)},'▶ Продолжить'):el('button',{class:'k mini',onclick:()=>ctl(x,{action:'pause'},m)},'⏸ Пауза'),
  el('button',{class:'k mini',onclick:()=>ctl(x,{action:'checkpoint'},m)},'Контрольная точка'),el('button',{class:'k mini',onclick:()=>ctl(x,{action:'rollback'},m)},'↩ К контрольной точке'),
  el('button',{class:'k mini',onclick:()=>ctl(x,{action:'restart'},m)},'⟲ Повтор с начала'),
  el('button',{class:'k mini',onclick:()=>ctl(x,{action:'stop',how:'finish'},m)},'■ Остановить с оценкой'),el('button',{class:'k mini',onclick:()=>ctl(x,{action:'stop',how:'abandon'},m)},'■ Без оценки')));
 box.appendChild(el('div',{class:'arow'},hint,el('button',{class:'k mini',onclick:()=>{ctl(x,{action:'hint',text:hint.value},m);hint.value='';CF.hint=''}},'Подсказка'),mark,el('button',{class:'k mini',onclick:()=>ctl(x,{action:'mark',text:mark.value},m)},'Отметить эпизод')));
 /* собеседник: берег, судно или VTS (ТЗ SIM03) */
 const role=keep(el('select',null,[['shore','Берег'],['ship','Судно'],['vts','VTS']].map(([k,n])=>el('option',{value:k},n))),'role'),stn=inp('Позывной/название, напр. BOLASHAK RADIO','220px','stn'),ch=keep(el('input',{type:'number',min:1,max:88,value:16,style:'width:64px',title:'Канал'}),'ch');
 const txt=keep(el('input',{placeholder:'Реплика по-английски: Training Star, this is Bolashak Radio, say again your position, over',list:'phr',style:'flex:3'}),'txt');
 const dl_=el('datalist',{id:'phr'},['Say again, over.','Received, over.','Stand by, over.','Switch to channel 12, over.','Say again your position, over.','Say again number of persons on board, over.','Seelonce Mayday.'].map(p=>el('option',{value:p})));
 const cat=keep(el('select',null,[['routine','ROUTINE (обычный вызов)'],['safety','SAFETY'],['urgency','URGENCY'],['distress_ack','DISTRESS ACK (подтверждение)']].map(([k,n])=>el('option',{value:k},n))),'cat'),mmsi=inp('MMSI, 9 цифр','110px','mmsi'),wch=keep(el('input',{type:'number',min:1,max:88,placeholder:'раб. к.',style:'width:70px'}),'wch');
 const st=(x.live&&x.live.st)||{};
 box.appendChild(el('div',{class:'sub'},el('b',null,'Собеседник (вы говорите за берег, судно или VTS)'),el('span',{class:'note'},' станция слушателя: '+(st.on?'ВКЛ, CH'+st.ch+(st.dw?' + DW 16':'')+(st.scan?' SCAN':''):'выключена')+' — голос услышит только на своём канале'),
  el('div',{class:'arow'},role,stn,el('label',{class:'inl'},'CH ',ch),txt,dl_,el('button',{class:'k mini',onclick:()=>{ctl(x,{action:'say',role:role.value,station:stn.value,ch:+ch.value,text:txt.value},m);txt.value='';CF.txt=''}},'Передать голосом')),
  el('div',{class:'arow'},cat,mmsi,el('label',{class:'inl'},'раб. ',wch),el('button',{class:'k mini',onclick:()=>ctl(x,{action:'dsc',role:role.value,station:stn.value,category:cat.value,mmsi:mmsi.value,ch:+wch.value||null,text:''},m)},'Отправить DSC'))));
 /* учебная обстановка (ТЗ SIM04) */
 const nz=el('select',{onchange:()=>ctl(x,{action:'noise',level:+nz.value},m)},[0,1,2,3].map(l=>el('option',{value:l,selected:(c.noise||0)==l||null},l?'помехи '+l:'без помех')));
 const chk=(k,lab,action)=>el('label',{class:'inl'},el('input',{type:'checkbox',checked:!!c[k]||null,onchange:e=>ctl(x,{action,on:e.target.checked},m)}),' '+lab);
 const dly=el('input',{type:'number',min:0,max:60,value:c.delay||0,style:'width:60px'});
 box.appendChild(el('div',{class:'sub'},el('b',null,'Учебная обстановка'),el('div',{class:'arow'},nz,chk('weak','слабый сигнал','weak'),chk('noanswer','собеседник не отвечает','noanswer'),chk('gnss_fault','отказ GNSS','gnss'),
  el('label',{class:'inl'},'задержка ответа, с ',dly),el('button',{class:'k mini',onclick:()=>ctl(x,{action:'delay',seconds:+dly.value},m)},'Применить'))));
 return box}
async function playAudio(eid,m){try{const r=await fetch('/api/review/audio/'+eid,{headers:{Authorization:'Bearer '+A.token}});if(!r.ok){const d=await r.json().catch(()=>({}));throw new Error(d.detail||'Ошибка '+r.status)}
 const u=URL.createObjectURL(await r.blob());const au=new Audio(u);au.onended=()=>URL.revokeObjectURL(u);await au.play();return au}catch(e){if(m)msg(m,e.message,1)}}
/* воспроизведение попытки по времени: события, состояние станции и звук синхронно (ТЗ REP03) */
const RP={t:null,au:null};function stopReplay(){clearTimeout(RP.t);RP.t=null;if(RP.au){RP.au.pause();RP.au=null}}
function replay(x,card){stopReplay();let box=card.querySelector('.rp');if(box)box.remove();box=el('div',{class:'rp'});const scr=el('div',{class:'rpscr'}),line=el('div',{class:'rpline'}),sp=el('select',null,[1,2,4,8].map(k=>el('option',{value:k},'×'+k)));
 box.append(el('div',{class:'arow'},el('b',null,'Воспроизведение'),sp,el('button',{class:'k mini',onclick:stopReplay},'Стоп')),scr,line);card.querySelector('.evlist').before(box);
 const evs=x.events;let st={on:0,ch:16};const t0=new Date(evs.length?evs[0].ts:0).getTime();let i=0;
 const show=e=>{if(e.st)st=Object.assign({},st,e.st);scr.textContent=(st.on?'ВКЛ':'ВЫКЛ')+' · CH'+String(st.ch||'').padStart(2,'0')+(st.dw?' · DW':'')+(st.scan?' · SCAN':'')+(st.gnss===0?' · NO GNSS':'')+(st.dist?' · DISTRESS':'')+(st.busy?' · BUSY':'');
  line.textContent='+'+mmss(Math.round((new Date(e.ts).getTime()-t0)/1000))+'  '+e.text+(e.voided?' [отменено]':'')};
 const step=async()=>{if(i>=evs.length){line.textContent+='  · конец записи';RP.t=null;return}const e=evs[i++];show(e);
  if(e.audio){RP.au=await playAudio(e.id)}
  const nx=evs[i];const gap=nx?Math.max(0,new Date(nx.ts)-new Date(e.ts)):0;RP.t=setTimeout(step,Math.min(gap/(+sp.value),15000))};step()}
/* результат: машинный расчёт, ручные исправления, решение (ТЗ USR03, REP02) */
function resultBox(x,m){const e=x.effective,box=el('div',{class:'resbox'});
 box.appendChild(el('h3',null,'Результат: '+(e.total!=null?e.total+' из '+(e.total_max||100):'панель '+e.earned+' из '+e.max_auto)+' · машинное заключение: '+(VERD[e.machine_verdict]||e.machine_verdict_text||'—')+(e.adjusted?' · после исправлений: '+(VERD[e.verdict_key]||'—'):'')));
 box.appendChild(el('p',{class:e.decision?'vmsg':'vmsg bad'},e.decision?'Подтверждённое решение: '+e.decision.title+' — '+e.decision.by+', '+fmtT(e.decision.ts)+', версия '+e.decision.version+'. Основание: '+e.decision.reason:'Решение экзаменатора ещё не принято.'));
 (e.critical||[]).forEach(c=>box.appendChild(el('p',{class:'crit'},'✘ Критическая ошибка: '+c.title+' — '+c.note)));
 const rows=[];const can=x.can.review&&x.attempt.status==='finished';
 const row=(part,i,it)=>{const pts=el('input',{type:'number',min:0,max:it.points,value:it.earned,style:'width:52px'}),rs=el('input',{placeholder:'причина исправления',style:'width:100%'});
  return[it.group,it.title+(it.said&&it.said.length?' · Сказано: «'+it.said.slice(0,2).join('»; «')+'»':'')+(it.found?' · Найдено: '+it.found:''),it.points,(it.machine_earned!=null?it.machine_earned+' → ':'')+it.earned+(it.status==='review'?' (на проверке)':''),
   el('span',{class:'note'},(it.note||'')+(it.adjusted?' · исправил '+it.adjusted.by+': '+it.adjusted.reason:'')),
   can?el('span',{class:'adj'},pts,rs,el('button',{class:'k mini',onclick:async()=>{const r=await act(m,()=>api('/api/review/attempts/'+x.attempt.id+'/adjust',{method:'POST',body:JSON.stringify({part,index:i,points:+pts.value,reason:rs.value})}),'Исправление сохранено, прежнее значение осталось в истории');if(r)loadDetail(x.attempt.id)}},'Исправить')):''];};
 (e.items||[]).forEach((it,i)=>rows.push(row('panel',i,it)));((e.voice||{}).items||[]).forEach((it,i)=>rows.push(row('voice',i,it)));
 box.appendChild(tbl(['Раздел','Критерий и доказательство','Макс','Балл','Пояснение',can?'Исправление (экзаменатор)':''],rows,'res'));
 if(x.reviews.length)box.appendChild(el('div',null,el('h3',null,'История проверки (ничего не удаляется)'),tbl(['Время','Экзаменатор','Что','Было','Стало','Причина'],x.reviews.map(r=>[fmtT(r.ts),r.examiner,r.kind==='adjust'?'пункт '+r.item_key:'решение, версия '+r.version,r.old_value||'—',r.kind==='decision'?(DEC[r.new_value]||r.new_value):r.new_value,r.reason]))));
 if(x.can.review)box.appendChild(decisionForm(x,m));
 return box}
function decisionForm(x,m){const tech=x.attempt.status==='tech';const sel=el('select',null,(tech?[['resume','Возобновить попытку (время экзамена сохраняется)'],['retake','Новая попытка (по технической причине)']]:[['pass','Зачтено'],['fail','Не зачтено'],['retake','Разрешить новую попытку']]).map(([k,n])=>el('option',{value:k},n)));
 const rs=el('input',{placeholder:'Основание решения (обязательно)',style:'flex:1'});
 return el('div',{class:'sub'},el('b',null,'Решение экзаменатора'),el('p',{class:'note'},'Решение фиксирует ваше ФИО, время и номер версии. Новое решение не стирает прежнее (ТЗ USR03).'),
  el('div',{class:'arow'},sel,rs,el('button',{class:'k mini',onclick:async()=>{const r=await act(m,()=>api('/api/review/attempts/'+x.attempt.id+'/decision',{method:'POST',body:JSON.stringify({decision:sel.value,reason:rs.value})}),'Решение сохранено');if(r)loadDetail(x.attempt.id)}},'Утвердить')))}
async function renderGroupsBox(){const box=$('grpbox');if(!box)return;box.innerHTML='';const m=el('p',{class:'vmsg'});box.appendChild(el('h2',null,'Мои группы'));
 try{const gs=(await api('/api/staff/groups')).filter(g=>g.mine);
  gs.forEach(g=>{const lg=el('input',{placeholder:'логин слушателя',style:'width:150px'});
   box.appendChild(el('div',{class:'sub'},el('b',null,g.name+(g.archived?' (архив)':'')),el('span',{class:'note'},' инструкторы: '+g.staff.join(', ')),
    el('ul',{class:'mem'},g.members.map(u=>el('li',null,(u.full_name||u.username)+' ('+u.username+')'+(u.student_code?' · '+u.student_code:''),el('button',{class:'lnk',onclick:async()=>{if(await act(m,()=>api('/api/staff/groups/'+g.id+'/members',{method:'POST',body:JSON.stringify({username:u.username,remove:true})}),'Убран из группы'))renderGroupsBox()}},' убрать')))),
    el('div',{class:'arow'},lg,el('button',{class:'k mini',onclick:async()=>{if(await act(m,()=>api('/api/staff/groups/'+g.id+'/members',{method:'POST',body:JSON.stringify({username:lg.value})}),'Добавлен'))renderGroupsBox()}},'Добавить в группу'))))});
  const nm=el('input',{placeholder:'Название новой группы'});box.appendChild(el('div',{class:'arow'},nm,el('button',{class:'k mini',onclick:async()=>{if(await act(m,()=>api('/api/staff/groups',{method:'POST',body:JSON.stringify({name:nm.value})}),'Группа создана'))renderGroupsBox()}},'Создать группу')))}
 catch(e){msg(m,e.message,1)}box.appendChild(m)}
async function renderAssignBox(){const box=$('asgbox');if(!box)return;box.innerHTML='';const m=el('p',{class:'vmsg'});box.appendChild(el('h2',null,'Назначения'));
 try{const gs=(await api('/api/staff/groups')).filter(g=>g.mine);const list=await api('/api/staff/assignments');
  const who=el('select',null,gs.map(g=>el('option',{value:'g'+g.id},'Группа: '+g.name)),gs.flatMap(g=>g.members.map(u=>el('option',{value:'u'+u.id},'Слушатель: '+(u.full_name||u.username)))));
  const kind=el('select',null,el('option',{value:'training'},'Тренировка'),el('option',{value:'exam'},'Практический экзамен'));const sc=el('select'),va=el('select'),mo=el('select',null,['Обучение','Свободная практика'].map(x=>el('option',{value:x},x)));
  const note=el('input',{placeholder:'Комментарий'}),due=el('input',{type:'date'});scenOptions(sc);varOptions(va,sc.value,true);sc.onchange=()=>varOptions(va,sc.value,true);
  const tr=el('span',{class:'arow'},sc,va,mo);kind.onchange=()=>{tr.hidden=kind.value==='exam'};
  box.appendChild(el('div',{class:'frm'},who,kind,tr,note,el('label',{class:'inl'},'срок ',due),el('button',{class:'k mini',onclick:async()=>{const w=who.value;const b={kind:kind.value,scenario_id:sc.value,variant:va.value==='random'?null:va.value,mode:mo.value,note:note.value,due:due.value||null};
   if(w[0]==='g')b.group_id=+w.slice(1);else b.user_id=+w.slice(1);if(await act(m,()=>api('/api/staff/assignments',{method:'POST',body:JSON.stringify(b)}),'Назначено'))renderAssignBox()}},'Назначить')));
  box.appendChild(m);
  box.appendChild(tbl(['Кому','Что','Срок','',''],list.map(a=>[a.group_name?'гр. '+a.group_name:a.user_name,(a.kind==='exam'?'Экзамен':a.scenario_id+(a.variant?' · '+a.variant:'')+' · '+a.mode)+(a.note?' · '+a.note:''),a.due||'—',a.active?'активно':'закрыто',
   a.active?el('button',{class:'lnk',onclick:async()=>{if(await act(m,()=>api('/api/staff/assignments/'+a.id+'/close',{method:'POST'}),'Закрыто'))renderAssignBox()}},'закрыть'):''])))}
 catch(e){msg(m,e.message,1);box.appendChild(m)}}

/* ---------- «Проверка записей» экзаменатора (ТЗ USR03, A18) ---------- */
function viewReview(v){const f=el('select',null,[['pending','Ждут решения (экзамены и техн. прерывания)'],['review','Требует проверки (речь)'],['exam','Все экзамены'],['all','Все попытки']].map(([k,n])=>el('option',{value:k},n)));
 const g=el('select',null,el('option',{value:''},'все группы'));const list=el('div'),m=el('p',{class:'vmsg'});
 api('/api/staff/groups').then(gs=>gs.forEach(x=>g.appendChild(el('option',{value:x.id},x.name)))).catch(()=>{});
 const load=async()=>{list.innerHTML='';try{const r=await api('/api/review/list?filter='+f.value+(g.value?'&group_id='+g.value:''));
  if(!r.length){list.appendChild(el('p',{class:'note'},'Записей нет.'));return}
  list.appendChild(tbl(['№','Слушатель','Группа','Сценарий','Режим','Завершена','Итог','Машина','Решение',''],r.map(a=>[a.id,a.user,a.group||'—',a.scenario_id+(a.variant?' · '+a.variant:''),a.mode+(a.exam_id?' · экз. №'+a.exam_id+'/'+(a.exam_pos+1):''),fmtT(a.finished_at),
   a.total!=null?a.total:'—',a.status==='tech'?'техн. прерывание':(VERD[a.machine]||'—')+(a.review_points?' · на проверке '+a.review_points:''),a.decision?a.decision.title+' (в.'+a.decision.version+')':'—',
   el('button',{class:'k mini',onclick:()=>loadDetail(a.id)},a.own?'Открыть (своя)':'Проверить')])))}catch(e){msg(m,e.message,1)}};
 f.onchange=load;g.onchange=load;
 v.append(el('div',{class:'vhead'},el('h1',null,'Проверка записей'),el('p',{class:'note'},'Машинный расчёт, аудио, транскрипт и действия. Исправления и решения сохраняются с вашим ФИО, временем и причиной; удалить событие из доказательств нельзя (ТЗ SEC05).')),
  el('div',{class:'card'},el('div',{class:'arow'},f,g,el('button',{class:'k mini',onclick:load},'Обновить')),m,list),el('div',{id:'det'}),auditCard());load()}
function auditCard(){const box=el('div',{class:'card'},el('h2',null,'Журнал изменений (ТЗ SEC05)'));const out=el('div');
 box.appendChild(el('button',{class:'k mini',onclick:async()=>{out.innerHTML='';try{const r=await api('/api/audit?limit=300');out.appendChild(tbl(['Время','Кто','Действие','Объект','Подробности'],r.map(a=>[fmtT(a.ts),a.actor,a.action,a.target,JSON.stringify(a.details).slice(0,300)])))}catch(e){out.textContent=e.message}}},'Показать последние 300 записей'));box.appendChild(out);return box}

/* ---------- «Отчёты»: групповой отчёт и CSV (ТЗ INS03, REP04) ---------- */
function viewReports(v){const g=el('select'),mo=el('select',null,[['all','все попытки'],['exam','только экзамен'],['training','только тренировки']].map(([k,n])=>el('option',{value:k},n))),out=el('div'),m=el('p',{class:'vmsg'});
 api('/api/staff/groups').then(gs=>{gs.filter(x=>x.mine||has('examiner')).forEach(x=>g.appendChild(el('option',{value:x.id},x.name)));if(g.value)load()}).catch(e=>msg(m,e.message,1));
 const load=async()=>{out.innerHTML='';try{out.appendChild(reportView(await api('/api/staff/report?group_id='+g.value+'&mode='+mo.value)))}catch(e){msg(m,e.message,1)}};g.onchange=load;mo.onchange=load;
 v.append(el('div',{class:'vhead'},el('h1',null,'Отчёты')),el('div',{class:'card'},el('div',{class:'arow'},g,mo,el('button',{class:'k mini',onclick:load},'Показать'),el('button',{class:'k mini',onclick:()=>dl('/api/staff/report.csv?group_id='+g.value+'&mode='+mo.value,m)},'Скачать CSV группы')),m),out)}
function bars(rows,max,unit,cls){return el('div',{class:'bars '+(cls||'')},rows.map(r=>el('div',{class:'bar1'},el('span',{class:'bl'},r[0]),el('span',{class:'bt'},el('i',{style:'width:'+(max?Math.round(100*r[1]/max):0)+'%'})),el('span',{class:'bv'},r[1]+(unit||'')))))}
function reportView(r){const w=el('div');const dmax=Math.max(1,...r.distribution.map(d=>d.n));
 w.append(el('div',{class:'two'},
  el('div',{class:'card'},el('h2',null,'Распределение итогов (из 100)'),el('p',{class:'note'},r.group.name+' · слушателей '+r.members+' · попыток с итогом '+r.attempts),bars(r.distribution.map(d=>[d.label,d.n]),dmax),
   el('p',null,'Заключения: '+Object.entries(r.verdicts).map(([k,n])=>(VERD[k]||(k==='tech'?'техн. прерывание':k))+' — '+n).join(' · ')||'нет')),
  el('div',{class:'card'},el('h2',null,'Ошибки по темам (потеряно баллов, %)'),r.topics.length?bars(r.topics.map(t=>[t.group,t.pct]),100,'%','warn'):el('p',{class:'note'},'Нет данных'))),
  el('div',{class:'two'},el('div',{class:'card'},el('h2',null,'Часто нарушаемые процедуры'),tbl(['Сценарий','Критерий','Сколько раз','Попыток'],r.violations.map(v=>[v.scenario,v.title,v.n,v.of]))),
   el('div',{class:'card'},el('h2',null,'Критические ошибки'),r.critical.length?tbl(['Ошибка','Сколько раз'],r.critical.map(c=>[c.title,c.n])):el('p',{class:'note'},'Не было'),
    el('h2',null,'По сценариям'),tbl(['Сценарий','Попыток','Средний итог','Зачтено'],r.scenarios.map(s=>[s.id,s.n,s.avg==null?'—':s.avg,s.pass])))),
  el('div',{class:'card'},el('h2',null,'По слушателям'),tbl(['Слушатель','Попыток','Средний','Лучший','Последнее заключение','Экзаменов'],r.students.map(s=>[s.name,s.n,s.avg==null?'—':s.avg,s.best==null?'—':s.best,VERD[s.last]||s.last||'—',s.exams]))),
  el('p',{class:'note'},r.note));return w}

/* ---------- «Настройки» администратора (ТЗ USR04, SEC05, SEC07) ---------- */
async function viewAdmin(v){v.appendChild(el('div',{class:'vhead'},el('h1',null,'Настройки'),el('p',{class:'note'},'Администратор управляет учётными записями, группами, параметрами и резервными копиями. Право администратора не даёт права утверждать оценку (ТЗ USR04). Все изменения пишутся в журнал.')));
 const users=el('div',{class:'card'}),groups=el('div',{class:'card'}),sets=el('div',{class:'card'}),bk=el('div',{class:'card'});v.append(users,el('div',{class:'two'},groups,sets),bk,auditCard());
 let G=[];const loadG=async()=>{G=await api('/api/staff/groups')};
 const rUsers=async()=>{users.innerHTML='';const m=el('p',{class:'vmsg'});users.appendChild(el('h2',null,'Учётные записи'));
  try{await loadG();const list=await api('/api/admin/users');
   const gsel=(val)=>el('select',null,el('option',{value:''},'без группы'),G.map(g=>el('option',{value:g.id,selected:g.id===val||null},g.name)));
   const rbox=(rs)=>el('span',{class:'roles'},Object.keys(ROLE_RU).map(r=>el('label',{class:'inl'},el('input',{type:'checkbox',value:r,checked:rs.includes(r)||null}),' '+ROLE_RU[r])));
   const nu={u:el('input',{placeholder:'логин'}),f:el('input',{placeholder:'ФИО'}),p:el('input',{placeholder:'временный пароль'}),c:el('input',{placeholder:'учебный ID',style:'width:100px'}),r:rbox(['listener']),g:gsel(null)};
   users.appendChild(el('div',{class:'arow'},nu.u,nu.f,nu.p,nu.c,nu.g,nu.r,el('button',{class:'k mini',onclick:async()=>{const roles_=[...nu.r.querySelectorAll('input:checked')].map(i=>i.value);
    if(await act(m,()=>api('/api/admin/users',{method:'POST',body:JSON.stringify({username:nu.u.value,full_name:nu.f.value,password:nu.p.value,student_code:nu.c.value,roles:roles_,group_id:+nu.g.value||null})}),'Создано. При первом входе пользователь сменит пароль.'))rUsers()}},'Создать')));
   users.appendChild(m);
   users.appendChild(tbl(['Логин','ФИО','Учебный ID','Роли','Группа','Активна','Последний вход','Новый пароль',''],list.map(u=>{const f=el('input',{value:u.full_name}),c=el('input',{value:u.student_code,style:'width:90px'}),r=rbox(u.roles),g=gsel(u.group_id),a=el('input',{type:'checkbox',checked:u.active||null}),p=el('input',{placeholder:'сбросить на…',style:'width:110px'});
    return[u.username,f,c,r,g,a,fmtT(u.last_seen),p,el('button',{class:'k mini',onclick:async()=>{const b={full_name:f.value,student_code:c.value,roles:[...r.querySelectorAll('input:checked')].map(i=>i.value),active:a.checked};
     if(g.value)b.group_id=+g.value;else b.clear_group=true;if(p.value)b.password=p.value;if(await act(m,()=>api('/api/admin/users/'+u.id,{method:'PATCH',body:JSON.stringify(b)}),'Сохранено: '+u.username))rUsers()}},'Сохранить')]}),'adm'))}
  catch(e){msg(m,e.message,1);users.appendChild(m)}};
 const rGroups=async()=>{groups.innerHTML='';const m=el('p',{class:'vmsg'});groups.appendChild(el('h2',null,'Группы и инструкторы'));
  try{await loadG();const us=await api('/api/admin/users');const ins=us.filter(u=>u.roles.includes('instructor'));
   G.forEach(g=>{const n=el('input',{value:g.name}),ar=el('input',{type:'checkbox',checked:!!g.archived||null});const sb=el('span',{class:'roles'},ins.map(u=>el('label',{class:'inl'},el('input',{type:'checkbox',value:u.id,checked:g.staff.includes(u.full_name||u.username)||null}),' '+(u.full_name||u.username))));
    groups.appendChild(el('div',{class:'sub'},el('div',{class:'arow'},n,el('label',{class:'inl'},ar,' архив'),el('span',{class:'note'},'слушателей: '+g.members.length)),el('div',null,el('span',{class:'note'},'Инструкторы: '),sb),
     el('button',{class:'k mini',onclick:async()=>{if(await act(m,()=>api('/api/admin/groups/'+g.id,{method:'PATCH',body:JSON.stringify({name:n.value,archived:ar.checked,staff:[...sb.querySelectorAll('input:checked')].map(i=>+i.value)})}),'Группа сохранена'))rGroups()}},'Сохранить')))});
   const nn=el('input',{placeholder:'Новая группа'});groups.appendChild(el('div',{class:'arow'},nn,el('button',{class:'k mini',onclick:async()=>{if(await act(m,()=>api('/api/staff/groups',{method:'POST',body:JSON.stringify({name:nn.value})}),'Создана'))rGroups()}},'Создать')))}
  catch(e){msg(m,e.message,1)}groups.appendChild(m)};
 const rSets=async()=>{sets.innerHTML='';const m=el('p',{class:'vmsg'});sets.appendChild(el('h2',null,'Параметры'));
  try{const s=await api('/api/admin/settings');const F={};const yn=k=>F[k]=el('select',null,el('option',{value:'1',selected:s[k]==='1'||null},'да'),el('option',{value:'0',selected:s[k]==='0'||null},'нет'));
   const num=k=>F[k]=el('input',{type:'number',value:s[k],style:'width:80px'});const txt=k=>F[k]=el('input',{value:s[k]});
   F.listener_feedback=el('select',null,el('option',{value:'full',selected:s.listener_feedback==='full'||null},'полный разбор'),el('option',{value:'summary',selected:s.listener_feedback==='summary'||null},'только итог экзамена'));
   const rows=[['Самостоятельная регистрация слушателей',yn('allow_register')],['Экзамен только по назначению инструктора (ТЗ EX01)',yn('exam_requires_assignment')],['Слушатель видит по экзамену',F.listener_feedback],
    ['Сеанс без активности, часов (SEC01)',num('session_hours')],['Часовой пояс протокола: смещение от UTC, ч',num('tz_offset')],['Название пояса',txt('tz_name')],['Бренд в протоколе',txt('brand')],
    ['Хранить аудио, дней (SEC07)',num('retention_audio_days')],['Хранить протоколы, дней',num('retention_protocol_days')],['Хранить технические журналы, дней',num('retention_logs_days')]];
   sets.appendChild(el('table',{class:'tb'},rows.map(r=>el('tr',null,el('td',null,r[0]),el('td',null,r[1])))));
   sets.appendChild(el('button',{class:'k mini',onclick:async()=>{const b={};for(const k in F)b[k]=F[k].value;await act(m,()=>api('/api/admin/settings',{method:'PUT',body:JSON.stringify(b)}),'Параметры сохранены')}},'Сохранить параметры'));
   sets.appendChild(el('p',{class:'note'},'Сроки хранения протоколов и журналов пока только записываются в настройки; удаляется автоматически по кнопке ниже только аудио.'))}
  catch(e){msg(m,e.message,1)}sets.appendChild(m)};
 const rBk=async()=>{bk.innerHTML='';const m=el('p',{class:'vmsg'});bk.appendChild(el('h2',null,'Резервные копии и сроки хранения'));const out=el('div');
  const list=async()=>{out.innerHTML='';try{const r=await api('/api/admin/backups');out.appendChild(r.length?tbl(['Файл (папка backups)','Размер','Целостность'],r.map(b=>[b.name,Math.round(b.bytes/1024)+' КБ',b.intact===true?'✔ совпадает':b.intact===false?'✘ ФАЙЛ ПОВРЕЖДЁН':'нет контрольной суммы'])):el('p',{class:'note'},'Копий ещё нет.'))}catch(e){msg(m,e.message,1)}};
  bk.append(el('div',{class:'arow'},el('button',{class:'k mini',onclick:async()=>{if(await act(m,()=>api('/api/admin/backup',{method:'POST'}),'Копия создана'))list()}},'Создать резервную копию базы'),
   el('button',{class:'k mini',onclick:async()=>{const r=await act(m,()=>api('/api/admin/retention'));if(r)msg(m,'Аудио старше '+r.days+' дн.: к удалению '+r.to_delete+', защищено как доказательства действующей проверки: '+r.protected)}},'Проверить сроки хранения аудио'),
   el('button',{class:'k mini danger',onclick:async()=>{const r=await act(m,()=>api('/api/admin/retention/apply',{method:'POST'}));if(r)msg(m,'Удалено файлов аудио: '+r.deleted+' (защищено: '+r.protected+'). Тексты распознавания и журнал сохранены.')}},'Удалить аудио старше срока')),m,out);list()};
 rUsers();rGroups();rSets();rBk()}

/* ---------- пересобираем список вкладок после входа; метка версии ---------- */
const _renderAuth14=renderAuth;renderAuth=function(hist){_renderAuth14(hist);renderTabs();renderMine()};
{const vh=document.querySelector('#auth h2');if(vh)vh.textContent='Вход · версия 14 · роли';}
renderTabs();

