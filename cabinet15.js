/* MB-VHF-DSC, версия 15: навигация «разделы слушателя + Кабинет», кабинет администратора, уведомление о
   персональных данных, «Мои данные», «канал занят» и возраст GNSS для инструктора.
   Подключается после cabinet.js и пользуется его функциями (el, api, act, msg, tbl, fmtT, has, roles, ...).
   Права проверяет сервер (ТЗ 4.2.1): здесь пункты меню только показываются или прячутся. */

/* ---------- общие элементы: значок статуса, плитка, окно ---------- */
const chip=(t,cls)=>el('span',{class:'chip '+(cls||'')},t);
function modal(title,body,foot){const close=()=>ov.remove();
 const ov=el('div',{class:'ovl',onclick:e=>{if(e.target===ov)close()}},el('div',{class:'dlg',role:'dialog','aria-modal':'true','aria-label':title},
  el('div',{class:'dlg-h'},el('h2',null,title),el('button',{class:'x','aria-label':'Закрыть',onclick:close},'✕')),el('div',{class:'dlg-b'},body),foot?el('div',{class:'dlg-f'},foot):null));
 document.addEventListener('keydown',function esc(e){if(e.key==='Escape'){close();document.removeEventListener('keydown',esc)}});
 document.body.appendChild(ov);const f=ov.querySelector('input,select,textarea,button.k');if(f)f.focus();return close}
function field(label,input,note){return el('label',{class:'fld'},el('span',null,label),input,note?el('small',null,note):null)}
const ago=iso=>{if(!iso)return'—';const s=Math.round((Date.now()-new Date(iso))/1000);if(s<90)return'только что';if(s<3600)return Math.round(s/60)+' мин назад';if(s<172800)return Math.round(s/3600)+' ч назад';return Math.round(s/86400)+' дн. назад'};
function sectionHead(title,sub,right){return el('div',{class:'shead'},el('div',null,el('h1',null,title),sub?el('p',{class:'note'},sub):null),right||null)}

/* ---------- навигация: сверху разделы слушателя и «Кабинет», в Кабинете меню слева (ТЗ 4.2.2) ---------- */
const staffRole=()=>has('instructor')||has('examiner')||has('admin');
const adminOnly=()=>has('admin')&&!has('listener')&&!has('instructor')&&!has('examiner');
tabList=function(){const t=[];
 if(!adminOnly())t.push(['trainer','Тренажёр'],['learn','Обучение'],['results','Результаты']);
 t.push(['help','Справка']);if(staffRole())t.push(['cab','Кабинет']);return t};
function cabMenu(){const g=[];
 if(has('instructor'))g.push(['Инструктор',[['sessions','Сеансы'],['groups','Группы'],['assign','Назначения'],['reports','Отчёты']]]);
 if(has('examiner'))g.push(['Экзаменатор',[['review','Проверка записей'],['objections','Возражения'],['profile','Профиль экзамена']].concat(has('instructor')?[]:[['reports','Отчёты']]).concat([['e_audit','Журнал изменений']])]);
 if(has('admin'))g.push(['Настройки',[['a_home','Обзор'],['a_users','Учётные записи'],['a_groups','Группы и инструкторы'],['a_params','Параметры'],['a_backup','Резервирование и целостность'],['a_pd','Персональные данные'],['a_audit','Журнал изменений']]]);
 return g}
V.cab=null;
renderTabs=function(){const nav=$('tabs');if(!nav)return;nav.innerHTML='';nav.hidden=!A.user;topUser();
 if(!A.user){showTab('trainer');return}
 const list=tabList();if(!list.find(x=>x[0]===V.tab))V.tab=list[0][0];
 list.forEach(([k,n])=>nav.appendChild(el('button',{'aria-pressed':String(V.tab===k),'data-k':k,class:k==='cab'?'cabbtn':null,onclick:()=>showTab(k)},n)));
 if(adminOnly()&&V.tab==='help'&&!V.cabShown){V.cabShown=1;showTab('cab')}}
showTab=function(k,sub){V.tab=k;clearInterval(V.timer);V.timer=null;V.detail=null;stopReplay();
 document.querySelectorAll('#tabs button').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.k===k)));
 const tr=k==='trainer';document.querySelector('main').hidden=!tr;$('view').hidden=tr;
 if(tr){draw();return}
 const v=$('view');v.innerHTML='';v.className='view'+(k==='cab'?' cabview':'');
 if(k==='cab'){viewCab(v,sub);return}
 ({learn:viewLearn,results:viewResults,help:viewHelp}[k]||(()=>{}))(v)};
function viewCab(v,sub){const menu=cabMenu();const all=menu.flatMap(g=>g[1].map(x=>x[0]));
 V.cab=sub||(all.includes(V.cab)?V.cab:all[0]);
 const side=el('nav',{class:'side','aria-label':'Разделы кабинета'});const body=el('div',{class:'cabbody'});
 menu.forEach(([h,items])=>{side.appendChild(el('div',{class:'sideh'},h));items.forEach(([k,n])=>side.appendChild(el('button',{class:'sideb','aria-pressed':String(V.cab===k),onclick:()=>showTab('cab',k)},n,el('span',{class:'cnt',id:'cnt-'+k}))))});
 v.append(side,body);
 const map={objections:eObjections,profile:eProfile,e_audit:aAudit,sessions:cabSessions,groups:cabGroups,assign:cabAssign,reports:viewReports,review:viewReview,
  a_home:aHome,a_users:aUsers,a_groups:aGroups,a_params:aParams,a_backup:aBackup,a_pd:aPd,a_audit:aAudit};
 (map[V.cab]||(()=>{}))(body);badges()}
async function badges(){if(has('examiner')){try{const o=await api('/api/exam/objections');const c=$('cnt-objections');if(c)c.textContent=o.overdue?o.overdue+'!':(o.open||'')}catch(e){}}
 if(!has('admin'))return;try{const s=await api('/api/admin/system');const c=$('cnt-a_pd');if(c)c.textContent=s.pd_pending||'';
 const b=$('cnt-a_backup');if(b)b.textContent=s.integrity&&!s.integrity.ok?'!':'';const u=$('cnt-a_users');if(u)u.textContent=s.locked||''}catch(e){}}
function topUser(){let u=$('tuser');if(!u){u=el('div',{id:'tuser',class:'tuser'});document.querySelector('.top .badge').before(u)}u.innerHTML='';u.hidden=!A.user;if(!A.user)return;
 const r=roles().filter(x=>x!=='listener').map(x=>ROLE_RU[x]);
 u.append(el('span',{class:'tname',title:A.user.username},A.user.full_name||A.user.username));if(r.length)u.append(el('span',{class:'trole'},r.join(' · ')));u.append(el('button',{class:'tout',onclick:()=>$('logout').click()},'Выйти'))}
/* переключатель режимов — из верхней строки в карточку задания (в верхней строке остаются только разделы) */
{const md=document.querySelector('.top .modes');if(md){const box=el('div',{class:'modebox'},el('span',{class:'note'},'Режим'),md);$('auth-in').prepend(box)}
 const b=document.querySelector('.top .badge');if(b)b.textContent='Учебный симулятор · без эфира';}

