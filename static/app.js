const $=id=>document.getElementById(id);
const R=[['VHF04','Питание, громкость, канал → журнал'],['VHF05','PTT: удерживать для передачи'],['VHF07','HIGH 25 Вт / LOW 0,5 Вт'],['VHF10','Канал 16; на 70 голос запрещён'],['VHF11','Двойное наблюдение и сканирование'],['DSC04','DISTRESS: крышка + 3 с удержания'],['DSC04a','Distress без GNSS не блокируется'],['DSC08','Потеря GNSS, ручной ввод'],['PROC01','После DSC distress — голос на 16'],['PROC03','Отмена ложного distress'],['DSC07','Журнал вызовов'],['UI02','Бренд на панели, метка «Учебный»']];
const done={};$('rules').innerHTML=R.map(r=>`<li id="r-${r[0]}"><b>${r[0]}</b>${r[1]}</li>`).join('');
const mark=id=>{if(!done[id]){done[id]=1;$('r-'+id).classList.add('done')}};mark('UI02');
const CH={6:'SAR, связь с судами/ЛА',13:'Безопасность, мостик–мостик',16:'Бедствие, срочность, вызов',70:'Только DSC · голос запрещён',12:'Порт (оп. службы)',9:'Вызов/рабочий',14:'Порт (оп. службы)',67:'Рабочий (безопасность)',72:'Межсудовой'};
const S={on:0,ch:16,hi:1,gnss:1,tx:0,dw:0,scan:0,menu:null,cur:0,leaf:null,dist:0,flap:0,mode:'Обучение',seq:0,calls:[],pos:'43°14.5′N 076°57.0′E',basePos:'43°14.5′N 076°57.0′E',busy:0};
const MENU=[
['Вызов DSC',[['Индивидуальный','dsc','Адресат MMSI → категория routine → рабочий канал → отправка. DSC02, DSC03, S02.'],['Групповой','dsc','Групповой вызов по групповому MMSI. DSC03.'],['Всем судам','dsc','Категории safety / urgency для всех станций. DSC03, PROC05.'],['Срочность (PAN PAN)','dsc','Urgency announcement на 70 с указанием рабочего канала, затем голос. S05.'],['Безопасность (SECURITE)','dsc','Safety на 70, затем голос на рабочем канале. S06.'],['Запрос позиции','dsc','Запрос местоположения у другой станции. DSC09.'],['Тест-вызов','test','Проверка без отправки distress. S12, DSC09.']]],
['Бедствие',[['Distress: характер + позиция','info','Выбор характера бедствия, позиция и UTC, затем защищённая отправка. DSC04.'],['Undesignated distress','und','Быстрая отправка без заполнения всех полей. DSC04a.'],['Отмена своего distress','cancel','Остановка повторов, self-cancel, затем голосовая отмена. PROC03, S07.']]],
['Журналы',[['Принятые вызовы','log','Список принятых DSC и непрочитанные. DSC07.'],['Отправленные вызовы','log','Список отправленных DSC. DSC07.'],['Повтор принятой речи','info','Последние принятые голосовые сообщения (проектная функция). VHF12.']]],
['Адресная книга',[['Список станций','info','Создание, просмотр, выбор MMSI. DSC07.'],['Новая запись','info','Проверка формата MMSI: MID 436 + 6 цифр. DSC02, DSC11.']]],
['Радио',[['Мощность HI/LO','pwr','25 Вт / 0,5 Вт (проект). VHF07.'],['Двойное наблюдение','dw','16 + выбранный канал. VHF11.'],['Сканирование','scan','Каналы в памяти, приоритет 16. VHF11.'],['Дежурный приём 70','info','Работает независимо от голосового канала. VHF10a.']]],
['Судовые данные',[['Позиция и UTC','posm','Ручной ввод при потере GNSS. DSC02, DSC08.'],['MMSI и позывной','info','Только чтение во время экзамена. DSC01.'],['Источник GNSS','gn','Авто / вручную, возраст данных. DSC08.']]],
['Экран и звук',[['Яркость и контраст','info','Регулятор DIM на панели.'],['Громкость и SQL','info','Регуляторы VOL и SQL на панели. VHF06.'],['Оповещения','info','Допустимые настройки, обязательные не отключаются. DSC10.']]],
['Проверки',[['Самопроверка','test','Безопасная проверка станции. S12.'],['Сведения об аппарате','info','Версия профиля, бренд, сборка. VHF01.']]]];
const utc=()=>new Date().toISOString().slice(11,19)+' UTC';
function snap(){return{on:S.on?1:0,ch:S.ch,gnss:S.gnss?1:0,dw:S.dw?1:0,scan:S.scan?1:0,dist:S.dist?1:0}}
function send(t,code,data){if(!A.attempt)return;api('/api/attempts/'+A.attempt+'/events',{method:'POST',body:JSON.stringify({text:t,channel:S.ch,client_ts:new Date().toISOString(),code:code||null,data:Object.assign({st:snap()},data||{})})}).then(r=>{if(r&&'hint' in r)showHint(r.hint)}).catch(()=>{})}
function log(t,code,data){send(t,code,data);S.seq++;const d=document.createElement('div');d.textContent=String(S.seq).padStart(3,'0')+' '+utc().slice(0,8)+' '+t;$('log').prepend(d)}
function hint(t){$('hint').textContent=S.mode==='Обучение'?'Подсказка: '+t:''}
function draw(){const L=$('lcd');L.className='lcd'+(S.on?'':' off');L.style.opacity=S.on?$('dim').value/10:1;
if(!S.on){L.innerHTML='';return}
let h='';const st=S.dist?'<span class="alert">DISTRESS · '+(S.dist<2?'отправлен':'повтор')+'</span>':S.tx?'<span class="bar">TX</span>':'<span class="bar">RX</span>';
h+=`<div class="row"><span>${st} ${S.hi?'HI 25W':'LO 0.5W'}</span><span>${S.gnss?'GNSS ОК':'<span class="alert">NO GNSS</span>'}</span></div>`;
if(S.menu&&S.leaf){h+=`<div class="bar">${S.leaf[0]}</div><div style="margin-top:6px;font-size:20px">${S.leaf[2]}</div><div class="bar" style="margin-top:6px">BACK — назад</div>`}
else if(S.menu){const m=S.menu.list;h+=`<div class="bar">${S.menu.title}</div><ul>`+m.map((x,i)=>`<li class="${i===S.cur?'sel':''}" data-i="${i}">${x[0]}</li>`).join('')+'</ul>'}
else{const n=String(S.ch).padStart(2,'0');h+=`<div class="big">${n}</div><div>${CH[S.ch]||'Рабочий канал (план Appx 18)'}</div><div>${S.dw?'DW 16+'+n+' ':''}${S.scan?'SCAN ':''}${S.busy?'BUSY':''}</div><div class="row"><span>${S.pos}</span><span>${utc()}</span></div>`;
if(S.dist)h+='<div class="alert">Далее: голос MAYDAY на канале 16</div>'}
h+='<div class="sim">Учебный симулятор · MARINE BOLASHAK</div>';L.innerHTML=h;
L.querySelectorAll('li').forEach(li=>li.onclick=()=>{S.cur=+li.dataset.i;ent()})}
function setCh(n){if(!S.on)return;S.ch=((n-1+89)%89)+1;S.scan=0;log('Канал '+S.ch,'channel',{ch:S.ch});mark('VHF04');if(S.ch===70)hint('канал 70 только для DSC, голос запрещён.');else hint('16 — быстрый доступ (кнопка 16).');draw()}
function pw(){S.on=!S.on;$('pwr').setAttribute('aria-pressed',S.on);log(S.on?'Питание ВКЛ, загрузка':'Питание ВЫКЛ (журнал сохранён)','power',{on:S.on?1:0});mark('VHF04');if(!S.on){S.menu=null;S.leaf=null}hint(S.on?'выберите канал 16 и удерживайте PTT.':'включите станцию кнопкой PWR.');draw()}
function toggle(id,key,txt,rule){if(!S.on)return;S[key]=!S[key];$(id).setAttribute('aria-pressed',!!S[key]);if(key==='dw'&&S.dw)S.scan=0;if(key==='scan'&&S.scan){S.dw=0;$('dw').setAttribute('aria-pressed',false)}log(txt+(S[key]?' ВКЛ':' ВЫКЛ'),key,{on:S[key]?1:0});mark(rule);draw()}
function hl(){if(!S.on)return;S.hi=!S.hi;$('hl').setAttribute('aria-pressed',!S.hi);log('Мощность '+(S.hi?'HIGH 25 Вт':'LOW 0,5 Вт'));mark('VHF07');draw()}
function gn(){if(!S.on)return;S.gnss=!S.gnss;$('gnss').setAttribute('aria-pressed',S.gnss);S.pos=S.gnss?S.basePos:'ручной ввод: нет данных';log(S.gnss?'GNSS восстановлен':'GNSS потерян, позиция устарела','gnss',{ok:S.gnss?1:0});mark('DSC08');hint(S.gnss?'GNSS в норме.':'введите позицию вручную (МЕНЮ → Судовые данные) — distress всё равно доступен.');draw()}
function openMenu(){if(!S.on)return;S.menu={title:'МЕНЮ',list:MENU,root:1,parent:null};S.cur=0;S.leaf=null;draw()}
function ent(){if(!S.on||!S.menu)return;const it=S.menu.list[S.cur];if(!it)return;
if(typeof it[1]==='object'){S.menu={title:it[0],list:it[1],parent:S.menu};S.cur=0;draw();return}
const t=it[1];S.leaf=it;
if(t==='dsc'){S.calls.push(it[0]);log('DSC: '+it[0]+' (макет, без отправки)');mark('DSC07')}
if(t==='und')sendDist(1);if(t==='cancel')cancelDist();if(t==='pwr')hl();if(t==='dw')toggle('dw','dw','Двойное наблюдение','VHF11');if(t==='scan')toggle('scan','scan','Сканирование','VHF11');
if(t==='posm'){S.pos=S.basePos+' (ручной)';log('Позиция введена вручную','pos_manual',{});mark('DSC08')}
if(t==='gn')gn();if(t==='test'){log(it[0]+': выполнено, distress не отправлялся')}
if(t==='log'){S.leaf=[it[0],t,it[2]+' Записей: '+S.calls.length+'.'];mark('DSC07')}
draw()}
function back(){if(S.leaf){S.leaf=null}else if(S.menu&&S.menu.parent)S.menu=S.menu.parent;else S.menu=null;draw()}
function nav(d){if(S.menu&&!S.leaf){S.cur=(S.cur+d+S.menu.list.length)%S.menu.list.length;draw()}}
let tx;function ptt(on){if(!S.on)return;if(on){if(S.ch===70){hint('PTT на канале 70 не создаёт голосового сообщения.');log('PTT на CH70 отклонён: голос запрещён','ptt_blocked',{ch:70});mark('VHF10');return}
S.tx=1;$('ptt').classList.add('on');$('ptt').setAttribute('aria-pressed',true);log('TX начат, CH'+S.ch+(S.hi?' 25 Вт':' 0,5 Вт'),'ptt_on',{ch:S.ch});mark('VHF05');if(S.dist&&S.ch===16)mark('PROC01');clearTimeout(tx);tx=setTimeout(()=>ptt(0),60000)}
else if(S.tx){S.tx=0;$('ptt').classList.remove('on');$('ptt').setAttribute('aria-pressed',false);log('TX окончен, приём','ptt_off',{ch:S.ch});clearTimeout(tx)}draw()}
function flap(){S.flap=!S.flap;$('flap').setAttribute('aria-pressed',S.flap);$('flap').textContent='Крышка DISTRESS: '+(S.flap?'открыта':'закрыта');$('dist').disabled=!S.flap;hint(S.flap?'удерживайте красную кнопку 3 секунды.':'крышка закрыта.')}
let dt,t0;function dStart(){if(!S.on||!S.flap)return;t0=Date.now();const p=$('dprog');dt=setInterval(()=>{const k=Math.min(1,(Date.now()-t0)/3000);p.style.width=k*100+'%';if(k>=1){dStop(1);sendDist(0)}},60)}
function dStop(ok){clearInterval(dt);$('dprog').style.width=0;if(dt&&!ok&&t0&&Date.now()-t0<3000&&S.on&&S.flap){log('Удержание <3 с: подготовка отменена, нажатия не суммируются')}t0=0}
function sendDist(und){if(!S.on)return;S.dist=1;log((und?'Undesignated ':'')+'DSC DISTRESS отправлен на CH70'+(S.gnss?'':' (без GNSS)'),'distress_sent',{und:und?1:0,gnss:S.gnss?1:0});mark('DSC04');if(und||!S.gnss)mark('DSC04a');mark('DSC07');hint('теперь канал 16, PTT, MAYDAY ×3, идентификация, позиция, характер бедствия.');setTimeout(()=>{if(S.dist){S.dist=2;log('Автоповтор DISTRESS');draw()}},4000);draw()}
function cancelDist(){if(!S.dist){log('Отмена: активного distress нет');return}S.dist=0;log('Повторы остановлены, self-cancel; далее голосовая отмена на 16','distress_cancel',{own:1});mark('PROC03');hint('передайте голосовую отмену на канале 16 и продолжайте слушать.');draw()}
$('pwr').onclick=pw;$('chu').onclick=()=>setCh(S.ch+1);$('chd').onclick=()=>setCh(S.ch-1);$('c16').onclick=()=>setCh(16);
$('hl').onclick=hl;$('dw').onclick=()=>toggle('dw','dw','Двойное наблюдение','VHF11');$('scan').onclick=()=>toggle('scan','scan','Сканирование','VHF11');$('gnss').onclick=gn;
$('menu').onclick=openMenu;$('up').onclick=()=>nav(-1);$('dn').onclick=()=>nav(1);$('ent').onclick=ent;$('back').onclick=back;
$('call').onclick=()=>{if(S.on){openMenu();log('Открыто меню DSC-вызова')}};
$('ptt').onpointerdown=e=>{e.preventDefault();ptt(1)};$('ptt').onpointerup=()=>ptt(0);$('ptt').onpointerleave=()=>ptt(0);
window.addEventListener('blur',()=>ptt(0));
$('flap').onclick=flap;$('dist').onpointerdown=dStart;$('dist').onpointerup=()=>dStop(0);$('dist').onpointerleave=()=>dStop(0);
['vol','sql','dim'].forEach(i=>$(i).oninput=()=>{if(i==='vol'||i==='sql'){log((i==='vol'?'Громкость ':'SQL ')+$(i).value);mark('VHF04')}draw()});
document.querySelectorAll('.modes button').forEach(b=>b.onclick=()=>{document.querySelectorAll('.modes button').forEach(x=>x.setAttribute('aria-pressed',x===b));S.mode=b.dataset.m;log('Режим: '+S.mode);hint(S.mode==='Обучение'?'подсказки включены.':'')});
let held=0;document.addEventListener('keydown',e=>{if(e.target.tagName==='INPUT')return;if(e.code==='Space'){e.preventDefault();if(!held){held=1;ptt(1)}}else if(e.key==='ArrowRight')setCh(S.ch+1);else if(e.key==='ArrowLeft')setCh(S.ch-1);else if(e.key==='1')setCh(16);else if(e.key==='m')openMenu();else if(e.key==='Enter'&&!(e.target.tagName==='BUTTON'))ent();else if(e.key==='Escape')back();else if(e.key==='ArrowDown'&&S.menu){e.preventDefault();nav(1)}else if(e.key==='ArrowUp'&&S.menu){e.preventDefault();nav(-1)}});
document.addEventListener('keyup',e=>{if(e.code==='Space'){held=0;ptt(0)}});
setInterval(()=>{if(S.on&&!S.menu)draw()},1000);hint('включите станцию кнопкой PWR.');draw();

