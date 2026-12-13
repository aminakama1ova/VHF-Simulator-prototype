/* MB-VHF-DSC, версия 15.1: время экзамена в назначении, правка группы, «Активные сеансы» и «Слушатели», разделы только для слушателя,
   поиск по Кабинету, кнопка REPLAY. Подключается после cabinet15.js. Права проверяет сервер; здесь пункты показываются или прячутся. */

const fmtDT=iso=>{if(!iso)return'—';const d=new Date(iso);return isNaN(d)?'—':d.toLocaleString('ru-RU',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'})};
const WIN_RU={future:'ещё не открыт',open:'открыт',expired:'срок истёк',none:''};
const isListener=()=>has('listener');

/* ---------- разделы сверху: тренажёр и «Результаты» — только у слушателей (v15.1) ---------- */
tabList=function(){const t=[];
 if(isListener())t.push(['trainer','Тренажёр']);
 if(isListener()||has('instructor')||has('examiner'))t.push(['learn','Обучение']);
 if(isListener())t.push(['results','Результаты']);
 t.push(['help','Справка']);if(staffRole())t.push(['cab','Кабинет']);return t};
{const _r=renderTabs;renderTabs=function(){_r();if(A.user&&!isListener()&&staffRole()&&!V.cabShown){V.cabShown=1;showTab('cab')}}}

/* ---------- слушатель: окно назначенного экзамена в списке «Назначено» ---------- */
{const _m=renderMine;renderMine=function(){_m();if(!A.user)return;const list=(A.assign||[]).filter(a=>a.kind==='training'||!S.exam);
 const lis=document.querySelectorAll('#mine ul.asg li');
 list.forEach((a,i)=>{const li=lis[i];if(!li)return;
  if(a.starts_at||a.ends_at){li.insertBefore(el('span',{class:'note'},' · '+(a.starts_at?'с '+fmtDT(a.starts_at):'')+(a.ends_at?' до '+fmtDT(a.ends_at):'')+(WIN_RU[a.window]?' ('+WIN_RU[a.window]+')':'')),li.querySelector('button'))}
  const b=li.querySelector('button');
  if(b&&a.window==='future'){b.disabled=true;b.title='Начало назначено на '+fmtDT(a.starts_at)}
  if(b&&a.window==='expired'&&A.cfg&&A.cfg.exam_requires_assignment==='1'){b.disabled=true;b.title='Срок истёк: нужно новое назначение'}})}}

/* ---------- инструктор: меню Кабинета ---------- */
{const _cm=cabMenu;cabMenu=function(){const g=_cm();g.forEach(([h,items])=>{if(h!=='Инструктор')return;
  const i=items.findIndex(x=>x[0]==='sessions');if(i>=0){items[i]=['sessions','Активные сеансы'];items.splice(i+1,0,['members','Слушатели'])}});return g}}

/* «Активные сеансы»: только слушатели, у которых сейчас идёт упражнение; управлять можно только ими */
cabSessions=function(v){v.append(sectionHead('Активные сеансы','Здесь только те, у кого упражнение идёт сейчас. Правки инструктора (шум, голос собеседника, GNSS, занятость канала, пауза, откат) действуют на уже идущее упражнение: слушатель получает их в течение 2–4 секунд. Для слушателя без активного сеанса используйте раздел «Слушатели».'),
  el('div',{class:'card'},el('div',{id:'ses'})),el('div',{id:'det'}));
 const tick=async()=>{try{const gs=await api('/api/staff/sessions');renderSessions(gs.map(g=>Object.assign({},g,{members:g.members.filter(u=>u.attempt)})));
   const box=$('ses');if(box&&!box.querySelector('tr.row,td'))box.appendChild(el('p',{class:'note'},'Сейчас никто из ваших слушателей не занимается.'))}
  catch(e){const s=$('ses');if(s)s.textContent=e.message}if(V.detail)loadDetail(V.detail,true)};
 tick();V.timer=setInterval(tick,3000)};
/* «Слушатели»: все слушатели групп; запуск упражнения (без активного сеанса), история попыток и разбор */
cabMembers=function(v){v.append(sectionHead('Слушатели','Все слушатели ваших групп. Нажмите на ФИО, чтобы увидеть историю попыток и разбор; «Запустить» начинает учебное упражнение у слушателя. Экзамен начинает сам слушатель.'),
  el('div',{class:'card'},el('div',{id:'ses'})),el('div',{id:'det'}));
 const tick=async()=>{try{renderSessions(await api('/api/staff/sessions'))}catch(e){const s=$('ses');if(s)s.textContent=e.message}};
 tick();V.timer=setInterval(()=>{if(!V.detail||!$('det').contains(document.activeElement))tick()},5000)};
{const _vc=viewCab;viewCab=function(v,sub){_vc(v,sub);
 if(V.cab==='members'){const b=v.querySelector('.cabbody');b.innerHTML='';cabMembers(b)}
 searchBox(v)}}

/* ---------- инструктор: группы (название, место, время занятий) ---------- */
{const _g=renderGroupsBox;renderGroupsBox=async function(){await _g();const box=$('grpbox');if(!box)return;let gs=[];try{gs=(await api('/api/staff/groups')).filter(g=>g.mine)}catch(e){return}
 const subs=box.querySelectorAll('.sub');
 gs.forEach((g,i)=>{const s=subs[i];if(!s)return;
  {const parts=[];if(g.place)parts.push('Место: '+g.place);if(g.schedule)parts.push('время занятий: '+g.schedule);if(g.note&&g.note!=='создана автоматически')parts.push(g.note);if(parts.length)s.insertBefore(el('div',{class:'note'},parts.join(' · ')),s.children[1]||null)}
  s.appendChild(el('div',{class:'arow'},el('button',{class:'k mini',onclick:()=>groupDlg(g)},'Редактировать группу')))})}}
function groupDlg(g){const m=el('p',{class:'vmsg'});
 const nm=el('input',{value:g.name,maxlength:60}),pl=el('input',{value:g.place||'',maxlength:100,placeholder:'например, аудитория 12'}),sh=el('input',{value:g.schedule||'',maxlength:100,placeholder:'например, пн, ср 10:00–12:00'}),nt=el('input',{value:g.note||'',maxlength:200});
 let close;const btn=el('button',{class:'k',onclick:async()=>{const r=await act(m,()=>api('/api/staff/groups/'+g.id,{method:'PATCH',body:JSON.stringify({name:nm.value,place:pl.value,schedule:sh.value,note:nt.value})}),'Обновлено');if(r){close();if($('grpbox'))renderGroupsBox();if($('asgbox'))renderAssignBox()}}},'Обновить');
 close=modal('Группа «'+g.name+'»',el('div',null,el('div',{class:'form2'},field('Название',nm),field('Место занятий',pl),field('Время занятий',sh),field('Примечание',nt)),
  el('p',{class:'note'},'Изменение записывается в журнал изменений. Состав группы меняется отдельно. Слушатели увидят новые данные при следующем входе.'),m),btn)}

/* ---------- инструктор: назначения со временем (v15.1, «от себя»: в ТЗ времени начала экзамена нет) ---------- */
renderAssignBox=async function(){const box=$('asgbox');if(!box)return;box.innerHTML='';const m=el('p',{class:'vmsg'});box.appendChild(el('h2',null,'Назначения'));
 try{const gs=(await api('/api/staff/groups')).filter(g=>g.mine);const list=await api('/api/staff/assignments');
  const who=el('select',null,gs.map(g=>el('option',{value:'g'+g.id},'Группа: '+g.name)),gs.flatMap(g=>g.members.map(u=>el('option',{value:'u'+u.id},'Слушатель: '+(u.full_name||u.username)))));
  const kind=el('select',null,el('option',{value:'training'},'Тренировка'),el('option',{value:'exam'},'Практический экзамен'),el('option',{value:'theory'},'Теоретический экзамен'));
  const sc=el('select'),va=el('select'),mo=el('select',null,['Обучение','Свободная практика'].map(x=>el('option',{value:x},x)));
  const note=el('input',{placeholder:'Комментарий'}),due=el('input',{type:'date'}),st=el('input',{type:'datetime-local'}),en=el('input',{type:'datetime-local'});
  scenOptions(sc);varOptions(va,sc.value,true);sc.onchange=()=>varOptions(va,sc.value,true);
  const tr=el('span',{class:'arow'},sc,va,mo);kind.onchange=()=>{tr.hidden=kind.value!=='training'};
  const iso=x=>x.value?new Date(x.value).toISOString():null;
  box.appendChild(el('div',{class:'frm'},who,kind,tr,note,
   el('label',{class:'inl'},'начало ',st),el('label',{class:'inl'},'окончание ',en),el('label',{class:'inl'},'срок (дата) ',due),
   el('button',{class:'k mini',onclick:async()=>{const w=who.value;const b={kind:kind.value,scenario_id:sc.value,variant:va.value==='random'?null:va.value,mode:mo.value,note:note.value,due:due.value||null,starts_at:iso(st),ends_at:iso(en)};
    if(w[0]==='g')b.group_id=+w.slice(1);else b.user_id=+w.slice(1);if(await act(m,()=>api('/api/staff/assignments',{method:'POST',body:JSON.stringify(b)}),'Назначено'))renderAssignBox()}},'Назначить')));
  box.appendChild(el('p',{class:'note'},'Время необязательно. Экзамен нельзя начать раньше «начала». После «окончания» экзамен по назначению не начинается, если включена настройка «Экзамен только по назначению» (иначе слушатель может начать экзамен без назначения). Опоздание не считается провалом: система только фиксирует время начала и показывает его в протоколе. Время указывается по часам вашего компьютера.'));
  box.appendChild(m);
  box.appendChild(tbl(['Кому','Что','Время','Срок','',''],list.map(a=>[a.group_name?'гр. '+a.group_name:a.user_name,(a.kind==='exam'?'Практический экзамен':a.kind==='theory'?'Теоретический экзамен':a.scenario_id+(a.variant?' · '+a.variant:'')+' · '+a.mode)+(a.note?' · '+a.note:''),
   a.starts_at||a.ends_at?(a.starts_at?'с '+fmtDT(a.starts_at):'')+(a.ends_at?' до '+fmtDT(a.ends_at):''):'—',a.due||'—',a.active?'активно':'закрыто',
   a.active?el('button',{class:'lnk',onclick:async()=>{if(await act(m,()=>api('/api/staff/assignments/'+a.id+'/close',{method:'POST'}),'Закрыто'))renderAssignBox()}},'закрыть'):''])))}
 catch(e){msg(m,e.message,1);box.appendChild(m)}};

/* ---------- поиск по разделам Кабинета ---------- */
const SEARCH=[
 ['sessions','Активные сеансы','сеанс сеансы активный идёт сейчас онлайн слушатель связь микрофон канал запрос помощь сбой пауза шум gnss занять канал голос собеседника управление упражнением повтор откат'],
 ['members','Слушатели','слушатель слушатели запустить упражнение история попыток разбор протокол pdf'],
 ['groups','Группы','группа группы редактировать группу название место время занятий расписание состав добавить убрать слушателя создать'],
 ['assign','Назначения','назначение назначить экзамен время начала окончание срок тренировка опоздание закрыть'],
 ['reports','Отчёты','отчёт отчёты группа результаты статистика распределение ошибки csv экспорт'],
 ['review','Проверка записей','проверка записей экзамен решение зачтено не зачтено речь аудио балл исправление реплей протокол доказательства'],
 ['objections','Возражения','возражение возражения апелляция пересмотр оценка срок три рабочих дня'],
 ['profile','Профиль экзамена','профиль экзамена длительность минут проходной балл параметры версия replay повтор'],
 ['e_audit','Журнал изменений','журнал изменений изменение данных аудит история правок'],
 ['a_home','Обзор','обзор состояние плитки диск распознавание речи копия целостность'],
 ['a_users','Учётные записи','учётная запись пользователь логин пароль роль роли блокировка разблокировать отключить создать изменение данных фио'],
 ['a_groups','Группы и инструкторы','группы инструкторы назначить инструктора архив'],
 ['a_params','Параметры','параметры настройки регистрация экзамен только по назначению срок хранения блокировка входа место на диске контакты'],
 ['a_backup','Резервирование и целостность','резервная копия бэкап восстановление целостность файлов sha проверка хранение'],
 ['a_pd','Персональные данные','персональные данные пдн уведомление согласие запрос удаление выгрузка копия'],
 ['a_audit','Журнал изменений','журнал изменений изменение данных аудит история правок кто изменил']];
function searchBox(v){const side=v.querySelector('.side');if(!side||side.querySelector('.srch'))return;
 const avail=new Set(cabMenu().flatMap(g=>g[1].map(x=>x[0])));const label={};cabMenu().forEach(g=>g[1].forEach(x=>label[x[0]]=x[1]));
 const inp=el('input',{type:'search',class:'srch',placeholder:'Найти раздел…','aria-label':'Поиск по разделам кабинета'}),res=el('div',{class:'srres'});
 const norm=t=>t.toLowerCase().replace(/ё/g,'е');
 const go=k=>{inp.value='';res.innerHTML='';showTab('cab',k)};
 inp.oninput=()=>{res.innerHTML='';const q=norm(inp.value).split(/\s+/).filter(Boolean);if(!q.length)return;
  const hit=SEARCH.filter(x=>avail.has(x[0])&&q.every(w=>norm(x[1]+' '+x[2]).split(/\s+/).some(t=>t.startsWith(w)||(w.length>3&&t.includes(w)))));
  if(!hit.length){res.appendChild(el('div',{class:'note'},'Ничего не найдено'));return}
  hit.slice(0,6).forEach(x=>res.appendChild(el('button',{class:'sideb',onclick:()=>go(x[0])},label[x[0]]||x[1])))};
 inp.onkeydown=e=>{if(e.key==='Enter'){const b=res.querySelector('button');if(b)b.click()}};
 side.prepend(el('div',{class:'srbox'},inp,res))}

/* ---- версия 15.2: реплика «по времени тишины» (SEELONCE FEENEE, назначение канала 6) приходит через /api/live вместе с подсказкой «Обучения» ---- */
(function(){if(typeof liveEvent!=='function')return;const _le152=liveEvent;
 liveEvent=function(e){_le152(e);try{if(e&&e.code==='shore_query'&&e.data&&typeof e.data.hint==='string'&&typeof showHint==='function')showHint(e.data.hint)}catch(x){}}})();