/* ---------- инструктор: разделы кабинета (ТЗ USR02, INS01–INS03, SIM03–SIM04) ---------- */
function cabSessions(v){v.append(sectionHead('Сеансы','Слушатели ваших групп: связь, микрофон, этап, время, канал, запросы и сбои. Обновляется каждые 3 секунды (ТЗ INS01).'),
  el('div',{class:'card'},el('div',{id:'ses'})),el('div',{id:'det'}));
 const tick=async()=>{try{renderSessions(await api('/api/staff/sessions'))}catch(e){const s=$('ses');if(s)s.textContent=e.message}if(V.detail)loadDetail(V.detail,true)};
 tick();V.timer=setInterval(tick,3000)}
function cabGroups(v){v.append(sectionHead('Группы','Создайте группу и добавьте слушателей по логину. Видны только ваши группы (ТЗ USR02, INS01).'),el('div',{class:'card',id:'grpbox'}),el('div',{id:'det'}));renderGroupsBox()}
function cabAssign(v){v.append(sectionHead('Назначения','Тренировки и экзамены группе или одному слушателю, со сроком и комментарием (ТЗ USR02, EX01).'),el('div',{class:'card',id:'asgbox'}));renderAssignBox()}
/* «канал занят» (ТЗ SIM04) — дополнение к панели управления упражнением */
const _controls14=controls;controls=function(x,m){const box=_controls14(x,m);if(x.can.exam)return box;const c=x.ctl||{};
 const ch=el('input',{type:'number',min:1,max:88,value:c.busy_ch||16,style:'width:64px',title:'Канал'});
 const row=el('div',{class:'arow'},el('span',{class:'note'},'Занятость канала (чужой обмен): '),el('label',{class:'inl'},'CH ',ch),
  c.busy_ch?el('button',{class:'k mini',onclick:()=>ctl(x,{action:'busy',on:false},m)},'Освободить канал '+c.busy_ch):el('button',{class:'k mini',onclick:()=>ctl(x,{action:'busy',on:true,ch:+ch.value},m)},'Занять канал'));
 const subs=box.querySelectorAll('.sub');(subs[subs.length-1]||box).appendChild(row);return box};
Object.assign(CTL_OK,{busy:'занятость канала'});
/* возраст данных GNSS в таблице сеансов (испытание A07) */
const _renderSessions14=renderSessions;renderSessions=function(groups){_renderSessions14(groups);
 groups.forEach(g=>g.members.forEach(u=>{const a=u.attempt;if(!a)return;const t=[];
  if(a.gnss_age!=null)t.push('позиция GNSS не обновлялась '+mmss(a.gnss_age));if(a.ctl&&a.ctl.busy_ch)t.push('CH'+a.ctl.busy_ch+' занят');
  if(!t.length)return;const btn=[...document.querySelectorAll('#ses button.lnk')].find(b=>b.textContent===u.name);
  const tr=btn&&btn.closest('tr');if(tr&&tr.children[6])tr.children[6].appendChild(el('div',{class:'stage warnt'},t.join(' · ')))}))};
/* станция слушателя: занятый канал показывается на экране, передача по занятому каналу записывается в журнал */
const _draw15=draw;draw=function(){_draw15();const b=S.ctl&&S.ctl.busy_ch;if(!b||!S.on||S.menu||S.ch!==b||!A.attempt)return;const L=$('lcd');
 L.insertBefore(el('div',{class:'bar',style:'font-size:18px;margin-top:2px'},'BUSY · CH'+b+' занят чужим обменом'),L.querySelector('.sim'))};
const _ptt15=ptt;ptt=function(on){const b=S.ctl&&S.ctl.busy_ch;if(on&&b&&S.on&&S.ch===b&&!S.tx&&A.attempt)log('PTT при занятом канале '+b+' (чужой обмен не закончен)','busy_tx',{ch:b});return _ptt15(on)};

/* ---------- голос собеседника: только локальный голос Windows (ТЗ TEC02, SEC04) ---------- */
function localVoice(){try{const vs=speechSynthesis.getVoices();return vs.find(v=>v.localService&&/^en/i.test(v.lang))||null}catch(e){return null}}
const _say15=say;say=function(t){const lv=localVoice();if(!lv){_say15(t);return}
 try{if(!window.speechSynthesis||!S.on)return;const u=new SpeechSynthesisUtterance(t);u.voice=lv;u.lang=lv.lang;u.rate=0.9;u.volume=$('vol').value/(S.ctl&&S.ctl.weak?30:10);speechSynthesis.cancel();speechSynthesis.speak(u)}catch(e){}};

/* ---------- уведомление об обработке персональных данных до записи (ТЗ SEC03) ---------- */
async function noticeCheck(force){if(!A.user)return;try{const n=await api('/api/notice');if(n.accepted&&!force)return;
 const ok=el('input',{type:'checkbox'});const m=el('p',{class:'vmsg'});
 const body=el('div',null,el('p',{class:'note'},'Версия '+n.version+' · правовое основание: '+n.basis),el('pre',{class:'notice'},n.text),
  n.accepted?el('p',{class:'vmsg'},'Вы подтвердили эту версию '+fmtT(n.accepted.ts)+'.'):(n.requires_consent?el('label',{class:'inl cons'},ok,' Я прочитал(а) уведомление и даю согласие на обработку моих персональных данных для этих целей'):null),m);
 let close;const btn=n.accepted?el('button',{class:'k',onclick:()=>close()},'Закрыть'):el('button',{class:'k',onclick:async()=>{if(await act(m,()=>api('/api/notice/accept',{method:'POST',body:JSON.stringify({version:n.version,consent:ok.checked})}),'Сохранено')){close();authMsg('')}}},n.requires_consent?'Подтвердить согласие':'Ознакомлен(а)');
 close=modal('Обработка персональных данных',body,btn)}catch(e){}}
const _api15=api;api=async function(path,opts){try{return await _api15(path,opts)}catch(e){if(/уведомление об обработке/.test(e.message))setTimeout(()=>noticeCheck(),50);throw e}};

/* ---------- «Справка → Мои данные» (ТЗ SEC07) ---------- */
const _viewHelp15=viewHelp;viewHelp=async function(v){await _viewHelp15(v);const toc=v.querySelector('.toc');if(!toc)return;
 const b=el('button',{class:'tocb','aria-pressed':'false',onclick:()=>{toc.querySelectorAll('button').forEach(x=>x.setAttribute('aria-pressed','false'));b.setAttribute('aria-pressed','true');myData(v.querySelector('.docmain'))}},'Мои данные');toc.appendChild(b)};
async function myData(main){main.innerHTML='';const m=el('p',{class:'vmsg'});const kind=el('select',null,[['access','Копия моих данных'],['correct','Исправить данные'],['delete','Удалить мои данные']].map(([k,n])=>el('option',{value:k},n)));
 const txt=el('input',{placeholder:'Что исправить или удалить (необязательно)'});const list=el('div');
 main.append(el('h2',null,'Мои данные'),el('p',null,'Здесь можно прочитать уведомление об обработке персональных данных, скачать копию своих данных или отправить запрос администратору (ТЗ SEC03, SEC07).'),
  el('div',{class:'arow'},el('button',{class:'k mini',onclick:()=>noticeCheck(true)},'Уведомление о персональных данных'),el('button',{class:'k mini',onclick:()=>dl('/api/my/data',m)},'Скачать копию моих данных (ZIP)')),
  el('h3',null,'Запрос администратору'),el('div',{class:'arow'},kind,txt,el('button',{class:'k mini',onclick:async()=>{if(await act(m,()=>api('/api/my/pd-request',{method:'POST',body:JSON.stringify({kind:kind.value,text:txt.value})}),'Запрос отправлен администратору')){txt.value='';load()}}},'Отправить')),m,list);
 const load=async()=>{list.innerHTML='';try{const r=await api('/api/my/pd-requests');if(r.length)list.appendChild(tbl(['№','Получен','Запрос','Статус','Результат'],r.map(x=>[x.id,fmtT(x.received_at),x.kind_ru+(x.text?': '+x.text:''),PDST[x.status],x.result||'—'])))}catch(e){}};load()}