/* ---- Вход, регистрация, попытки ---- */
const A={token:null,user:null,attempt:null};
try{A.token=localStorage.getItem('mbtoken')}catch(e){}
async function api(path,opts={}){
  const h={'Content-Type':'application/json'};
  if(A.token)h.Authorization='Bearer '+A.token;
  let r;
  try{r=await fetch(path,{...opts,headers:h})}
  catch(e){throw new Error('Нет связи с сервером. Проверьте, что он запущен в терминале.')}
  const d=await r.json().catch(()=>({}));
  if(!r.ok){
    if(typeof d.detail==='string')throw new Error(d.detail);
    if(Array.isArray(d.detail))throw new Error('Проверьте введённые данные');
    throw new Error('Ошибка сервера (код '+r.status+'). Подробности в окне терминала.');
  }
  return d;
}
const authMsg=t=>{$('authmsg').textContent=t};
function resetLog(){$('log').innerHTML='';S.seq=0;Object.keys(done).forEach(k=>{delete done[k];const el=$('r-'+k);if(el)el.classList.remove('done')});mark('UI02')}
async function showAttempt(id){
  if(A.attempt&&id!==A.attempt){authMsg('Сначала завершите текущую попытку');return}
  try{const d=await api('/api/attempts/'+id);resetLog();
    d.events.forEach((e,i)=>{const div=document.createElement('div');div.textContent=String(i+1).padStart(3,'0')+' '+e.ts.slice(11,19)+' '+e.text;$('log').prepend(div)});
    S.seq=d.events.length;authMsg('');
    if(d.result){$('task').hidden=true;showResult(d.result)}else{$('result').hidden=true;if(d.scenario)showTask(d.scenario);else $('task').hidden=true}}
  catch(e){authMsg(e.message)}
}
function renderAuth(hist){
  const on=!!A.user;$('auth-out').hidden=on;$('auth-in').hidden=!on;
  if(!on)return;
  $('who').textContent=A.user.full_name||A.user.username;
  $('att').textContent=A.attempt?'попытка №'+A.attempt+' идёт':'попытка не начата';
  $('start').disabled=!!A.attempt;$('finish').disabled=!A.attempt;$('scn').disabled=!!A.attempt;
  if(hist){const ul=$('hist');ul.innerHTML='';hist.forEach(a=>{const li=document.createElement('li');
    li.style.cursor='pointer';li.title='Показать журнал этой попытки';li.onclick=()=>showAttempt(a.id);li.textContent='№'+a.id+' · '+a.scenario_id+' · '+a.mode+' · '+a.started_at.replace('T',' ').slice(0,16)+' · '+({in_progress:'идёт',finished:'завершена',abandoned:'прервана'}[a.status]||a.status);ul.appendChild(li)})}
}
async function loadMe(showLog){
  try{const d=await api('/api/me');A.user=d.user;A.attempt=d.active_attempt;renderAuth(d.attempts);
    if(showLog){if(A.attempt)showAttempt(A.attempt);else resetLog()}}
  catch(e){A.token=null;A.user=null;A.attempt=null;try{localStorage.removeItem('mbtoken')}catch(x){}renderAuth()}
}
async function authDo(kind){
  try{
    const body={username:$('u').value.trim(),password:$('p').value};
    if(kind==='register')body.full_name=$('fn').value.trim();
    const d=await api('/api/'+kind,{method:'POST',body:JSON.stringify(body)});
    A.token=d.token;try{localStorage.setItem('mbtoken',d.token)}catch(e){}
    $('p').value='';authMsg('');await loadMe(true);
  }catch(e){authMsg(e.message)}
}
const PL={ship_name:'Судно',callsign:'Позывной',mmsi:'MMSI',position_text:'Положение',time_utc:'Время (UTC)',people_on_board:'Людей на борту',incident:'Что случилось'};
function showHint(h){$('t-hint').textContent=h?('Подсказка: '+h):''}
function showTask(sc){
  $('result').hidden=true;$('task').hidden=false;
  $('t-title').textContent=sc.title;$('t-cond').textContent=sc.condition;
  const dl=$('t-par');dl.innerHTML='';
  Object.keys(PL).forEach(k=>{if(sc.parameters&&sc.parameters[k]!==undefined){
    const dt=document.createElement('dt');dt.textContent=PL[k];const dd=document.createElement('dd');dd.textContent=sc.parameters[k];dl.appendChild(dt);dl.appendChild(dd)}});
}
function applyScenario(sc){
  const i=sc.initial_state||{};
  S.on=i.power==='on'?1:0;S.ch=i.channel||16;S.gnss=i.gnss==='ok'?1:0;S.hi=1;S.tx=0;S.dw=0;S.scan=0;S.dist=i.distress_active?2:0;S.flap=0;S.menu=null;S.leaf=null;S.calls=[];
  if(sc.parameters&&sc.parameters.position_display){S.basePos=sc.parameters.position_display;S.pos=S.basePos}
  $('pwr').setAttribute('aria-pressed',!!S.on);$('gnss').setAttribute('aria-pressed',!!S.gnss);
  ['dw','scan','hl'].forEach(x=>$(x).setAttribute('aria-pressed',false));
  $('flap').setAttribute('aria-pressed',false);$('flap').textContent='Крышка DISTRESS: закрыта';$('dist').disabled=true;
  draw();
}
function showResult(r){
  $('result').hidden=false;
  $('res-score').textContent='Баллы за действия на панели: '+r.earned+' из '+r.max_auto;
  $('res-note').textContent='Ещё '+r.voice_max+' баллов из '+r.total_max+' начисляются за речь (информация, фразеология, взаимодействие). Эта часть пока не оценивается: она появится после подключения распознавания речи. '+(r.draft_note||'');
  const ul=$('res-items');ul.innerHTML='';const lab={ok:'✔ верно',partial:'◐ частично',fail:'✘ не выполнено'};
  let grp='';
  r.items.forEach(it=>{
    if(it.group!==grp){grp=it.group;const h=document.createElement('li');h.className='grp';h.textContent=grp;ul.appendChild(h)}
    const li=document.createElement('li');li.className='it '+it.status;
    const b=document.createElement('b');b.textContent=lab[it.status]+' · '+it.earned+'/'+it.points+' · '+it.title;
    const p=document.createElement('span');p.textContent=it.note;li.appendChild(b);li.appendChild(p);ul.appendChild(li)});
  (r.critical||[]).forEach(c=>{const li=document.createElement('li');li.className='it fail';
    const b=document.createElement('b');b.textContent='✘ Критическая ошибка · '+c.title;const p=document.createElement('span');p.textContent=c.note;li.appendChild(b);li.appendChild(p);ul.appendChild(li)});
  if((r.critical||[]).length)$('res-score').textContent+=' · сценарий не засчитывается (критическая ошибка, независимо от баллов)';
}
async function loadScenarios(){
  let list=[{id:'S03',title:'S03 · Собственное бедствие'}];
  try{const d=await api('/api/scenarios');if(Array.isArray(d)&&d.length)list=d}catch(e){}
  const sel=$('scn');sel.innerHTML='';
  list.forEach(s=>{const o=document.createElement('option');o.value=s.id;o.textContent=s.title;sel.appendChild(o)});
}
async function startAttempt(){
  try{const id=$('scn').value||'S03';
    const d=await api('/api/attempts',{method:'POST',body:JSON.stringify({scenario_id:id,mode:S.mode})});
    A.attempt=d.id;resetLog();applyScenario(d.scenario);showTask(d.scenario);showHint(d.hint);
    log('Попытка №'+d.id+' начата, сценарий '+id+', режим «'+S.mode+'»','attempt_start',{});authMsg('');await loadMe()}
  catch(e){authMsg(e.message)}
}
async function finishAttempt(){
  if(!A.attempt)return;
  try{log('Попытка №'+A.attempt+' завершена','attempt_finish',{});const id=A.attempt;
    await new Promise(r=>setTimeout(r,400));
    const d=await api('/api/attempts/'+id+'/finish',{method:'POST'});A.attempt=null;resetLog();authMsg('');
    $('task').hidden=true;if(d.result)showResult(d.result);await loadMe()}
  catch(e){authMsg(e.message)}
}
async function logout(){try{if(A.attempt)await api('/api/attempts/'+A.attempt+'/finish',{method:'POST'})}catch(e){}try{localStorage.removeItem('mbtoken')}catch(e){}location.reload()}
$('login').onclick=()=>authDo('login');$('reg').onclick=()=>authDo('register');
$('again').onclick=()=>{$('result').hidden=true;startAttempt()};$('res-close').onclick=()=>{$('result').hidden=true};
$('start').onclick=startAttempt;$('finish').onclick=finishAttempt;$('logout').onclick=logout;
loadScenarios();
if(A.token)loadMe(true);

const vh=document.querySelector('#auth h2');if(vh)vh.textContent='Курсант · версия 7';
