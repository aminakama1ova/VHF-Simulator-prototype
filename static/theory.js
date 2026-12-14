/* MB-VHF-DSC, версия 16: теоретическая часть.
   Слушатель: «Теоретический экзамен» (правила, допуск, экзамен, тренировочный тест, итог).
   Инструктор: «Теория» (группа, назначение, ход, отчёт INS03) и «Банк вопросов» (просмотр).
   Экзаменатор: «Теория: проверка», «Банк вопросов» (редактор, импорт, экспорт), «Профиль теории».
   Подключается после cabinet151.js. Права проверяет сервер; здесь пункты меню показываются или прячутся. */

const TH={att:null,timer:null,tick:null,left:0,cur:0,tz:{},topics:null,lastSync:0,busy:false,viewKey:0};
const TH_STAT={in_progress:'идёт',finished:'завершена',timeout:'время вышло',tech:'техническое прерывание',abandoned:'прервана'};
const TH_BANK={draft:'черновик',review:'на проверке',approved:'опубликован',archived:'в архиве'};
const TH_DIFF={easy:'лёгкий',medium:'средний',hard:'сложный'};
const TH_EV={focus_lost:'окно потеряло фокус',focus_back:'фокус вернулся',offline:'пропала связь',online:'связь восстановлена',window_hidden:'окно скрыто',window_closed:'окно закрыто',fullscreen_exit:'выход из полноэкранного режима',start:'начало',finish:'завершение',tech:'сообщение о технической проблеме',decision:'решение экзаменатора',answer:'ответ'};
const TH_ACT={resume:'продолжить с сохранённым временем',retake:'новая попытка',grant:'новая попытка'};
const LET='ABCD';
const thStop=()=>{clearInterval(TH.timer);clearInterval(TH.tick);TH.timer=TH.tick=null};
const thActive=()=>!!(TH.att&&TH.att.kind==='exam'&&TH.att.status==='in_progress');
const thName=t=>(TH.topics&&TH.topics[t])||t;