const PDST={new:'на рассмотрении',done:'выполнен',rejected:'отказ'};

/* ================= АДМИНИСТРАТОР (ТЗ USR04, SEC01–SEC09, TEC12, TEC15) ================= */
const ADM_NOTE='Администратор управляет учётными записями, правами, резервированием и техническими параметрами. Результатов и баллов слушателей он не видит и не утверждает оценки и содержание (ТЗ USR04).';
function tile(title,val,sub,state,go){return el('button',{class:'tile '+(state||''),onclick:go||null},el('span',{class:'tt'},title),el('b',null,val),el('span',{class:'ts'},sub||''))}
async function aHome(v){v.append(sectionHead('Обзор',ADM_NOTE));const m=el('p',{class:'vmsg'});v.appendChild(m);
 try{const s=await api('/api/admin/system');const d=s.disk;const pct=Math.round(100*d.free_mb/Math.max(1,d.total_mb));
  const go=k=>()=>showTab('cab',k);const bk=s.last_backup;const bkAge=bk?(Date.now()-new Date(bk.ts))/86400000:null;
  v.appendChild(el('div',{class:'tiles'},
   tile('Активные учётные записи',String(s.accounts),'слушателей '+(s.users.listener||0)+' · инструкторов '+(s.users.instructor||0)+' · экзаменаторов '+(s.users.examiner||0)+' · админ. '+(s.users.admin||0),'',go('a_users')),
   tile('Сейчас на связи',String(s.online),'слушателей с открытым тренажёром','',null),
   tile('Заблокирован вход',String(s.locked),s.locked?'после неудачных попыток входа':'нет блокировок',s.locked?'warn':'ok',go('a_users')),
   tile('Свободное место',(d.free_mb/1024).toFixed(1)+' ГБ',pct+'% диска · минимум '+(d.min_free_mb/1024).toFixed(1)+' ГБ'+(d.ok?'':' — экзамены заблокированы'),d.ok?'ok':'bad',go('a_params')),
   tile('Распознавание речи',s.asr.ready?'работает':'не подключено',s.asr.ready?('в очереди '+s.asr.queue+' · обработано '+s.asr.done+(s.asr.last_ms!=null?' · последняя '+(s.asr.last_ms/1000).toFixed(1)+' с':'')):(s.asr.error||'').slice(0,90),s.asr.ready?(s.asr.queue>5?'warn':'ok'):'bad',null),
   tile('Ошибки записи за сутки',String(s.recording_errors_24h+s.mic_fail_24h),'распознавание: '+s.recording_errors_24h+' · микрофон: '+s.mic_fail_24h,(s.recording_errors_24h+s.mic_fail_24h)?'warn':'ok',null),
   tile('Резервная копия',bk?ago(bk.ts):'нет',bk?bk.name:'создайте первую копию',!bk||bkAge>7?'warn':'ok',go('a_backup')),
   tile('Целостность файлов',s.integrity?(s.integrity.ok?'в порядке':'есть проблемы'):'не проверялась',s.integrity?('проверка '+ago(s.integrity.ts)):'',s.integrity&&s.integrity.ok?'ok':'bad',go('a_backup')),
   tile('Запросы по ПД',String(s.pd_pending),s.pd_pending?'ждут рассмотрения':'новых нет',s.pd_pending?'warn':'ok',go('a_pd'))));
  v.appendChild(el('div',{class:'card'},el('h2',null,'Размер данных'),el('p',{class:'note'},'База '+s.sizes_mb.db+' МБ · аудио '+s.sizes_mb.audio+' МБ · резервные копии '+s.sizes_mb.backups+' МБ · версия программы '+s.version)))}
 catch(e){msg(m,e.message,1)}}

/* ---------- учётные записи ---------- */
let AG=[];
async function aUsers(v){const m=el('p',{class:'vmsg'});const q=el('input',{type:'search',placeholder:'Поиск: ФИО, логин, учебный ID',class:'grow'});
 const fr=el('select',null,el('option',{value:''},'все роли'),Object.entries(ROLE_RU).map(([k,n])=>el('option',{value:k},n)));
 const fg=el('select',null,el('option',{value:''},'все группы'));const fs=el('select',null,[['','любой статус'],['active','активные'],['off','отключённые'],['locked','вход заблокирован'],['nonotice','без уведомления о ПД']].map(([k,n])=>el('option',{value:k},n)));
 const out=el('div');let U=[];
 v.append(sectionHead('Учётные записи','У каждого человека своя учётная запись; общий вход для экзаменуемых не допускается (ТЗ SEC01). Роли совмещаются только явным назначением (ТЗ 4.2.1).',el('button',{class:'k',onclick:()=>userDlg(null,reload)},'+ Новая учётная запись')),
  el('div',{class:'card'},el('div',{class:'toolbar'},q,fr,fg,fs),m,out));
 const draw_=()=>{out.innerHTML='';const s=q.value.trim().toLowerCase();
  const rows=U.filter(u=>(!s||(u.full_name+' '+u.username+' '+u.student_code).toLowerCase().includes(s))&&(!fr.value||u.roles.includes(fr.value))&&(!fg.value||String(u.group_id)===fg.value)
   &&(!fs.value||(fs.value==='active'&&u.active)||(fs.value==='off'&&!u.active)||(fs.value==='locked'&&u.locked)||(fs.value==='nonotice'&&u.roles.includes('listener')&&!u.notice)));
  out.appendChild(el('p',{class:'note'},'Показано '+rows.length+' из '+U.length));
  out.appendChild(el('div',{class:'tbw'},el('table',{class:'tb ulist'},el('tr',null,['ФИО и логин','Роли','Группа','Статус','Последний вход','Уведомление ПД',''].map(h=>el('th',null,h))),
   rows.map(u=>el('tr',{class:u.active?'':'off',onclick:e=>{if(e.target.tagName!=='BUTTON')userDlg(u,reload)}},
    el('td',null,el('b',null,u.full_name||'—'),el('div',{class:'note'},u.username+(u.student_code?' · ID '+u.student_code:''))),
    el('td',null,u.roles.map(r=>chip(ROLE_RU[r],'r-'+r))),el('td',null,u.group||'—'),
    el('td',null,u.erased?chip('обезличена','mute'):!u.active?chip('отключена','bad'):u.locked?chip('вход заблокирован','warn'):chip('активна','ok'),u.must_change&&u.active?chip('сменит пароль','mute'):null,u.sessions?chip('сеансов: '+u.sessions,'mute'):null),
    el('td',null,fmtT(u.last_seen)),el('td',null,u.roles.includes('listener')?(u.notice?'✔ '+fmtT(u.notice.ts).slice(0,10):chip('нет','warn')):'—'),
    el('td',null,el('button',{class:'k mini',onclick:()=>userDlg(u,reload)},'Открыть'))))))) };
 const reload=async()=>{try{[U,AG]=await Promise.all([api('/api/admin/users'),api('/api/staff/groups')]);if(fg.options.length===1)AG.forEach(g=>fg.appendChild(el('option',{value:g.id},g.name)));draw_();badges()}catch(e){msg(m,e.message,1)}};
 [q,fr,fg,fs].forEach(x=>x.addEventListener('input',draw_));reload()}
function userDlg(u,done){const isNew=!u;u=u||{roles:['listener'],full_name:'',username:'',student_code:'',group_id:null,active:true};const m=el('p',{class:'vmsg'});
 const fn=el('input',{value:u.full_name}),lg=el('input',{value:u.username,disabled:!isNew||null,autocomplete:'off'}),code=el('input',{value:u.student_code||''}),pw=el('input',{placeholder:isNew?'не короче 6 символов':'оставьте пустым, чтобы не менять',autocomplete:'new-password'});
 const rb=el('div',{class:'roles big'},Object.keys(ROLE_RU).map(r=>el('label',{class:'inl'},el('input',{type:'checkbox',value:r,checked:u.roles.includes(r)||null}),' '+ROLE_RU[r])));
 const gs=el('select',null,el('option',{value:''},'без группы'),AG.filter(g=>!g.archived).map(g=>el('option',{value:g.id,selected:g.id===u.group_id||null},g.name)));
 const act_=el('input',{type:'checkbox',checked:u.active||null});
 const body=el('div',{class:'form2'},field('ФИО',fn),field('Логин',lg,isNew?'латиница, цифры, _ . - (3–32)':null),field('Учебный ID',code,'необязательно'),field(isNew?'Временный пароль':'Новый временный пароль',pw,'при входе пользователь сменит его на свой'),
  field('Роли',rb,'администратор не получает права экзаменатора автоматически (ТЗ USR04)'),field('Группа (для слушателя)',gs),isNew?null:field('Учётная запись',el('label',{class:'inl'},act_,' активна (снимите, чтобы отключить вход)')),m);
 let tools=null;if(!isNew){tools=el('div',{class:'dtools'},
  u.locked?el('button',{class:'k mini',onclick:async()=>{if(await act(m,()=>api('/api/admin/users/'+u.id+'/unlock',{method:'POST'}),'Блокировка снята')){u.locked=false;done()}}},'Снять блокировку входа'):null,
  el('button',{class:'k mini',onclick:async()=>{const r=await act(m,()=>api('/api/admin/users/'+u.id+'/logout',{method:'POST'}));if(r){msg(m,'Закрыто сеансов: '+r.closed);done()}}},'Завершить все сеансы'+(u.sessions?' ('+u.sessions+')':'')),
  el('button',{class:'k mini',onclick:()=>dl('/api/admin/pd/users/'+u.id+'/export',m)},'Копия данных (ZIP)'),
  el('button',{class:'k mini danger',onclick:()=>eraseDlg(u,null,()=>{close();done()})},'Удалить персональные данные…'));body.appendChild(tools)}
 const save=el('button',{class:'k',onclick:async()=>{const rs=[...rb.querySelectorAll('input:checked')].map(i=>i.value);
  if(isNew){if(await act(m,()=>api('/api/admin/users',{method:'POST',body:JSON.stringify({username:lg.value,full_name:fn.value,password:pw.value,student_code:code.value,roles:rs,group_id:+gs.value||null})}),'Создано')){close();done()}}
  else{const b={full_name:fn.value,student_code:code.value,roles:rs,active:act_.checked};if(gs.value)b.group_id=+gs.value;else b.clear_group=true;if(pw.value)b.password=pw.value;
   if(await act(m,()=>api('/api/admin/users/'+u.id,{method:'PATCH',body:JSON.stringify(b)}),'Сохранено')){close();done()}}}},isNew?'Создать':'Сохранить');
 const close=modal(isNew?'Новая учётная запись':(u.full_name||u.username),body,el('div',{class:'arow'},save,el('span',{class:'note'},'Все изменения записываются в журнал (ТЗ SEC05)')))}
function eraseDlg(u,reqId,done){const r=el('input',{placeholder:'Основание: например, запрос №… от …'});const m=el('p',{class:'vmsg'});
 const close=modal('Удалить персональные данные: '+(u.full_name||u.username),el('div',null,
  el('p',null,'Будут удалены записи голоса и тексты распознавания этого человека, ФИО и логин заменятся на «Удалён по запросу», вход отключится. Баллы и протоколы останутся без имени.'),
  el('p',{class:'note'},'Если по его попыткам идёт проверка (экзамен без решения, техническое прерывание), удаление не выполнится до решения экзаменатора (ТЗ SEC07). Из резервных копий данные выводятся по сроку их хранения; при восстановлении старой копии удаление повторится автоматически.'),field('Основание',r),m),
  el('button',{class:'k danger',onclick:async()=>{const x=await act(m,()=>api('/api/admin/pd/users/'+u.id+'/erase',{method:'POST',body:JSON.stringify({reason:r.value,request_id:reqId})}),'Удалено');if(x){close();done&&done()}}},'Удалить безвозвратно'))}

/* ---------- группы и инструкторы (права доступа к группам, ТЗ INS01) ---------- */
async function aGroups(v){const m=el('p',{class:'vmsg'}),out=el('div');
 const nn=el('input',{placeholder:'Название новой группы'});
 v.append(sectionHead('Группы и инструкторы','Какой инструктор ведёт какую группу: инструктор видит и управляет только своими группами (ТЗ INS01).'),
  el('div',{class:'card'},el('div',{class:'toolbar'},nn,el('button',{class:'k mini',onclick:async()=>{if(await act(m,()=>api('/api/staff/groups',{method:'POST',body:JSON.stringify({name:nn.value})}),'Группа создана')){nn.value='';load()}}},'+ Создать группу')),m,out));
 const load=async()=>{out.innerHTML='';try{const [gs,us]=await Promise.all([api('/api/staff/groups'),api('/api/admin/users')]);const ins=us.filter(u=>u.roles.includes('instructor')&&u.active);
  out.appendChild(tbl(['Группа','Слушателей','Инструкторы','Статус',''],gs.map(g=>[el('b',null,g.name),String(g.members.length),g.staff.length?g.staff.map(s=>chip(s,'r-instructor')):chip('нет инструктора','warn'),g.archived?chip('архив','mute'):chip('действует','ok'),
   el('button',{class:'k mini',onclick:()=>groupDlg(g,ins,load)},'Изменить')])))}catch(e){msg(m,e.message,1)}};load()}