/* ---------- верхние разделы: «Теоретический экзамен» у слушателя ---------- */
{const _tl=tabList;tabList=function(){const t=_tl();if(isListener()){const i=t.findIndex(x=>x[0]==='learn');t.splice(i<0?1:i+1,0,['theory','Теоретический экзамен'])}return t}}
{const _s=showTab;showTab=function(k,sub){
 if(thActive()&&k!=='theory'&&k!=='cab'){{const mm=$('thm');if(mm)msg(mm,'Идёт теоретический экзамен: учебные материалы, тренажёр и справка недоступны до отправки работы.',1)}return}
 if(k!=='theory'){thStop();TH.viewKey++;return _s(k,sub)}
 V.tab=k;clearInterval(V.timer);V.timer=null;V.detail=null;stopReplay();
 document.querySelectorAll('#tabs button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.k===k)));
 document.querySelector('main').hidden=true;$('view').hidden=false;const v=$('view');v.innerHTML='';v.className='view';thStop();TH.viewKey++;viewTheory(v)}}

/* ---------- пункты Кабинета ---------- */
{const _cm=cabMenu;cabMenu=function(){const g=_cm();
 g.forEach(([h,items])=>{
  if(h==='Инструктор'){const i=items.findIndex(x=>x[0]==='assign');items.splice(i<0?items.length:i+1,0,['th_group','Теория'],['bank','Банк вопросов']);}
  if(h==='Экзаменатор'){const i=items.findIndex(x=>x[0]==='review');items.splice(i<0?0:i+1,0,['th_review','Теория: проверка']);
   if(!has('instructor'))items.splice(items.length-1,0,['bank','Банк вопросов']);items.splice(items.length-1,0,['th_profile','Профиль теории'])}});
 return g}}
{const _vc=viewCab;viewCab=function(v,sub){_vc(v,sub);const b=v.querySelector('.cabbody');if(!b)return;
 const m={th_group:thGroup,th_review:thReview,th_profile:thProfile,bank:thBank}[V.cab];if(m){b.innerHTML='';thStop();TH.viewKey++;m(b)}}}
SEARCH.push(['th_group','Теория','теория теоретический экзамен назначить время тест вопросы отчёт группы темы ошибки по темам допуск'],
 ['th_review','Теория: проверка','теория проверка теоретический экзамен ответы ключи техническое прерывание решение пересдача новая попытка протокол'],
 ['th_profile','Профиль теории','профиль теории 30 вопросов 40 минут проходной 24 квоты темы допуск срок попытки практика после теории'],
 ['bank','Банк вопросов','банк вопросов редактор вопрос ответы импорт экспорт csv json дубликаты версии утвердить архив тема 500']);

/* ---------- общие помощники ---------- */
const thBar=(pct,cls)=>el('span',{class:'thbar '+(cls||'')},el('i',{style:'width:'+Math.max(0,Math.min(100,pct||0))+'%'}));
const thFmt=iso=>fmtDT(iso);
async function thPost(path,body,method){return api(path,{method:method||'POST',body:JSON.stringify(body||{})})}
function thConfirm(title,text,okText,fn,danger){const m=el('p',{class:'vmsg'});let close;
 const body=el('div',null,el('p',{class:'thpara'},text),m);
 const foot=el('div',{class:'arow'},el('button',{class:'k mini '+(danger?'danger':''),onclick:async()=>{const r=await fn(m);if(r!==false)close()}},okText),el('button',{class:'k mini',onclick:()=>close()},'Отмена'));
 close=modal(title,body,foot)}

/* ============================================================ СЛУШАТЕЛЬ ============================================================ */
async function viewTheory(v){
 const key=TH.viewKey;const m=el('p',{class:'vmsg'});
 v.append(el('div',{class:'vhead'},el('h1',null,'Теоретический экзамен'),el('p',{class:'note'},'Тест из 4 вариантов ответа, один правильный. Время и ответы сохраняет сервер.')),m);
 let s;try{s=await api('/api/theory/state')}catch(e){msg(m,e.message,1);return}
 if(key!==TH.viewKey)return;
 TH.topics=Object.fromEntries(Object.entries(s.topics).map(([k,x])=>[k,x.name]));
 if(s.active){const a=await api('/api/theory/attempts/'+s.active.id);if(key!==TH.viewKey)return;if(a.status==='in_progress'||a.status==='tech'){return thRun(v,a)}}
 thHome(v,s,m)}

function thHome(v,s,m){
 const p=s.profile,pm=s.permit;
 const rules=el('div',{class:'card thrules'},el('h2',null,'Правила экзамена'),
  el('ul',{class:'thul'},el('li',null,'Вопросов: ',el('b',null,p.n),' · время: ',el('b',null,p.minutes+' мин'),' · для зачёта нужно ',el('b',null,p.pass_score+' и более верных')),
   el('li',null,'Верный ответ — 1 балл, неверный или пропущенный — 0. Штрафов нет.'),
   el('li',null,'Между вопросами можно переходить, отмечать их для возврата и менять ответ до отправки работы. Каждый ответ сразу сохраняется на сервере.'),
   el('li',null,'Таймер идёт на сервере: обновление страницы, выход из полного экрана или смена часов его не сбрасывает. По окончании времени работа отправится сама с последними сохранёнными ответами.'),
   el('li',null,'Во время экзамена учебные материалы, «Справка» и тренажёр недоступны. Ответы и пояснения будут показаны после завершения, если это разрешено центром.'),
   el('li',null,'Если пропала связь, закрылось окно или не работает оборудование — это записывается как техническое событие, а не как нарушение. При невозможности продолжить нажмите «Сообщить о технической проблеме»: решение примет экзаменатор.'),
   el('li',null,'Допуск действует ',el('b',null,p.valid_days+' дн.'),' после зачтённой теории; попыток по профилю: ',el('b',null,p.max_attempts),'.')));
 const vp=s.valid_pass;
 const st=el('div',{class:'card'},el('h2',null,'Ваш допуск'),
  vp?el('p',null,chip('ТЕОРИЯ ЗАЧТЕНА','ok'),' '+vp.score+' из '+(vp.n||p.n)+' · допуск действует до '+thFmt(vp.until)):el('p',null,chip('нет действующего допуска','warn')),
  s.assignments.length?el('div',null,el('h3',null,'Назначения'),tbl(['Что','Время','Статус'],s.assignments.map(a=>['Теоретический экзамен'+(a.note?' · '+a.note:''),(a.starts_at?'с '+thFmt(a.starts_at):'')+(a.ends_at?' до '+thFmt(a.ends_at):'')||'без ограничения по времени',WIN_RU[a.window]||'открыт']))):el('p',{class:'note'},'Назначений нет'+(A.cfg&&A.cfg.exam_requires_assignment==='1'?': экзамен назначает инструктор.':'. Экзамен можно начать самостоятельно.')));
 const go=el('button',{class:'k thgo',disabled:!pm.ok,onclick:()=>thConfirm('Начать теоретический экзамен?','После начала пойдёт время ('+p.minutes+' мин). Остановить его самостоятельно нельзя. Учебные материалы станут недоступны до отправки работы.','Начать экзамен',async mm=>{
   try{const a=await thPost('/api/theory/exams');thRun($('view'),a,true)}catch(e){msg(mm,e.message,1);return false}})},'Начать экзамен');
 const startBox=el('div',{class:'card'},el('h2',null,'Экзамен'),pm.ok?el('p',{class:'note'},'Начать можно сейчас. Осталось попыток: '+(pm.attempts_left??'—')+'.'):el('p',{class:'vmsg bad'},pm.reason),go);
 if(!pm.ok&&pm.active){startBox.appendChild(el('button',{class:'k mini',onclick:async()=>{const a=await api('/api/theory/attempts/'+pm.active);thRun($('view'),a)}},'Продолжить экзамен'))}
 /* тренировочный тест */
 const tsel=el('select',null,el('option',{value:''},'все темы (в пропорции экзамена)'),Object.entries(s.topics).map(([k,x])=>el('option',{value:k},k+' · '+x.name+' ('+x.available+')')));
 const nsel=el('select',null,[5,10,20,30].map(n=>el('option',{value:n,selected:n===10},n+' вопросов')));
 const tm=el('p',{class:'vmsg'});
 const train=el('div',{class:'card'},el('h2',null,'Тренировочный тест'),el('p',{class:'note'},'Не оценивается. Правильный ответ и пояснение с источником показываются сразу после вашего выбора.'),
  el('div',{class:'frm'},el('label',null,'Тема',tsel),el('label',null,'Сколько',nsel),el('button',{class:'k mini',onclick:async()=>{try{const a=await thPost('/api/theory/train',{topic:tsel.value||null,n:+nsel.value});thRun($('view'),a)}catch(e){msg(tm,e.message,1)}}},'Начать тренировку')),tm);
 const hist=el('div',{class:'card'},el('h2',null,'Мои попытки'),s.history.length?tbl(['№','Тип','Начало','Итог','Статус',''],s.history.map(h=>[h.id,h.kind==='exam'?'экзамен':'тренировка',thFmt(h.started_at),
   h.score!=null?(h.score+' из '+h.n+(h.kind==='exam'?(h.passed?' · зачтено':' · не зачтено'):'')):'—',TH_STAT[h.status]||h.status,
   el('span',null,['finished','timeout'].includes(h.status)?el('button',{class:'k mini',onclick:async()=>thShowResult(await api('/api/theory/attempts/'+h.id))},'Открыть'):null,
    h.kind==='exam'&&['finished','timeout'].includes(h.status)?el('button',{class:'k mini',onclick:()=>dl('/api/protocol/theory/'+h.id,m)},'Протокол'):null)])):el('p',{class:'note'},'Попыток ещё не было.'));
 v.append(el('div',{class:'two'},startBox,st),rules,train,hist)}

/* ---------- прохождение ---------- */
function thRun(v,a,fresh){
 thStop();TH.att=a;TH.cur=0;TH.lastSync=Date.now();TH.left=a.left_s;
 if(a.items.length){const first=a.items.findIndex(i=>!i.chosen);TH.cur=fresh||first<0?0:first}
 v.innerHTML='';v.className='view';
 if(a.kind==='exam'&&a.status==='tech'){return thTechWait(v,a)}
 const msgb=el('p',{class:'vmsg',id:'thm'});
 const head=el('div',{class:'thhead'},el('div',null,el('h1',null,a.kind==='exam'?'Теоретический экзамен':'Тренировочный тест'),
  el('p',{class:'note'},a.kind==='exam'?'Попытка №'+a.id+' · '+a.n+' вопросов · зачёт от '+a.pass_score:'Тренировка №'+a.id+(a.topic?' · '+thName(a.topic):'')+' · '+a.n+' вопросов · не оценивается')),
  el('div',{class:'thtimer',id:'thtimer',hidden:a.left_s==null},'--:--'));
 const q=el('div',{class:'card thq',id:'thq'});const side=el('div',{class:'card thside',id:'thside'});
 v.append(head,msgb,el('div',{class:'thgrid'},q,side));
 thDraw();
 if(a.left_s!=null){TH.tick=setInterval(thTick,1000);thTick();TH.timer=setInterval(thSync,20000)}
 if(a.kind==='exam')thWatch()}

function thTick(){if(!TH.att||TH.att.left_s==null)return;const left=Math.max(0,TH.left-Math.round((Date.now()-TH.lastSync)/1000));
 const t=$('thtimer');if(t){t.textContent=mmss(left);t.className='thtimer'+(left<300?' low':'')}
 if(left<=0&&!TH.busy){TH.busy=true;thSync(true)}}
async function thSync(end){if(!TH.att)return;try{const a=await api('/api/theory/attempts/'+TH.att.id);
  if(a.status!=='in_progress'&&a.status!=='tech'){thStop();TH.busy=false;thShowResult(a,true);return}
  if(a.status==='tech'){thStop();TH.busy=false;thRun($('view'),a);return}
  TH.left=a.left_s;TH.lastSync=Date.now();TH.busy=false}catch(e){TH.busy=false;const m=$('thm');if(m)msg(m,'Нет связи с сервером: ответы, уже отправленные, сохранены. Время считает сервер.',1)}}

function thDraw(){const a=TH.att;if(!a)return;const it=a.items[TH.cur];const q=$('thq'),side=$('thside');if(!q||!it)return;q.innerHTML='';side.innerHTML='';
 const train=a.kind==='train';const fb=train&&it.correct;
 q.append(el('div',{class:'thnum'},'Вопрос '+(TH.cur+1)+' из '+a.n,el('span',{class:'thtopic'},thName(it.topic_id)),it.flagged?chip('отмечен','warn'):null),el('h2',{class:'thstem'},it.stem));
 const list=el('div',{class:'thopts',role:'radiogroup','aria-label':'Варианты ответа'});
 it.options.forEach((o,i)=>{const sel=it.chosen===o.id;let cls='thopt'+(sel?' sel':'');
  if(fb){if(o.id===it.correct)cls+=' right';else if(sel)cls+=' wrong'}
  list.appendChild(el('button',{class:cls,role:'radio','aria-checked':String(sel),disabled:fb?true:null,onclick:()=>thChoose(o.id)},el('span',{class:'thl'},LET[i]),el('span',{class:'tht'},o.text)))});
 q.appendChild(list);
 if(fb)q.appendChild(el('div',{class:'thfb '+(it.chosen===it.correct?'ok':'bad')},el('b',null,it.chosen===it.correct?'Верно. ':'Неверно. '),it.explanation||'',it.source_ref?el('div',{class:'note'},'Источник: '+it.source_ref):null));
 const nav=el('div',{class:'thnav'},el('button',{class:'k mini',disabled:TH.cur===0,onclick:()=>{TH.cur--;thDraw()}},'← Назад'),
  a.kind==='exam'?el('button',{class:'k mini '+(it.flagged?'on':''),onclick:thFlag},it.flagged?'Снять отметку':'Отметить для возврата'):null,
  el('button',{class:'k mini',disabled:TH.cur===a.n-1,onclick:()=>{TH.cur++;thDraw()}},'Далее →'),el('span',{class:'thsaved',id:'thsaved'}));
 q.appendChild(nav);
 const done=a.items.filter(i=>i.chosen).length;
 side.append(el('h3',null,'Вопросы'),el('div',{class:'thcells'},a.items.map((x,i)=>el('button',{class:'thcell'+(i===TH.cur?' cur':'')+(x.chosen?' ans':'')+(x.flagged?' flg':''),'aria-label':'Вопрос '+(i+1)+(x.chosen?', есть ответ':', нет ответа')+(x.flagged?', отмечен':''),onclick:()=>{TH.cur=i;thDraw()}},i+1))),
  el('p',{class:'note'},'Отвечено: '+done+' из '+a.n+(a.kind==='exam'?' · отмечено: '+a.items.filter(i=>i.flagged).length:'')),
  el('div',{class:'thleg'},el('span',{class:'ans'},'есть ответ'),el('span',{class:'flg'},'отмечен'),el('span',null,'нет ответа')),
  el('button',{class:'k thfin',onclick:thFinish},a.kind==='exam'?'Отправить работу':'Завершить тренировку'),
  a.kind==='exam'?el('button',{class:'k mini thtech',onclick:thTech},'Сообщить о технической проблеме'):el('button',{class:'k mini',onclick:()=>{thStop();TH.att=null;showTab('theory')}},'Выйти без завершения'))}

async function thChoose(oid){const a=TH.att,it=a.items[TH.cur];const sv=$('thsaved');const prev=it.chosen;it.chosen=oid;thDraw();
 try{const r=await thPost('/api/theory/attempts/'+a.id+'/answer',{pos:it.pos,option_id:oid});
  if(r.left_s!=null){TH.left=r.left_s;TH.lastSync=Date.now()}
  if(a.kind==='train'){it.correct=r.correct;it.explanation=r.explanation;it.source_ref=r.source_ref;thDraw()}
  const s2=$('thsaved');if(s2){s2.textContent='сохранено на сервере ✓';s2.className='thsaved ok'}}
 catch(e){it.chosen=prev;thDraw();if(/уже отправлена|время вышло|прервана/.test(e.message)){thSync();}const s2=$('thsaved');if(s2){s2.textContent='НЕ сохранено: '+e.message+' Повторите выбор.';s2.className='thsaved bad'}}}
async function thFlag(){const a=TH.att,it=a.items[TH.cur];const nv=!it.flagged;it.flagged=nv;thDraw();
 try{await thPost('/api/theory/attempts/'+a.id+'/answer',{pos:it.pos,flagged:nv})}catch(e){it.flagged=!nv;thDraw();msg($('thm'),e.message,1)}}
function thFinish(){const a=TH.att;const un=a.items.filter(i=>!i.chosen).length,fl=a.items.filter(i=>i.flagged).length;
 const text=a.kind==='exam'?('Без ответа: '+un+(fl?', отмечено для возврата: '+fl:'')+'. После отправки изменить ответы нельзя. Пропущенные вопросы считаются неверными (0 баллов).'):'Тренировка будет завершена, итог не оценивается.';
 thConfirm(a.kind==='exam'?'Отправить работу?':'Завершить тренировку?',text,a.kind==='exam'?'Отправить':'Завершить',async mm=>{
  try{const r=await thPost('/api/theory/attempts/'+a.id+'/finish');thStop();thShowResult(r,true)}catch(e){msg(mm,e.message,1);return false}})}
function thTech(){const a=TH.att;const ta=el('textarea',{rows:3,placeholder:'Что случилось: нет связи, не работает экран, оборудование…'});
 thConfirm('Сообщить о технической проблеме','Время экзамена остановится. Продолжить или назначить новую попытку решит экзаменатор; ваши ответы сохранены.','Сообщить',async mm=>{
  try{const r=await thPost('/api/theory/attempts/'+a.id+'/tech',{reason:ta.value});thStop();thRun($('view'),r)}catch(e){msg(mm,e.message,1);return false}});
 const body=document.querySelector('.dlg-b');if(body)body.insertBefore(ta,body.querySelector('.vmsg'))}
function thTechWait(v,a){v.append(el('div',{class:'card thwait'},el('h2',null,'Попытка приостановлена по технической причине'),el('p',null,'Причина: '+(a.tech_reason||'не указана')+'. Время остановлено, ответы сохранены.'),
  el('p',null,'Решение (продолжить или новая попытка) принимает экзаменатор. Эта страница обновляется сама.'),el('button',{class:'k mini',onclick:()=>showTab('theory')},'Обновить')));
 TH.timer=setInterval(async()=>{try{const x=await api('/api/theory/attempts/'+a.id);if(x.status!=='tech'){thStop();x.status==='in_progress'?thRun($('view'),x):showTab('theory')}}catch(e){}},5000)}
/* EX06: события окна фиксируются, нарушением сами по себе не считаются */
function thWatch(){const send=c=>{if(!thActive())return;api('/api/theory/attempts/'+TH.att.id+'/event',{method:'POST',body:JSON.stringify({code:c})}).catch(()=>{})};
 if(TH.wired)return;TH.wired=1;
 window.addEventListener('blur',()=>send('focus_lost'));window.addEventListener('focus',()=>send('focus_back'));
 window.addEventListener('offline',()=>send('offline'));window.addEventListener('online',()=>{send('online');thSync()});
 document.addEventListener('visibilitychange',()=>{if(document.hidden)send('window_hidden')});
 document.addEventListener('fullscreenchange',()=>{if(!document.fullscreenElement)send('fullscreen_exit')});
 window.addEventListener('pagehide',()=>{if(thActive()&&navigator.sendBeacon)try{fetch('/api/theory/attempts/'+TH.att.id+'/event',{method:'POST',keepalive:true,headers:{'Content-Type':'application/json',Authorization:'Bearer '+A.token},body:JSON.stringify({code:'window_closed'})})}catch(e){}})}

/* ---------- итог ---------- */
function thShowResult(a,justDone){thStop();TH.att=null;const v=$('view');v.innerHTML='';v.className='view';V.tab='theory';
 document.querySelector('main').hidden=true;v.hidden=false;
 const r=a.result||{};const exam=a.kind==='exam';const m=el('p',{class:'vmsg'});
 const top=el('div',{class:'card thres '+(exam?(r.passed?'pass':'fail'):'')},
  el('div',{class:'thscore'},(r.score??'—')+' ',el('small',null,'из '+(r.n||a.n))),
  exam?el('div',{class:'thverd'},r.passed?'ЗАЧТЕНО':'НЕ ЗАЧТЕНО',el('span',null,' · для зачёта нужно '+a.pass_score+' и более')):el('div',{class:'thverd neutral'},'Тренировка завершена (не оценивается)'),
  a.status==='timeout'?el('p',{class:'note'},'Время вышло: работа отправлена автоматически с последними сохранёнными ответами.'):null,
  r.unanswered?el('p',{class:'note'},'Без ответа: '+r.unanswered):null);
 const bt=el('div',{class:'card'},el('h2',null,'Результат по темам'),el('table',{class:'tb'},el('tr',null,['Тема','Верно','Из',''].map(h=>el('th',null,h))),
  Object.entries(r.topics||{}).sort().map(([k,x])=>el('tr',null,el('td',null,k+' · '+(a.topics[k]||'')),el('td',null,x.ok),el('td',null,x.n),el('td',null,thBar(x.n?100*x.ok/x.n:0,x.ok===x.n?'':(x.ok/x.n<.6?'bad':'warn')))))));
 const acts=el('div',{class:'arow'},el('button',{class:'k mini',onclick:()=>showTab('theory')},'К разделу «Теоретический экзамен»'),exam?el('button',{class:'k mini',onclick:()=>dl('/api/protocol/theory/'+a.id,m)},'Скачать протокол'):null);
 v.append(el('div',{class:'vhead'},el('h1',null,exam?'Итог теоретического экзамена':'Итог тренировки')),top,bt,acts,m);
 if(r.full){const sec=el('div',{class:'card'},el('h2',null,'Разбор ответов'),el('p',{class:'note'},'Показан центром: правильный ответ, ваш выбор и пояснение с источником.'));
  a.items.forEach((it,i)=>{const ok=it.chosen&&it.chosen===it.correct;
   sec.appendChild(el('div',{class:'threv '+(ok?'ok':'bad')},el('div',{class:'thnum'},(i+1)+'. '+(ok?'верно':(it.chosen?'неверно':'нет ответа'))+' · '+thName(it.topic_id)),el('div',{class:'thstem2'},it.stem),
    it.options.map((o,j)=>el('div',{class:'thro'+(o.id===it.correct?' right':'')+(o.id===it.chosen&&o.id!==it.correct?' wrong':'')},LET[j]+'. '+o.text+(o.id===it.correct?'  ✓ правильный':'')+(o.id===it.chosen?'  ← ваш ответ':''))),
    el('div',{class:'note'},(it.explanation||'')+(it.source_ref?' · Источник: '+it.source_ref:''))))});v.appendChild(sec)}
 else if(exam)v.appendChild(el('div',{class:'card'},el('p',{class:'note'},'Центр разрешил показывать слушателю только итог: ответы и ключи не показываются.')))}

/* «Результаты» слушателя: карточка теории */
{const _vr=viewResults;viewResults=async function(v){await _vr(v);
  const cards=[...v.querySelectorAll('.card')];const c=cards.find(x=>x.querySelector('h2')&&x.querySelector('h2').textContent==='Теоретический экзамен');if(!c)return;
  try{const s=await api('/api/theory/state');c.innerHTML='';c.appendChild(el('h2',null,'Теоретический экзамен'));
   const ex=s.history.filter(h=>h.kind==='exam'&&['finished','timeout','tech'].includes(h.status));
   c.appendChild(s.valid_pass?el('p',null,chip('ЗАЧТЕНО','ok'),' '+s.valid_pass.score+' из '+(s.valid_pass.n||s.profile.n)+' · допуск до '+thFmt(s.valid_pass.until)):el('p',null,chip('нет действующего допуска','warn')));
   if(ex.length)c.appendChild(tbl(['№','Дата','Итог','Статус',''],ex.map(h=>[h.id,thFmt(h.started_at),h.score!=null?h.score+' из '+h.n+(h.passed?' · зачтено':' · не зачтено'):'—',TH_STAT[h.status]||h.status,
     ['finished','timeout'].includes(h.status)?el('span',null,el('button',{class:'k mini',onclick:async()=>thShowResult(await api('/api/theory/attempts/'+h.id))},'Разбор'),el('button',{class:'k mini',onclick:()=>dl('/api/protocol/theory/'+h.id,null)},'Протокол')):''])));
   else c.appendChild(el('p',{class:'note'},'Теоретический экзамен ещё не сдавался.'));
   c.appendChild(el('button',{class:'k mini',onclick:()=>showTab('theory')},'Открыть раздел'))}catch(e){}}}

/* ============================================================ ИНСТРУКТОР: «Теория» ============================================================ */
async function thGroup(v){
 const key=TH.viewKey;const m=el('p',{class:'vmsg'});
 v.append(sectionHead('Теория','Ход теоретического экзамена и итоги ваших групп; назначение экзамена с временем. Ответы слушателей на вопросы до отправки работы не показываются.'),m);
 let gs=[];try{gs=(await api('/api/staff/groups')).filter(g=>g.mine||has('examiner'))}catch(e){msg(m,e.message,1);return}
 if(!gs.length){v.appendChild(el('p',{class:'note'},'Нет доступных групп.'));return}
 const sel=el('select',null,gs.map(g=>el('option',{value:g.id},g.name)));const box=el('div',{class:'cabbody'});
 const asgBtn=el('button',{class:'k mini',onclick:()=>thAssignDlg(+sel.value,gs.find(g=>g.id===+sel.value).name,load)},'Назначить теоретический экзамен');
 v.append(el('div',{class:'toolbar'},el('label',{class:'inl'},'Группа ',sel),asgBtn),box);
 async function load(){if(key!==TH.viewKey)return;let r;try{r=await api('/api/theory/report?group_id='+sel.value)}catch(e){box.innerHTML='';msg(m,e.message,1);return}
  box.innerHTML='';
  box.appendChild(el('div',{class:'tiles'},
   el('div',{class:'tile'},el('span',{class:'tt'},'Слушателей'),el('b',null,r.members.length)),
   el('div',{class:'tile ok'},el('span',{class:'tt'},'Сдали (зачтено)'),el('b',null,r.members.filter(x=>x.last&&x.last.passed).length),el('span',{class:'ts'},r.pass_rate!=null?r.pass_rate+'% от писавших':'пока никто не писал')),
   el('div',{class:'tile'},el('span',{class:'tt'},'Пишут сейчас'),el('b',null,r.members.filter(x=>x.in_progress).length))));
  box.appendChild(el('div',{class:'card'},el('h2',null,'Слушатели'),tbl(['Слушатель','Сейчас','Попыток','Лучший','Последний','Допуск до'],r.members.map(x=>[x.name,
   x.in_progress?(x.in_progress.status==='tech'?chip('тех. прерывание №'+x.in_progress.id,'warn'):el('span',null,chip('пишет','ok'),' '+x.in_progress.answered+' из '+x.in_progress.n+' · осталось '+mmss(x.in_progress.left_s||0))):'—',
   x.attempts,x.best!=null?x.best+' из '+r.n:'—',x.last?(x.last.score+' из '+x.last.n+(x.last.passed?' · зачтено':' · не зачтено')+' · '+thFmt(x.last.ts)):'—',x.valid_until?thFmt(x.valid_until):'—'])),
   el('p',{class:'note'},'Протоколы и разбор ответов — у экзаменатора, в разделе «Теория: проверка». Здесь инструктор видит итоги и ход.')));
  const tp=el('div',{class:'card'},el('h2',null,'Доля верных ответов по темам'),r.topics.some(t=>t.pct!=null)?el('table',{class:'tb'},el('tr',null,['Тема','Ответов','Верных',''].map(h=>el('th',null,h))),
   r.topics.filter(t=>t.n).map(t=>el('tr',null,el('td',null,t.id+' · '+t.name),el('td',null,t.n),el('td',null,t.pct+'%'),el('td',null,thBar(t.pct,t.pct<60?'bad':t.pct<75?'warn':''))))):el('p',{class:'note'},'Пока нет завершённых экзаменов группы.'));
  box.appendChild(tp);
  box.appendChild(el('div',{class:'card'},el('h2',null,'Вопросы, на которых чаще ошибаются'),r.hard.length?tbl(['Вопрос','Тема','Ответов','Верных'],r.hard.map(h=>[h.stem,h.topic,h.n,h.pct+'%'])):el('p',{class:'note'},'Статистика по вопросу показывается, когда набрано не менее '+r.min_n+' ответов. Сложные вопросы автоматически не удаляются: решение принимает экзаменатор.')));
  if(r.scores.length)box.appendChild(el('div',{class:'card'},el('h2',null,'Распределение баллов'),thHist(r.scores,r.n,r.pass_score)));
  if(r.members.some(x=>x.in_progress&&x.in_progress.status==='in_progress')&&key===TH.viewKey)TH.timer=setTimeout(load,5000)}
 sel.onchange=()=>{clearTimeout(TH.timer);load()};load()}
function thHist(scores,n,pass){const bins=[];const step=5;for(let a=0;a<=n;a+=step)bins.push({a,b:Math.min(n,a+step-1),c:0});scores.forEach(s=>{const b=bins.find(x=>s>=x.a&&s<=x.b);if(b)b.c++});const mx=Math.max(1,...bins.map(b=>b.c));
 return el('div',{class:'thhist'},bins.map(b=>el('div',{class:'thcol'+(b.b>=pass?' ok':'')},el('span',{class:'thc'},b.c||''),el('i',{style:'height:'+(b.c?8+70*b.c/mx:2)+'px'}),el('span',{class:'thx'},b.a+'–'+b.b))),el('p',{class:'note'},'Зачёт от '+pass+' (зелёные столбцы).'))}
function thAssignDlg(gid,gname,after){const st=el('input',{type:'datetime-local'}),en=el('input',{type:'datetime-local'}),note=el('input',{type:'text',placeholder:'например: итоговый тест, зал 2',maxlength:100}),m=el('p',{class:'vmsg'});
 const iso=i=>i.value?i.value:null;let close;
 const body=el('div',null,el('p',{class:'note'},'Назначение для группы «'+gname+'». Время — по Астане. Без времени экзамен открыт сразу и без ограничения.'),
  el('div',{class:'form2'},field('Начало',st),field('Окончание',en),field('Примечание',note)),m);
 close=modal('Назначить теоретический экзамен',body,el('div',{class:'arow'},el('button',{class:'k mini',onclick:async()=>{
   const r=await act(m,()=>thPost('/api/staff/assignments',{kind:'theory',group_id:gid,note:note.value,starts_at:iso(st),ends_at:iso(en)}),'Назначено');if(r){close();after&&after()}}},'Назначить'),el('button',{class:'k mini',onclick:()=>close()},'Отмена')))}

/* ============================================================ ЭКЗАМЕНАТОР: проверка ============================================================ */
async function thReview(v){
 const key=TH.viewKey;const m=el('p',{class:'vmsg'});
 v.append(sectionHead('Теория: проверка','Завершённые и прерванные теоретические попытки: ответы, ключи, события, решения по техническим случаям.'),m);
 const f=el('select',null,[['','все'],['tech','техническое прерывание'],['in_progress','идут сейчас'],['finished','завершены'],['timeout','время вышло']].map(([k,n])=>el('option',{value:k},n)));
 const box=el('div',{class:'card'}),det=el('div',{id:'thdet'});v.append(el('div',{class:'toolbar'},el('label',{class:'inl'},'Показать ',f)),box,det);
 const load=async()=>{try{const rows=await api('/api/theory/review'+(f.value?'?status='+f.value:''));box.innerHTML='';
  box.appendChild(rows.length?tbl(['№','Слушатель','Группа','Начало','Статус','Итог',''],rows.map(r=>[r.id,r.user,r.group||'—',thFmt(r.started_at),r.status==='tech'?chip('тех. прерывание','warn'):(TH_STAT[r.status]||r.status),
   r.score!=null?r.score+' из '+r.n+(r.passed?' · зачтено':' · не зачтено'):'—',el('button',{class:'k mini',onclick:()=>thDetail(r.id,det,load)},'Открыть')])):el('p',{class:'note'},'Нет попыток по выбранному условию.'))}catch(e){msg(m,e.message,1)}};
 f.onchange=load;load();if(has('examiner')){}}
async function thDetail(id,box,reload){box.innerHTML='';let d;try{d=await api('/api/theory/review/'+id)}catch(e){box.appendChild(el('p',{class:'vmsg bad'},e.message));return}
 const m=el('p',{class:'vmsg'});
 const c=el('div',{class:'card'},el('div',{class:'toolbar'},el('h2',null,'Попытка №'+d.id+' · '+d.user),el('button',{class:'k mini',onclick:()=>dl('/api/protocol/theory/'+d.id,m)},'Протокол'),el('button',{class:'k mini',onclick:()=>box.innerHTML=''},'Закрыть')),
  el('p',null,TH_STAT[d.status]||d.status,' · начало '+thFmt(d.started_at)+(d.finished_at?' · окончание '+thFmt(d.finished_at):'')+' · итог: '+(d.score!=null?d.score+' из '+d.n+(d.passed?' · зачтено':' · не зачтено'):'—')),
  el('p',{class:'note'},'Профиль теории: версия '+d.profile_ver+' · начальное значение генератора (seed): '+d.seed),
  d.tech_reason?el('p',{class:'vmsg bad'},'Техническая причина: '+d.tech_reason):null);
 if(d.can_decide&&['tech','finished','timeout'].includes(d.status)){
  const act_=el('select',null,d.status==='tech'?el('option',{value:'resume'},'Продолжить попытку (время сохранится)'):null,el('option',{value:'retake'},'Разрешить новую попытку'));
  const why=el('input',{type:'text',placeholder:'Основание решения (обязательно)',maxlength:300,class:'grow'});
  c.appendChild(el('div',{class:'frm thdec'},el('label',null,'Решение',act_),el('label',{class:'grow'},'Основание',why),el('button',{class:'k mini',onclick:async()=>{
    const r=await act(m,()=>thPost('/api/theory/review/'+id+'/decision',{action:act_.value,reason:why.value}),'Решение записано');if(r){thDetail(id,box,reload);reload&&reload()}}},'Записать решение')))}
 c.appendChild(m);box.appendChild(c);
 if(d.decision&&d.decision.length)box.appendChild(el('div',{class:'card'},el('h3',null,'История решений'),tbl(['Когда','Кто','Решение','Основание'],(Array.isArray(d.decision)?d.decision:[d.decision]).map(x=>[thFmt(x.ts),x.by,TH_ACT[x.action]||x.action,x.reason]))));
 if(d.events.length)box.appendChild(el('div',{class:'card'},el('h3',null,'Технические события'),el('p',{class:'note'},'Потеря связи, закрытие окна и смена фокуса записываются, но сами по себе нарушением не считаются.'),
  tbl(['Время','Событие'],d.events.map(e=>[thFmt(e.ts),TH_EV[e.code]||e.code]))));
 if(d.result)box.appendChild(el('div',{class:'card'},el('h3',null,'По темам'),el('table',{class:'tb'},el('tr',null,['Тема','Верно','Из',''].map(h=>el('th',null,h))),
   Object.entries(d.result.topics||{}).sort().map(([k,x])=>el('tr',null,el('td',null,k+' · '+(d.topics[k]||'')),el('td',null,x.ok),el('td',null,x.n),el('td',null,thBar(x.n?100*x.ok/x.n:0)))))));
 const qs=el('div',{class:'card'},el('h3',null,'Вопросы, ответы и ключи'),el('p',{class:'note'},'Зелёным — правильный ответ, рамкой — выбор слушателя. Версия вопроса фиксируется в попытке.'));
 d.items.forEach(it=>qs.appendChild(el('div',{class:'threv '+(it.ok?'ok':'bad')},el('div',{class:'thnum'},it.pos+'. '+it.qid+' v'+it.version+' · '+thName(it.topic_id)+' · '+(it.ok?'верно':(it.answered?'неверно':'нет ответа'))+(it.flagged?' · отмечен':'')),el('div',{class:'thstem2'},it.stem),
  it.options.map((o,j)=>el('div',{class:'thro'+(o.correct?' right':'')+(o.chosen&&!o.correct?' wrong':'')+(o.chosen?' chosen':'')},LET[j]+'. '+o.text+(o.correct?'  ✓':'')+(o.chosen?'  ← ответ слушателя':''))),el('div',{class:'note'},(it.explanation||'')+(it.source_ref?' · '+it.source_ref:'')))));
 box.appendChild(qs);box.scrollIntoView({behavior:'smooth'})}

/* ============================================================ ЭКЗАМЕНАТОР: профиль теории ============================================================ */
async function thProfile(v){
 const m=el('p',{class:'vmsg'});v.append(sectionHead('Профиль теории','Параметры теоретического экзамена. Изменение сохраняется новой версией: она действует для новых попыток, прежние попытки сохраняют профиль, по которому начаты.'),m);
 let d;try{d=await api('/api/theory/profile')}catch(e){msg(m,e.message,1);return}
 const c=d.current;const num=(val,min,max)=>el('input',{type:'number',value:val,min,max});
 const n=num(c.n_questions,1,100),mins=num(c.minutes,5,180),pass=num(c.pass_score,1,100),valid=num(c.valid_days,1,3650),att=num(c.max_attempts,1,20),wait=num(c.retake_wait_hours,0,720);
 const gate=el('input',{type:'checkbox',checked:!!c.practice_requires_theory});const why=el('input',{type:'text',placeholder:'Причина изменения (обязательно)',maxlength:300});
 const q={};const qrow=el('div',{class:'thquotas'},Object.entries(d.topics).map(([k,t])=>{q[k]=num(c.quotas[k]??t.quota,0,50);return el('label',{class:'fld'},el('span',null,k+' · '+t.name),q[k],el('small',null,'цель банка: '+t.target))}));
 const sum=el('p',{class:'note'});const upd=()=>{const s=Object.values(q).reduce((a,x)=>a+(+x.value||0),0);sum.textContent='Сумма квот: '+s+(s===+n.value?' — совпадает с числом вопросов':' — должна равняться числу вопросов ('+n.value+')');sum.className=s===+n.value?'note':'vmsg bad'};
 Object.values(q).forEach(x=>x.oninput=upd);n.oninput=upd;upd();
 const form=el('div',{class:'card'},el('h2',null,'Текущий профиль · версия '+c.version),
  el('div',{class:'form2'},field('Число вопросов в попытке',n,'по умолчанию: 30'),field('Время, минут',mins,'по умолчанию: 40'),field('Проходной балл (верных ответов)',pass,'по умолчанию: 24'),
   field('Срок действия допуска, дней',valid,'после зачтённой теории'),field('Попыток на слушателя',att,'дальше — решение экзаменатора'),field('Пауза между попытками, часов',wait,'0 — без паузы')),
  el('label',{class:'chk'},gate,' Практический экзамен только после зачтённой теории'),
  el('h3',null,'Вопросов в попытке по темам'),qrow,sum,el('div',{class:'form2'},field('Причина изменения',why)),
  el('div',{class:'arow'},el('button',{class:'k mini',onclick:async()=>{
    const quotas=Object.fromEntries(Object.entries(q).map(([k,x])=>[k,+x.value||0]));
    const r=await act(m,()=>thPost('/api/theory/profile',{n_questions:+n.value,minutes:+mins.value,pass_score:+pass.value,quotas,valid_days:+valid.value,max_attempts:+att.value,retake_wait_hours:+wait.value,practice_requires_theory:gate.checked,reason:why.value}),'Новая версия профиля сохранена');
    if(r){v.innerHTML='';thProfile(v)}}},'Сохранить как новую версию')));
 v.appendChild(form);
 v.appendChild(el('div',{class:'card'},el('h3',null,'История профилей'),tbl(['Версия','Когда','Кто','Вопросов','Минут','Зачёт','Допуск','Попыток','Практика после теории','Причина'],d.history.map(h=>[h.version,thFmt(h.created_at),h.author||'система',h.n_questions,h.minutes,h.pass_score,h.valid_days+' дн.',h.max_attempts,h.practice_requires_theory?'да':'нет',h.reason||'—']))))}

/* ============================================================ БАНК ВОПРОСОВ ============================================================ */
async function thBank(v){
 const key=TH.viewKey;const m=el('p',{class:'vmsg'});const edit=has('examiner');
 v.append(sectionHead('Банк вопросов',edit?'Редактор, проверка, публикация, импорт и экспорт. Администратор банк не меняет и не утверждает.':'Просмотр банка и статистика. Менять вопросы может экзаменатор.'),m);
 const stats=el('div',{class:'card'});const bar=el('div',{class:'toolbar'});const list=el('div',{class:'card'});
 const topic=el('select',null,el('option',{value:''},'все темы'),Object.entries(TOPICS_RU).map(([k,n])=>el('option',{value:k},k+' · '+n)));
 const status=el('select',null,el('option',{value:''},'любой статус'),Object.entries(TH_BANK).map(([k,n])=>el('option',{value:k},n)));
 const diff=el('select',null,el('option',{value:''},'любая сложность'),Object.entries(TH_DIFF).map(([k,n])=>el('option',{value:k},n)));
 const qin=el('input',{type:'search',placeholder:'Поиск по тексту или ID',class:'grow'});let page=1;
 bar.append(topic,status,diff,qin);
 if(edit)bar.append(el('button',{class:'k mini',onclick:()=>thQDlg(null,()=>{loadStats();load()})},'Новый вопрос'),el('button',{class:'k mini',onclick:()=>thImportDlg(()=>{loadStats();load()})},'Импорт'),
  el('button',{class:'k mini',onclick:()=>dl('/api/bank/export?fmt=csv',m)},'Экспорт CSV'),el('button',{class:'k mini',onclick:()=>dl('/api/bank/export?fmt=json',m)},'Экспорт JSON'));
 if(edit)bar.append(el('button',{class:'k mini',onclick:thSchemaDlg},'Схема файла'));
 v.append(stats,bar,list);
 async function loadStats(){try{const s=await api('/api/bank/stats');stats.innerHTML='';
  stats.append(el('div',{class:'toolbar'},el('h2',null,'Наполнение банка'),el('span',{class:'note'},'Опубликовано: '+s.published+' из '+s.target+' (цель: не менее 500) · '+Object.entries(s.statuses).map(([k,n])=>(TH_BANK[k]||k)+' '+n).join(' · '))),
   el('div',{class:'thstat'},s.by_topic.map(t=>el('div',{class:'thst '+(t.published>=t.target?'ok':t.published>=t.quota?'warn':'bad')},el('div',{class:'thsh'},el('b',null,t.id),' '+t.name),thBar(100*t.published/t.target,t.published>=t.target?'':'warn'),el('div',{class:'note'},t.published+' / '+t.target+' · в попытке '+t.quota)))),
   el('p',{class:'note'},s.ready?'Для формирования 30 вопросов по квотам вопросов хватает. До полного банка (500) нужно добавить ещё '+Math.max(0,s.target-s.published)+'.':'Внимание: в части тем опубликовано меньше вопросов, чем нужно по квоте профиля: экзамен не сформируется.'));if(!edit){const nn=stats.querySelector('p.note:last-child');if(nn)nn.remove()}}catch(e){msg(m,e.message,1)}}
 async function load(){const qs='?topic='+topic.value+'&status='+status.value+'&difficulty='+diff.value+'&q='+encodeURIComponent(qin.value)+'&page='+page+'&size=25';
  try{const r=await api('/api/bank/questions'+qs);list.innerHTML='';
   list.appendChild(el('p',{class:'note'},'Найдено: '+r.total));
   list.appendChild(r.rows.length?tbl(['ID','Версия','Тема','Сложность','Вопрос','Статус',''],r.rows.map(x=>[x.question_id,'v'+x.version,x.topic_id,TH_DIFF[x.difficulty]||x.difficulty,el('span',{class:'thstemc'},x.stem),chip(TH_BANK[x.status]||x.status,x.status==='approved'?'ok':x.status==='archived'?'mute':'warn'),
    el('button',{class:'k mini',onclick:()=>thQDlg(x.question_id,()=>{loadStats();load()})},edit?'Открыть':'Просмотр')])):el('p',{class:'note'},'Ничего не найдено.'));
   const pages=Math.max(1,Math.ceil(r.total/25));
   list.appendChild(el('div',{class:'arow'},el('button',{class:'k mini',disabled:page<=1,onclick:()=>{page--;load()}},'←'),el('span',{class:'note'},' стр. '+page+' из '+pages+' '),el('button',{class:'k mini',disabled:page>=pages,onclick:()=>{page++;load()}},'→')))}catch(e){msg(m,e.message,1)}}
 let tt;[topic,status,diff].forEach(x=>x.onchange=()=>{page=1;load()});qin.oninput=()=>{clearTimeout(tt);tt=setTimeout(()=>{page=1;load()},300)};
 loadStats();load()}
const TOPICS_RU={T01:'Регламент и правовые основы',T02:'Основы VHF и место в ГМССБ',T03:'Управление и подготовка станции',T04:'Каналы, мощность, simplex и duplex',T05:'DSC, MMSI и обработка вызовов',T06:'Бедствие и действия при приёме distress',T07:'Срочность и сообщения безопасности',T08:'Обычная связь, SMCP и передача данных',T09:'Наблюдение, журнал и типичные ошибки',T10:'Проверки, GNSS и неисправности'};

async function thQDlg(qid,after){
 const edit=has('examiner');let d=null;
 if(qid){try{d=await api('/api/bank/questions/'+qid)}catch(e){alert(e.message);return}}
 const cur=d?d.versions[0]:null;const m=el('p',{class:'vmsg'});
 const topic=el('select',null,Object.entries(TOPICS_RU).map(([k,n])=>el('option',{value:k,selected:cur&&cur.topic_id===k},k+' · '+n)));
 const diff=el('select',null,Object.entries(TH_DIFF).map(([k,n])=>el('option',{value:k,selected:cur&&cur.difficulty===k},n)));
 const lang=el('select',null,[['ru','русский'],['kk','қазақша'],['en','English']].map(([k,n])=>el('option',{value:k,selected:cur&&cur.language===k},n)));
 const stem=el('textarea',{rows:3},cur?cur.stem:'');const comp=el('input',{type:'text',value:cur?cur.competency_id:''}),fam=el('input',{type:'text',value:cur?cur.semantic_family_id:''});
 const ops=[0,1,2,3].map(i=>el('input',{type:'text',value:cur&&cur.options[i]?cur.options[i].text:'',placeholder:'Вариант '+LET[i]}));
 const ci=cur?cur.options.findIndex(o=>o.id===cur.correct_option_id):0;
 const radios=[0,1,2,3].map(i=>el('input',{type:'radio',name:'corr',checked:i===Math.max(0,ci),'aria-label':'Правильный ответ: вариант '+LET[i]}));
 const expl=el('textarea',{rows:2},cur?cur.explanation:''),src=el('input',{type:'text',value:cur?cur.source_ref:''}),chk=el('input',{type:'text',value:cur&&cur.source_check||'',placeholder:'что именно подтверждает источник'});
 const chg=el('input',{type:'text',placeholder:'Что изменилось (нужно для новой версии)',value:''});
 if(!edit)[stem,comp,fam,expl,src,chk,topic,diff,lang,...ops,...radios].forEach(x=>x.disabled=true);
 const opts=el('div',{class:'thoed'},ops.map((o,i)=>el('label',{class:'thor'},radios[i],el('span',{class:'thl'},LET[i]),o)));
 const info=cur?el('p',{class:'note'},'ID '+cur.question_id+' · версия '+cur.version+' · '+(TH_BANK[cur.status]||cur.status)+' · автор: '+(cur.author||'—')+' · проверил: '+(cur.reviewer||'—')+' · использован в попытках: '+d.used_in_attempts+(d.versions.length>1?' · всего версий: '+d.versions.length:'')):el('p',{class:'note'},'ID присвоится автоматически. Новый вопрос сохраняется как черновик.');
 const dup=d&&d.dupes&&d.dupes.length?el('p',{class:'vmsg bad'},'Похожие вопросы: '+d.dupes.map(x=>x.question_id+' ('+Math.round(x.ratio*100)+'%)').join(', ')):null;
 const body=el('div',null,info,dup,el('div',{class:'form2'},field('Тема',topic),field('Сложность',diff),field('Язык',lang),field('Компетенция',comp),field('Семейство (смысловая группа)',fam)),
  field('Текст вопроса',stem),el('p',{class:'note'},'Четыре разных варианта, один правильный (отметьте кружком). Нельзя «всё перечисленное» и ссылки на буквы других вариантов: порядок вариантов перемешивается.'),opts,
  field('Объяснение',expl),el('div',{class:'form2'},field('Нормативный источник',src),field('Что подтверждает источник',chk)),cur&&edit&&['approved','archived'].includes(cur.status)?field('Что изменилось',chg,'опубликованный вопрос при правке получает новую версию'):null,m);
 let close;
 const payload=()=>({question_id:cur?cur.question_id:null,topic_id:topic.value,competency_id:comp.value,semantic_family_id:fam.value,difficulty:diff.value,language:lang.value,stem:stem.value,options:ops.map(o=>o.value),
   correct_index:Math.max(0,radios.findIndex(r=>r.checked)),explanation:expl.value,source_ref:src.value,source_check:chk.value,change_note:chg.value});
 const foot=el('div',{class:'arow'});
 if(edit){foot.appendChild(el('button',{class:'k mini',onclick:async()=>{
   const r=await act(m,()=>cur?thPost('/api/bank/questions/'+cur.question_id,payload(),'PUT'):thPost('/api/bank/questions',payload()),'Сохранено');
   if(r){if(r.dupes&&r.dupes.length)alert('Сохранено как черновик. Внимание: есть похожие вопросы: '+r.dupes.map(x=>x.question_id).join(', '));close();after&&after()}}},cur?'Сохранить':'Создать черновик'));
  if(cur){const flow={draft:[['review','Отправить на проверку']],review:[['approved','Утвердить и опубликовать'],['draft','Вернуть в черновик']],approved:[['archived','В архив']],archived:[['draft','Вернуть в черновик']]};
   (flow[cur.status]||[]).forEach(([to,t])=>foot.appendChild(el('button',{class:'k mini',onclick:async()=>{const r=await act(m,()=>thPost('/api/bank/questions/'+cur.question_id+'/status',{to,version:cur.version}),'Статус изменён');if(r){close();after&&after()}}},t)))}}
 foot.appendChild(el('button',{class:'k mini',onclick:()=>close()},'Закрыть'));
 close=modal(cur?'Вопрос '+cur.question_id:'Новый вопрос',body,foot);
 if(cur&&d.versions.length>1){const h=el('details',{class:'thver'},el('summary',null,'Прежние версии'),d.versions.slice(1).map(x=>el('div',{class:'note'},'v'+x.version+' · '+(TH_BANK[x.status]||x.status)+' · '+(x.change_note||'')+' · '+x.stem)));body.appendChild(h)}}

function thImportDlg(after){const m=el('p',{class:'vmsg'});let text='',fmt='csv';const res=el('div'),file=el('input',{type:'file',accept:'.csv,.json,text/csv,application/json'});
 const go=async dry=>{if(!text){msg(m,'Сначала выберите файл',1);return}
  try{const r=await thPost('/api/bank/import',{format:fmt,text,dry_run:dry});res.innerHTML='';
   res.appendChild(el('p',null,dry?'Проверка: годных строк '+r.valid+', с ошибками '+r.rejected+'.':'Добавлено: '+r.imported+', отклонено: '+r.rejected+'.'));
   if(r.errors.length){res.appendChild(tbl(['Строка','Вопрос','Ошибки'],r.errors.slice(0,50).map(e=>[e.line,e.question_id||'—',e.errors.join('; ')])));
    res.appendChild(el('button',{class:'k mini',onclick:()=>{const csv='﻿строка;вопрос;ошибки\n'+r.errors.map(e=>[e.line,e.question_id,e.errors.join(' | ')].map(x=>'"'+String(x??'').replace(/"/g,'""')+'"').join(';')).join('\n');
     const a=el('a',{href:URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'})),download:'import_errors.csv'});document.body.appendChild(a);a.click();a.remove()}},'Скачать отчёт об ошибках'))}
   if(!dry){after&&after()}msg(m,'')}catch(e){msg(m,e.message,1)}};
 file.onchange=async()=>{const f=file.files[0];if(!f)return;fmt=/\.json$/i.test(f.name)?'json':'csv';text=await f.text();res.innerHTML='';msg(m,'Файл прочитан: '+f.name+' ('+Math.round(f.size/1024)+' КБ). Нажмите «Проверить».')};
 let close;const body=el('div',null,el('p',{class:'note'},'Файл CSV или JSON в UTF-8 по схеме банка (кнопка «Схема файла»). Строки без ошибок добавляются, строки с ошибками — нет, они выдаются отдельным отчётом. Новые вопросы с чужим статусом «опубликован» тоже попадают в банк как есть: проверьте файл.'),file,m,res);
 close=modal('Импорт вопросов',body,el('div',{class:'arow'},el('button',{class:'k mini',onclick:()=>go(true)},'Проверить'),el('button',{class:'k mini',onclick:()=>go(false)},'Импортировать'),el('button',{class:'k mini',onclick:()=>close()},'Закрыть')))}
async function thSchemaDlg(){try{const s=await api('/api/bank/schema');
 modal('Схема файла банка вопросов',el('div',null,el('ul',{class:'thul'},s.rules.map(r=>el('li',null,r))),el('p',null,el('b',null,'Столбцы: '),s.columns.join(', ')),el('p',null,el('b',null,'Обязательные: '),s.required.join(', ')),
  el('p',null,el('b',null,'Допустимые значения: '),'difficulty — '+s.difficulty.join('/')+'; language — '+s.language.join('/')+'; status — '+s.status.join('/')),el('p',{class:'note'},'Темы: '+Object.entries(s.topics).map(([k,n])=>k+' '+n).join('; '))))}catch(e){alert(e.message)}}


/* ---- A7 (NOR02, NOR03, IMO MSC.1/Circ.1676): поколения оборудования в «Обучении» ---- */
(function(){
  const A7_HTML = `
  <section class="card th-a7" id="a7-equip-gen" aria-label="Поколения оборудования и MSC.1/Circ.1676">
    <h2>Поколения УКВ / ГМССБ-оборудования и IMO MSC.1/Circ.1676 (NOR02, NOR03)</h2>
    <p class="note">Учебный материал для раздела «Обучение». Переходные положения по реальному оборудованию не являются одобрением учебной программы.</p>
    <ul class="thul">
      <li><b>Профиль класса A (NOR02):</b> базовый профиль тренажёра — морская УКВ-радиостанция с ЦИВ (DSC) класса A. Возможности класса D не подменяют функции класса A, а оценка идёт по стандартам и матрице функций, а не по внешнему сходству с чужой панелью.</li>
      <li><b>Предыдущие поколения и базовые модели:</b> ранние или упрощённые решения имели ограниченный набор функций и режимов, более жёсткую логику меню и базовую индикацию без современных подсказок и расширенных проверок.</li>
      <li><b>Современный профиль — MSC.511(105) и IEC 61097-7:2025 (NOR03):</b> определяют актуальные эксплуатационные и технические требования к судовой VHF DSC — корректную работу DSC, дежурных приёмников, каналов, мощности, позиционирования и процедур безопасности.</li>
      <li><b>Значение IMO MSC.1/Circ.1676:</b> циркуляр касается переходных положений в связи с доступностью нового оборудования ГМССБ. На практике это означает: важно знать актуальные требования и ограничения станции, проверять состояние перед работой и не путать переходные правила по оборудованию с аттестацией или одобрением курса.</li>
    </ul>
  </section>`;

  function placeA7(){
    if(document.getElementById('a7-equip-gen'))return;
    const v=$('view');
    if(!v||v.hidden)return;
    if(typeof V!=='undefined'&&V.tab==='learn'){
      v.insertAdjacentHTML('beforeend',A7_HTML);
      return;
    }
    if(v.querySelector('.thrules')&&!v.querySelector('#a7-equip-gen')){
      v.insertAdjacentHTML('beforeend',A7_HTML);
    }
  }

  if(typeof showTab==='function'){
    const _st=showTab;
    showTab=function(k,sub){
      const r=_st(k,sub);
      setTimeout(placeA7,30);
      return r;
    };
  }
  const _thHome=typeof thHome==='function'?thHome:null;
  if(_thHome){
    thHome=function(v,s,m){
      const r=_thHome(v,s,m);
      setTimeout(placeA7,30);
      return r;
    };
  }
  setInterval(placeA7,800);
})();