function groupDlg(g,ins,done){const m=el('p',{class:'vmsg'});const n=el('input',{value:g.name}),ar=el('input',{type:'checkbox',checked:!!g.archived||null});
 const sb=el('div',{class:'roles big'},ins.map(u=>el('label',{class:'inl'},el('input',{type:'checkbox',value:u.id,checked:g.staff.includes(u.full_name||u.username)||null}),' '+(u.full_name||u.username))));
 const close=modal('Группа: '+g.name,el('div',{class:'form2'},field('Название',n),field('Инструкторы группы',ins.length?sb:el('span',{class:'note'},'Нет активных инструкторов: назначьте роль в «Учётных записях»')),
  field('Архив',el('label',{class:'inl'},ar,' группа в архиве (не показывается в сеансах)')),el('p',{class:'note'},'Слушателей: '+(g.members.map(x=>x.full_name||x.username).join(', ')||'нет')),m),
  el('button',{class:'k',onclick:async()=>{if(await act(m,()=>api('/api/admin/groups/'+g.id,{method:'PATCH',body:JSON.stringify({name:n.value,archived:ar.checked,staff:[...sb.querySelectorAll('input:checked')].map(i=>+i.value)})}),'Сохранено')){close();done()}}},'Сохранить'))}

/* ---------- параметры (ТЗ SEC01, UI02, TEC12, EX01, REP01, REP04) ---------- */
async function aParams(v){const m=el('p',{class:'vmsg'});v.append(sectionHead('Параметры','Изменения сохраняются в журнал с прежним и новым значением (ТЗ SEC05).'));
 try{const s=await api('/api/admin/settings');const F={};
  const yn=k=>F[k]=el('select',null,el('option',{value:'1',selected:s[k]==='1'||null},'да'),el('option',{value:'0',selected:s[k]==='0'||null},'нет'));
  const num=(k,w)=>F[k]=el('input',{type:'number',value:s[k],style:'width:'+(w||90)+'px'});const txt=k=>F[k]=el('input',{value:s[k]||''});
  F.listener_feedback=el('select',null,el('option',{value:'full',selected:s.listener_feedback==='full'||null},'полный разбор'),el('option',{value:'summary',selected:s.listener_feedback==='summary'||null},'только итог экзамена'));
  const grp=(t,sub,rows)=>el('div',{class:'card pgrp'},el('h2',null,t),sub?el('p',{class:'note'},sub):null,el('div',{class:'form2'},rows.map(r=>field(r[0],r[1],r[2]))));
  v.append(el('div',{class:'two'},
   grp('Вход и сеансы','ТЗ SEC01',[['Неудачных входов до блокировки',num('login_max_fails')],['Блокировка входа, минут',num('login_lock_minutes')],['Сеанс без активности завершается через, часов',num('session_hours')],['Самостоятельная регистрация слушателей',yn('allow_register'),'«нет» — учётные записи выдаёт только администратор']]),
   grp('Экзамен: доступ и обратная связь','ТЗ EX01, REP04, 4.2.2 «Результаты»',[['Экзамен только по назначению инструктора',yn('exam_requires_assignment')],['Что слушатель видит по экзамену',F.listener_feedback]])),
   el('div',{class:'two'},grp('Протокол и оформление','ТЗ REP01, UI02',[['Часовой пояс протокола: смещение от UTC, ч',num('tz_offset')],['Название пояса',txt('tz_name')],['Бренд',txt('brand')],['Контактные данные центра',txt('contacts'),'показываются в уведомлении о персональных данных']]),
   grp('Свободное место','ТЗ TEC12, TEC15',[['Минимум свободного места, МБ',num('min_free_mb',110),'если меньше — новый экзамен не начнётся до начала записи']])),
   el('div',{class:'arow'},el('button',{class:'k',onclick:async()=>{const b={};for(const k in F)b[k]=F[k].value;await act(m,()=>api('/api/admin/settings',{method:'PUT',body:JSON.stringify(b)}),'Параметры сохранены')}},'Сохранить параметры'),m),
   el('p',{class:'note'},'Сроки хранения — в разделе «Персональные данные».'))}
 catch(e){msg(m,e.message,1);v.appendChild(m)}}

/* ---------- резервирование и целостность (ТЗ TEC12, SEC05, DOC02) ---------- */
async function aBackup(v){const m=el('p',{class:'vmsg'}),list=el('div'),integ=el('div');
 v.append(sectionHead('Резервирование и целостность','Копия базы и аудио с контрольными суммами, проверка восстановления и обнаружение повреждённых файлов (ТЗ TEC12, SEC05).'),
  el('div',{class:'card'},el('div',{class:'toolbar'},el('h2',null,'Резервные копии'),el('button',{class:'k',onclick:async()=>{msg(m,'Создаю копию…');const r=await act(m,()=>api('/api/admin/backup/full',{method:'POST'}));if(r){msg(m,'Копия создана: '+r.name+' · файлов '+r.files+' · '+r.mb+' МБ');loadB()}}},'Создать копию (база + аудио)')),m,list,
   el('details',{class:'art'},el('summary',null,'Как восстановить из копии (руководство администратора, ТЗ DOC02)'),el('div',{class:'doc'},
    el('ol',null,el('li',null,'Нажмите «Проверить восстановление» у нужной копии: она развернётся во временной папке, как на чистом стенде, и проверится.'),
     el('li',null,'Остановите сервер (Ctrl+C в окне терминала).'),el('li',null,'В папке программы выполните: python restore.py backups\\имя_копии.zip'),
     el('li',null,'Текущие база и аудио не удаляются: они переименовываются в journal.db.before_restore_… и audio_before_restore_….'),
     el('li',null,'Запустите сервер. Удаления персональных данных, сделанные после создания копии, повторятся автоматически (ТЗ SEC07).')),
    el('p',{class:'note'},'Проверка на другом компьютере: python restore.py backups\\имя_копии.zip --to D:\\проверка — копия развернётся в указанную папку, рабочая база не меняется.')))),
  el('div',{class:'card'},el('div',{class:'toolbar'},el('h2',null,'Контроль целостности'),el('button',{class:'k',onclick:async()=>{msg(mi,'Проверяю файлы…');const r=await act(mi,()=>api('/api/admin/integrity/check',{method:'POST'}));if(r){msg(mi,r.ok?'Нарушений нет':'Найдены проблемы: '+r.problems.length,!r.ok);loadI()}}},'Проверить сейчас')),
   el('p',{class:'note'},'Проверяются база данных, все записи голоса (по SHA-256, сохранённой при записи), карточки сценариев, тексты, модель распознавания и резервные копии. Проверка выполняется и при каждом запуске сервера.'),mi=el('p',{class:'vmsg'}),integ));
 var mi;
 const loadB=async()=>{list.innerHTML='';try{const r=await api('/api/admin/backup/list');if(!r.length){list.appendChild(el('p',{class:'note'},'Копий ещё нет.'));return}
  list.appendChild(tbl(['Копия','Состав','Размер','Создана','Контрольная сумма','Проверка восстановления',''],r.map(b=>[b.name,b.kind,b.mb+' МБ',fmtT(b.ts),
   b.intact===true?chip('совпадает','ok'):b.intact===false?chip('ПОВРЕЖДЕНА','bad'):chip('нет суммы','mute'),
   b.verified?(b.verified.ok?chip('успешно '+fmtT(b.verified.ts).slice(0,10),'ok'):chip('ошибка','bad')):chip('не проверялась','mute'),
   el('button',{class:'k mini',onclick:async()=>{msg(m,'Разворачиваю копию во временной папке…');const x=await act(m,()=>api('/api/admin/backup/verify',{method:'POST',body:JSON.stringify({name:b.name})}));
    if(x){msg(m,(x.ok?'Восстановление проверено: ':'ОШИБКА восстановления: ')+'файлов '+x.files+(x.bad_files.length?', повреждено '+x.bad_files.length:'')+', база: '+x.db_check+', записей: '+Object.entries(x.counts).map(([k,n])=>k+' '+n).join(', '),!x.ok);loadB()}}},'Проверить восстановление')])))}catch(e){msg(m,e.message,1)}};
 const loadI=async()=>{integ.innerHTML='';try{const h=await api('/api/admin/integrity/history');if(!h.length)return;const last=h[0];const st=last.summary.stats||{};
  integ.appendChild(el('p',null,(last.ok?chip('в порядке','ok'):chip('есть проблемы','bad')),' последняя проверка '+fmtT(last.ts)+' ('+last.by+') · база: '+st.db+' · записей голоса проверено: '+((st.audio||{}).ok||0)+(st.audio&&st.audio.registered_now?', впервые зарегистрировано: '+st.audio.registered_now:'')+' · сценариев: '+st.scenarios+' · файлов модели: '+st.model_files+' · копий: '+st.backups));
  if((last.summary.problems||[]).length)integ.appendChild(tbl(['Что','Проблема','Файл'],last.summary.problems.map(p=>[p.what,el('span',{class:'crit'},p.issue),p.path||''])));
  integ.appendChild(el('details',{class:'art'},el('summary',null,'История проверок'),tbl(['Время','Кто','Итог'],h.map(x=>[fmtT(x.ts),x.by,x.ok?'в порядке':'проблем: '+(x.summary.problems||[]).length]))))}catch(e){}};
 loadB();loadI()}

/* ---------- персональные данные (ТЗ SEC03, SEC04, SEC07, SEC09) ---------- */
async function aPd(v){const tabs=[['req','Запросы'],['notice','Уведомление и согласие'],['ret','Сроки хранения'],['ext','Внешние сервисы']];V.pd=V.pd||'req';
 const seg=el('div',{class:'seg'},tabs.map(([k,n])=>el('button',{'aria-pressed':String(V.pd===k),onclick:()=>{V.pd=k;v.innerHTML='';aPd(v)}},n)));const body=el('div');
 v.append(sectionHead('Персональные данные','Голос, тексты и результаты слушателя — персональные данные (ТЗ SEC03). Хранение только на сервере центра в РК, передача внешним сервисам выключена (SEC04).'),seg,body);
 ({req:pdReq,notice:pdNotice,ret:pdRet,ext:pdExt}[V.pd])(body)}
async function pdReq(v){const m=el('p',{class:'vmsg'}),out=el('div');let us=[];try{us=await api('/api/admin/users')}catch(e){}
 const who=el('select',null,us.filter(u=>!u.erased).map(u=>el('option',{value:u.id},(u.full_name||u.username)+' ('+u.username+')')));const kind=el('select',null,Object.entries({access:'копия данных',correct:'исправление',delete:'удаление'}).map(([k,n])=>el('option',{value:k},n)));const t=el('input',{placeholder:'Содержание запроса',class:'grow'});
 v.append(el('div',{class:'card'},el('h2',null,'Зарегистрировать запрос, поступивший не через тренажёр'),el('div',{class:'toolbar'},who,kind,t,el('button',{class:'k mini',onclick:async()=>{if(await act(m,()=>api('/api/admin/pd/requests',{method:'POST',body:JSON.stringify({user_id:+who.value,kind:kind.value,text:t.value})}),'Запрос зарегистрирован')){t.value='';load()}}},'Зарегистрировать')),
  el('p',{class:'note'},'Слушатель может сам скачать копию своих данных и отправить запрос: «Справка → Мои данные».')),el('div',{class:'card'},el('h2',null,'Запросы доступа, исправления и удаления (ТЗ SEC07)'),m,out));
 const load=async()=>{out.innerHTML='';try{const r=await api('/api/admin/pd/requests');if(!r.length){out.appendChild(el('p',{class:'note'},'Запросов нет.'));return}
  out.appendChild(tbl(['№','Получен','Кто','Запрос','Источник','Статус',''],r.map(x=>{const u=us.find(y=>y.id===x.user_id);return[x.id,fmtT(x.received_at),x.user+(x.username?' ('+x.username+')':''),el('span',null,el('b',null,x.kind_ru),x.text?' — '+x.text:''),x.source==='listener'?'сам слушатель':'администратор',
   x.status==='new'?chip('новый','warn'):el('span',null,chip(PDST[x.status],x.status==='done'?'ok':'mute'),el('div',{class:'note'},x.result+' · '+(x.handled||'')+', '+fmtT(x.closed_at))),
   x.status!=='new'?'':el('span',{class:'acts'},x.kind==='access'?el('button',{class:'k mini',onclick:()=>dl('/api/admin/pd/users/'+x.user_id+'/export',m)},'Копия ZIP'):null,
    x.kind==='correct'&&u?el('button',{class:'k mini',onclick:()=>{AG=AG||[];userDlg(u,load)}},'Исправить'):null,
    x.kind==='delete'&&u?el('button',{class:'k mini danger',onclick:()=>eraseDlg(u,x.id,load)},'Удалить данные'):null,
    el('button',{class:'k mini',onclick:()=>closeDlg(x,load)},'Закрыть запрос'))]})))}catch(e){msg(m,e.message,1)}};load()}
function closeDlg(x,done){const m=el('p',{class:'vmsg'}),st=el('select',null,el('option',{value:'done'},'выполнен'),el('option',{value:'rejected'},'отказ')),r=el('input',{placeholder:'Что сделано или основание отказа'});
 const close=modal('Запрос №'+x.id+': '+x.kind_ru,el('div',{class:'form2'},field('Результат',st),field('Пояснение для слушателя',r,'слушатель увидит его в «Справка → Мои данные»'),m),
  el('button',{class:'k',onclick:async()=>{if(await act(m,()=>api('/api/admin/pd/requests/'+x.id+'/close',{method:'POST',body:JSON.stringify({status:st.value,result:r.value})}),'Закрыт')){close();done()}}},'Закрыть запрос'))}
async function pdNotice(v){const m=el('p',{class:'vmsg'});try{const d=await api('/api/admin/notice');const cur=d.versions[0];
 const basis=el('input',{value:cur.basis,class:'grow'}),req=el('input',{type:'checkbox',checked:!!cur.requires_consent||null}),body=el('textarea',{rows:16,class:'ntext'});body.value=cur.body;
 v.append(el('div',{class:'card'},el('h2',null,'Действующая версия №'+cur.version),el('p',{class:'note'},'Подтвердили: '+cur.accepted+' из '+d.users+' активных пользователей · автор '+cur.author+', '+fmtT(cur.created_at)+'. Слушатель видит текст до первой записи голоса; без подтверждения запись не начинается (ТЗ SEC03).'),
  el('pre',{class:'notice'},cur.preview)),
  el('div',{class:'card'},el('h2',null,'Новая версия текста'),el('p',{class:'note'},'Текст утверждает центр. Должны быть: цели, состав данных, сроки, получатели, порядок обращения (SEC03). Подстановки: '+d.placeholders+' — берутся из сроков хранения и контактов. После публикации все пользователи подтвердят новую версию заново.'),
   el('div',{class:'form2'},field('Правовое основание',basis),field('Подтверждаемое согласие',el('label',{class:'inl'},req,' требуется отметка согласия (иначе — «ознакомлен»)')),field('Текст',body)),
   el('div',{class:'arow'},el('button',{class:'k',onclick:async()=>{if(await act(m,()=>api('/api/admin/notice',{method:'POST',body:JSON.stringify({basis:basis.value,requires_consent:req.checked,body:body.value})}),'Опубликована новая версия')){v.innerHTML='';pdNotice(v)}}},'Опубликовать новую версию'),m)),
  el('div',{class:'card'},el('h2',null,'История версий'),tbl(['Версия','Опубликована','Автор','Основание','Согласие','Подтвердили'],d.versions.map(x=>[x.version,fmtT(x.created_at),x.author,x.basis,x.requires_consent?'да':'ознакомление',x.accepted]))))}
 catch(e){msg(m,e.message,1);v.appendChild(m)}}
async function pdRet(v){const m=el('p',{class:'vmsg'});try{const [s,o]=await Promise.all([api('/api/admin/settings'),api('/api/admin/retention/overview')]);const F={};const num=k=>F[k]=el('input',{type:'number',value:s[k],style:'width:90px'});
 const row=(t,k,info,btn)=>el('tr',null,el('td',null,el('b',null,t)),el('td',null,num(k),' дн.'),el('td',{class:'note'},info),el('td',null,btn||''));
 v.append(el('div',{class:'card'},el('h2',null,'Сроки хранения по видам данных (ТЗ SEC07)'),el('table',{class:'tb'},el('tr',null,['Данные','Срок','Сейчас старше срока',''].map(h=>el('th',null,h))),
   row('Аудио','retention_audio_days','файлов: '+o.audio.to_delete+' · защищено как доказательства проверки: '+o.audio.protected,el('button',{class:'k mini danger',onclick:async()=>{const r=await act(m,()=>api('/api/admin/retention/apply',{method:'POST'}));if(r){msg(m,'Удалено аудио: '+r.deleted+' (защищено: '+r.protected+')');v.innerHTML='';pdRet(v)}}},'Удалить по сроку')),
   row('Ответы и тексты распознавания','retention_answers_days','попыток: '+o.answers.attempts,el('button',{class:'k mini danger',onclick:async()=>{const r=await act(m,()=>api('/api/admin/retention/apply2',{method:'POST',body:JSON.stringify({kind:'answers'})}));if(r){msg(m,'Удалено текстов: '+r.erased+' (защищено попыток: '+r.protected+')');v.innerHTML='';pdRet(v)}}},'Удалить по сроку')),
   row('Протоколы и результаты','retention_protocol_days','попыток: '+o.protocols.attempts+' — удаляются по регламенту центра с учётом апелляций',null),
   row('Технические журналы','retention_logs_days','записей: '+o.logs.records,el('button',{class:'k mini',onclick:async()=>{const r=await act(m,()=>api('/api/admin/retention/apply2',{method:'POST',body:JSON.stringify({kind:'logs'})}));if(r){msg(m,'Удалено записей: '+r.deleted);v.innerHTML='';pdRet(v)}}},'Очистить'))),
  el('div',{class:'arow'},el('button',{class:'k',onclick:async()=>{const b={};for(const k in F)b[k]=F[k].value;if(await act(m,()=>api('/api/admin/settings',{method:'PUT',body:JSON.stringify(b)}),'Сроки сохранены')){v.innerHTML='';pdRet(v)}}},'Сохранить сроки'),m),
  el('p',{class:'note'},'Доказательства действующей проверки (экзамен без решения экзаменатора, техническое прерывание) по сроку не удаляются. Журнал изменений (SEC05) не удаляется ни одной ролью. Резервные копии с удалёнными данными удаляйте вручную из папки backups по сроку их хранения.')))}
 catch(e){msg(m,e.message,1);v.appendChild(m)}}
async function pdExt(v){try{const s=await api('/api/admin/system');v.append(el('div',{class:'card'},el('h2',null,'Внешние сервисы (ТЗ SEC04, TEC02, SEC09)'),
 tbl(['Функция','Где выполняется','Передача наружу'],s.external.map(x=>[x.name,x.where,x.external?chip('да','bad'):chip('нет','ok')])),
 el('p',{class:'note'},'Базовая поставка работает без интернета. Включение внешнего сервиса требует документированной проверки получателя, мест обработки, оснований и условий трансграничной передачи (ст. 12, 16 Закона РК); в этой версии такой возможности нет.')))}catch(e){v.appendChild(el('p',{class:'vmsg bad'},e.message))}}

/* ---------- журнал изменений (ТЗ SEC05) ---------- */
async function aAudit(v){const m=el('p',{class:'vmsg'}),out=el('div');V.auc=V.auc||'';
 const q=el('input',{type:'search',placeholder:'Поиск по тексту или автору',class:'grow'});const per=el('select',null,[['0','за всё время'],['1','за сутки'],['7','за неделю'],['30','за месяц']].map(([k,n])=>el('option',{value:k},n)));
 const seg=el('div',{class:'seg wrap'});
 v.append(sectionHead('Журнал изменений','Изменения содержания, параметров экзамена, баллов и прав доступа; удалить запись нельзя ни одной ролью (ТЗ SEC05).'+(has('examiner')?'':' Администратор видит факт исправления балла, но не сами баллы.')),
  el('div',{class:'card'},seg,el('div',{class:'toolbar'},q,per,el('button',{class:'k mini',onclick:load_}, 'Обновить')),m,out));
 let cats=null;
 async function load_(){out.innerHTML='';try{const r=await api('/api/admin/audit?category='+V.auc+'&days='+per.value+'&q='+encodeURIComponent(q.value)+'&limit=500');
  if(!cats){cats=r.categories;seg.append(...[['','Все']].concat(Object.entries(cats)).map(([k,n])=>el('button',{'aria-pressed':String(V.auc===k),onclick:e=>{V.auc=k;seg.querySelectorAll('button').forEach(b=>b.setAttribute('aria-pressed','false'));e.target.setAttribute('aria-pressed','true');load_()}},n)))}
  out.appendChild(el('p',{class:'note'},'Записей: '+r.rows.length+(r.rows.length>=500?' (показаны последние 500)':'')));
  out.appendChild(tbl(['Время','Кто','Раздел','Что изменено'],r.rows.map(a=>[fmtT(a.ts),a.actor,a.cats.map(c=>chip(c,'mute')),a.text])))}catch(e){msg(m,e.message,1)}}
 q.addEventListener('change',load_);per.onchange=load_;load_()}

/* журнал изменений у экзаменатора — тот же, с баллами (вместо прежней кнопки «последние 300 записей») */
auditCard=function(){const box=el('div',{class:'card'});const b=el('button',{class:'k mini',onclick:()=>{box.innerHTML='';aAudit(box)}},'Открыть журнал изменений (ТЗ SEC05)');box.appendChild(b);return box};

/* ---------- после входа: меню, уведомление о ПД, метка версии ---------- */
const _renderAuth15=renderAuth;renderAuth=function(hist){_renderAuth15(hist);if(A.user&&!V.noticeAsked){V.noticeAsked=1;if(has('listener'))noticeCheck()}};
{const vh=document.querySelector('#auth h2');if(vh)vh.textContent='Вход · версия 15';}
renderTabs();

/* ================= ЭКЗАМЕНАТОР: профиль экзамена и возражения (ТЗ NOR01, EX02, SEC08) ================= */
async function eProfile(v){const m=el('p',{class:'vmsg'});v.append(sectionHead('Профиль экзамена','Длительность и проходной балл — настройки версионируемого профиля (ТЗ NOR01). Параметры фиксируются в момент начала экзамена и показываются в протоколе (ТЗ EX02). Администратор профиль не меняет (ТЗ USR04).'));
 try{const d=await api('/api/exam/profile');const c=d.current;const mn=el('input',{type:'number',value:c.exam_minutes,min:5,max:240,style:'width:90px'}),ps=el('input',{type:'number',value:c.pass_score,min:50,max:100,style:'width:90px'}),rs=el('input',{placeholder:'Причина изменения (обязательно)',class:'grow'}),rp=el('input',{type:'checkbox'});rp.checked=c.replay_ok!==0;
  v.append(el('div',{class:'card'},el('h2',null,'Действующая версия '+c.version),el('p',null,'Практика: '+c.exam_minutes+' мин · проходной балл по каждому сценарию: '+c.pass_score+' из 100 · кнопка REPLAY в экзамене: '+(c.replay_ok===0?'отключена':'доступна')),d.fixed.map(x=>el('p',{class:'note'},'• '+x))),
   d.can_edit?el('div',{class:'card'},el('h2',null,'Новая версия профиля'),el('div',{class:'form2'},field('Длительность практики, минут',mn,'ТЗ SC04: базовая — до 40 минут'),field('Проходной балл (из 100)',ps,'ТЗ 4.9.3: базовый — 80'),field('Повтор принятой речи (REPLAY) в экзамене',el('label',{class:'inl'},rp,' доступен'),'ТЗ VHF12: доступность в экзамене определяет опубликованный профиль; подсказки и учебный повтор в экзамене всегда отключены'),field('Причина',rs)),
    el('p',{class:'note'},'Новая версия действует для экзаменов, начатых после публикации. Уже идущие экзамены и прежние протоколы не меняются; прежние версии сохраняются (ТЗ SEC05).'),
    el('div',{class:'arow'},el('button',{class:'k',onclick:async()=>{if(await act(m,()=>api('/api/exam/profile',{method:'POST',body:JSON.stringify({exam_minutes:+mn.value,pass_score:+ps.value,reason:rs.value,replay_ok:rp.checked})}),'Версия опубликована')){v.innerHTML='';eProfile(v)}}},'Опубликовать версию'),m)):null,
   el('div',{class:'card'},el('h2',null,'История версий'),tbl(['Версия','Дата','Автор','Минут','Проходной балл','REPLAY','Причина'],d.history.map(h=>[h.version,fmtT(h.created_at),h.author,h.exam_minutes,h.pass_score,h.replay_ok===0?'нет':'да',h.reason]))))}
 catch(e){msg(m,e.message,1);v.append(m)}}
async function eObjections(v){const m=el('p',{class:'vmsg'}),out=el('div');
 v.append(sectionHead('Возражения слушателей','Рассмотрение — в течение трёх рабочих дней со дня получения; решение принимает человек (экзаменатор), слушатель получает результат в «Результатах» (ТЗ SEC08). Балл при необходимости исправляется в «Проверке записей» с причиной.'),el('div',{class:'card'},m,out));
 const load=async()=>{out.innerHTML='';try{const d=await api('/api/exam/objections');if(!d.rows.length){out.appendChild(el('p',{class:'note'},'Возражений нет.'));return}
  out.appendChild(tbl(['№','Получено','Срок рассмотрения','Слушатель','Попытка','Возражение','Статус',''],d.rows.map(o=>[o.id,fmtT(o.received_at),el('span',null,fmtT(o.due_at).slice(0,10),o.overdue?chip('просрочено','bad'):null),o.user,
   el('button',{class:'lnk',onclick:()=>{showTab('cab','review');setTimeout(()=>loadDetail(o.attempt_id),400)}},'№'+o.attempt_id+' · '+o.scenario_id),o.text,
   o.status==='new'?chip('на рассмотрении','warn'):el('span',null,chip(o.status==='accepted'?'принято':'отклонено',o.status==='accepted'?'ok':'mute'),el('div',{class:'note'},o.result+' · '+o.handled+', '+fmtT(o.closed_at))),
   o.status==='new'?el('button',{class:'k mini',onclick:()=>objDlg(o,load)},'Рассмотреть'):'']))); badges()}catch(e){msg(m,e.message,1)}};load()}
function objDlg(o,done){const m=el('p',{class:'vmsg'}),st=el('select',null,el('option',{value:'accepted'},'принять (оценка пересмотрена)'),el('option',{value:'rejected'},'отклонить (оценка остаётся)')),r=el('textarea',{rows:4,placeholder:'Пояснение для слушателя'});
 const close=modal('Возражение №'+o.id,el('div',null,el('p',{class:'note'},o.user+' · попытка №'+o.attempt_id+' · получено '+fmtT(o.received_at)),el('p',null,o.text),el('div',{class:'form2'},field('Решение',st),field('Пояснение',r)),m),
  el('button',{class:'k',onclick:async()=>{if(await act(m,()=>api('/api/exam/objections/'+o.id+'/close',{method:'POST',body:JSON.stringify({status:st.value,result:r.value})}),'Сохранено, слушатель увидит результат')){close();done()}}},'Закрыть возражение'))}
/* слушатель: «Возразить» в «Результатах» (ТЗ SEC08) */
const _viewResults15=viewResults;viewResults=async function(v){await _viewResults15(v);let ob=[];try{ob=await api('/api/my/objections')}catch(e){}
 v.querySelectorAll('table.tb tr').forEach(tr=>{const c=tr.children;if(c.length<8)return;const id=+c[0].textContent;if(!id||!/из 100|панель|—/.test(c[4].textContent))return;if(!/зачтено|не|требует/.test(c[5].textContent))return;
  const has_=ob.find(o=>o.attempt_id===id);c[7].appendChild(has_?chip(has_.status==='new'?'возражение подано':(has_.status==='accepted'?'возражение принято':'возражение отклонено'),'mute'):el('button',{class:'k mini',onclick:()=>objForm(id,()=>showTab('results'))},'Не согласен(на)'))});
 if(ob.length)v.appendChild(el('div',{class:'card'},el('h2',null,'Мои возражения (ТЗ SEC08)'),tbl(['№','Подано','Срок рассмотрения','Попытка','Статус и результат'],ob.map(o=>[o.id,fmtT(o.received_at),fmtT(o.due_at).slice(0,10),'№'+o.attempt_id,o.status==='new'?'на рассмотрении':(o.status==='accepted'?'принято':'отклонено')+': '+o.result+' ('+o.handled+')']))))};
function objForm(aid,done){const m=el('p',{class:'vmsg'}),t=el('textarea',{rows:5,placeholder:'С чем вы не согласны'});
 const close=modal('Возражение по попытке №'+aid,el('div',null,el('p',{class:'note'},'Оценку вычислила программа по заранее известным правилам; вы вправе потребовать пересмотра человеком. Возражение рассматривает экзаменатор в течение трёх рабочих дней, результат вы увидите в «Результатах» (ТЗ SEC08).'),t,m),
  el('button',{class:'k',onclick:async()=>{if(await act(m,()=>api('/api/my/objections',{method:'POST',body:JSON.stringify({attempt_id:aid,text:t.value})}),'Возражение отправлено')){close();done()}}},'Отправить'))}
