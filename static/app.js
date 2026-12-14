const $=id=>document.getElementById(id);
const R=[['VHF04','Питание, громкость, канал → журнал'],['VHF05','PTT: удерживать для передачи'],['VHF07','HIGH 25 Вт / LOW 0,5 Вт'],['VHF10','Канал 16; на 70 голос запрещён'],['VHF11','Двойное наблюдение и сканирование'],['DSC04','DISTRESS: крышка + 3 с удержания'],['DSC04a','Distress без GNSS не блокируется'],['DSC08','Потеря GNSS, ручной ввод'],['PROC01','После DSC distress — голос на 16'],['PROC03','Отмена ложного distress'],['DSC07','Журнал вызовов'],['UI01','Русский интерфейс, англ. панель + справка'],['UI02','Бренд на панели, метка «Учебный»'],['UI04','Статусы не только цветом, фокус и клавиши']];
const done={};$('rules').innerHTML=R.map(r=>`<li id="r-${r[0]}"><b>${r[0]}</b> ${r[1]}</li>`).join('');
const mark=id=>{if(!done[id]){done[id]=1;const el=$('r-'+id);if(el)el.classList.add('done')}};mark('UI02');mark('UI01');
const CH={6:'SAR, связь с судами/ЛА',13:'Безопасность, мостик–мостик',16:'Бедствие, срочность, вызов',70:'Только DSC · голос запрещён',12:'Порт (оп. службы)',9:'Вызов/рабочий',14:'Порт (оп. службы)',67:'Рабочий (безопасность)',72:'Межсудовой'};
const S={on:0,ch:16,hi:1,gnss:1,tx:0,dw:0,scan:0,menu:null,cur:0,leaf:null,dist:0,flap:0,mode:'Обучение',seq:0,calls:[],pos:'43°14.5′N 076°57.0′E',basePos:'43°14.5′N 076°57.0′E',busy:0};
const MENU=[
['Вызов DSC',[['Индивидуальный','ind','Адресат MMSI → категория routine → рабочий канал → отправка.'],['Групповой','dsc','Групповой вызов по групповому MMSI.'],['Всем судам','dsc','Категории safety / urgency для всех станций.'],['Срочность (PAN PAN)','urg','Urgency announcement на 70 с указанием рабочего канала, затем голос.'],['Безопасность (SECURITE)','saf','Safety на 70 всем судам с рабочим каналом, затем голос на рабочем канале.'],['Запрос позиции','dsc','Запрос местоположения у другой станции.'],['Тест-вызов','test','Проверка без отправки distress.']]],
['Бедствие',[['Distress: характер + позиция','info','Выбор характера бедствия, позиция и UTC, затем защищённая отправка.'],['Undesignated distress','und','Быстрая отправка без заполнения всех полей.'],['Отмена своего distress','cancel','Остановка повторов, self-cancel, затем голосовая отмена.']]],
['Журналы',[['Принятые вызовы','log','Список принятых DSC и непрочитанные.'],['Отправленные вызовы','log','Список отправленных DSC.'],['Повтор принятой речи','replay','Последнее принятое голосовое сообщение .']]],
['Адресная книга',[['Список станций','info','Создание, просмотр, выбор MMSI.'],['Новая запись','info','Проверка формата MMSI: MID 436 + 6 цифр.']]],
['Радио',[['Мощность HI/LO','pwr','25 Вт / 0,5 Вт.'],['Двойное наблюдение','dw','16 + выбранный канал.'],['Сканирование','scan','Каналы в памяти, приоритет 16.'],['Дежурный приём 70','info','Работает независимо от голосового канала.']]],
['Судовые данные',[['Позиция и UTC','posm','Ручной ввод при потере GNSS.'],['MMSI и позывной','ship','Только чтение во время экзамена.'],['Источник GNSS','gn','Авто / вручную, возраст данных.']]],
['Экран и звук',[['Яркость и контраст','info','Регулятор DIM на панели.'],['Громкость и SQL','info','Регуляторы VOL и SQL на панели.'],['Оповещения','info','Допустимые настройки, обязательные не отключаются.']]],
['Проверки',[['Самопроверка','test','Безопасная проверка станции.'],['Сведения об аппарате','info','Версия профиля, бренд, сборка.']]]];
const utc=()=>new Date().toISOString().slice(11,19)+' UTC';
function snap(){return{on:S.on?1:0,hi:S.hi?1:0,ch:S.ch,gnss:S.gnss?1:0,dw:S.dw?1:0,scan:S.scan?1:0,dist:S.dist?1:0,busy:S.busy?1:0}}
function send(t,code,data){if(!A.attempt)return;const hs=S.hseq=(S.hseq||0)+1;api('/api/attempts/'+A.attempt+'/events',{method:'POST',body:JSON.stringify({text:t,channel:S.ch,client_ts:new Date().toISOString(),code:code||null,data:Object.assign({st:snap()},data||{})})}).then(r=>{if(r&&'hint' in r&&hs===S.hseq)showHint(r.hint);if(r&&r.incoming)rx(r.incoming)}).catch(()=>{})}
function log(t,code,data){send(t,code,data);S.seq++;const d=document.createElement('div');d.textContent=String(S.seq).padStart(3,'0')+' '+utc().slice(0,8)+' '+t;$('log').prepend(d)}
function hint(t){$('hint').textContent=S.mode==='Обучение'&&!S.inAtt&&!S.logged?'Подсказка: '+t:''}
function draw(){const L=$('lcd');L.className='lcd'+(S.on?'':' off');L.style.opacity=S.on?$('dim').value/10:1;
if(!S.on){L.innerHTML='';return}
let h='';const st=S.dist?'<span class="alert">DISTRESS · '+(S.dist<2?'отправлен':'повтор')+'</span>':S.tx?'<span class="bar">TX</span>':'<span class="bar">RX</span>';
h+=`<div class="row"><span>${st} ${S.hi?'HI 25W':'LO 0.5W'}</span><span>${S.gnss?'GNSS ОК':'<span class="alert">NO GNSS</span>'}</span></div>`;
if(S.dscFault)h+='<div class="bar" style="'+L1+'">DSC ОТКАЗ · вызовы DSC недоступны</div>';
if(S.menu&&S.urg){h+=urgHtml()}
else if(S.menu&&S.leaf){h+=`<div class="bar">${S.leaf[0]}</div><div style="margin-top:6px;font-size:20px">${S.leaf[2]}</div><div class="bar" style="margin-top:6px">BACK — назад</div>`}
else if(S.menu){const m=S.menu.list;h+=`<div class="bar">${S.menu.title}</div><ul>`+m.map((x,i)=>`<li class="${i===S.cur?'sel':''}" data-i="${i}">${x[0]}</li>`).join('')+'</ul>'}
else{const n=String(S.ch).padStart(2,'0');h+=`<div class="big">${n}</div><div>${CH[S.ch]||'Рабочий канал (план Appx 18)'}</div><div>${S.dw?'DW 16+'+n+' ':''}${S.scan?'SCAN ':''}${S.busy&&S.ch===16?'BUSY · канал занят':''}</div><div class="row"><span>${S.pos}</span><span>${utc()}</span></div>`;
if(S.urgSent)h+='<div style="'+L1+'">'+(S.urgCat||'URGENCY')+' отправлен · раб. канал '+S.urgSent+'</div>';if(S.rx&&S.rx.ch===S.ch)h+='<div class="bar" style="'+L1+'">◄ ПРИЁМ CH'+S.rx.ch+' · '+esc(S.rx.from||'')+'</div>'}
h+='<div class="sim">Учебный симулятор · MARINE BOLASHAK</div>';L.innerHTML=h;
L.querySelectorAll('li').forEach(li=>li.onclick=()=>{if(S.urg)S.urg.row=+li.dataset.i;else S.cur=+li.dataset.i;ent()})}
function setCh(n,quiet){if(!S.on)return;S.ch=((n-1+89)%89)+1;if(quiet){draw();return}if(S.scan){S.scan=0;$('scan').setAttribute('aria-pressed',false);log('Сканирование ВЫКЛ (выбран канал '+S.ch+')','scan',{on:0,by:'channel'});mark('VHF11')}log('Канал '+S.ch,'channel',{ch:S.ch});mark('VHF04');if(S.ch===70)hint('канал 70 только для DSC, голос запрещён.');else hint('16 — быстрый доступ (кнопка 16).');draw()}
function pw(){S.on=!S.on;$('pwr').setAttribute('aria-pressed',S.on);mark('UI04');log(S.on?'Питание ВКЛ, загрузка':'Питание ВЫКЛ (журнал сохранён)','power',{on:S.on?1:0});mark('VHF04');if(!S.on){S.menu=null;S.leaf=null}hint(S.on?'выберите канал 16 и удерживайте PTT.':'включите станцию кнопкой PWR.');draw()}
function toggle(id,key,txt,rule){if(!S.on)return;S[key]=!S[key];$(id).setAttribute('aria-pressed',!!S[key]);if(key==='dw'&&S.dw){S.scan=0;$('scan').setAttribute('aria-pressed',false)}if(key==='scan'&&S.scan){S.dw=0;$('dw').setAttribute('aria-pressed',false)}log(txt+(S[key]?' ВКЛ':' ВЫКЛ'),key,{on:S[key]?1:0});mark(rule);draw()}
function hl(){if(!S.on)return;S.hi=!S.hi;$('hl').setAttribute('aria-pressed',!S.hi);log('Мощность '+(S.hi?'HIGH 25 Вт':'LOW 0,5 Вт'));mark('VHF07');draw()}
function gn(){if(!S.on)return;if(S.gnssFault){log('GNSS: приёмник неисправен, позиции нет','gnss',{ok:0});mark('DSC08');hint('GNSS неисправен: введите позицию вручную (МЕНЮ → Судовые данные → Позиция и UTC).');draw();return}S.gnss=!S.gnss;$('gnss').setAttribute('aria-pressed',S.gnss);S.pos=S.gnss?S.basePos:'ручной ввод: нет данных';log(S.gnss?'GNSS восстановлен':'GNSS потерян, позиция устарела','gnss',{ok:S.gnss?1:0});mark('DSC08');hint(S.gnss?'GNSS в норме.':'введите позицию вручную (МЕНЮ → Судовые данные) — distress всё равно доступен.');draw()}
function openMenu(){if(!S.on)return;S.menu={title:'МЕНЮ',list:MENU,root:1,parent:null};S.cur=0;S.leaf=null;draw()}
function ent(){if(!S.on||!S.menu)return;if(S.urg){urgEnt();return}const it=S.menu.list[S.cur];if(!it)return;log('ENT: '+S.menu.title+' → '+it[0],'ent',{item:it[0],menu:S.menu.title});
if(typeof it[1]==='object'){S.menu={title:it[0],list:it[1],parent:S.menu};S.cur=0;draw();return}
const t=it[1];if(t==='ind'){S.urg={row:0,addr:0,wi:0,ind:1,ci:0,ai:0,wi:UCH.indexOf(72)};draw();return}if(t==='urg'){S.urg={row:0,addr:0,wi:0};draw();return}if(t==='saf'){S.urg={row:0,addr:0,wi:0,cat:'safety'};draw();return}S.leaf=it;
if(t==='dsc'){S.calls.push(it[0]);log('DSC: '+it[0]+' (макет, без отправки)');mark('DSC07')}
if(t==='und')sendDist(1);if(t==='cancel')cancelDist();if(t==='pwr')hl();if(t==='dw')toggle('dw','dw','Двойное наблюдение','VHF11');if(t==='scan')toggle('scan','scan','Сканирование','VHF11');
if(t==='posm'){posForm()}
if(t==='gn')gn();if(t==='ship')shipData(it);if(t==='replay')replayRx(it);if(t==='test'){log(it[0]+': выполнено, distress не отправлялся')}
if(t==='log'){S.leaf=[it[0],t,it[2]+' Записей: '+S.calls.length+'.'];mark('DSC07')}
draw()}
function back(){if(S.urg){S.urg=null;draw();return}if(S.leaf){S.leaf=null}else if(S.menu&&S.menu.parent)S.menu=S.menu.parent;else S.menu=null;draw()}
function nav(d){if(S.urg){S.urg.row=(S.urg.row+d+4)%4;draw();return}if(S.menu&&!S.leaf){S.cur=(S.cur+d+S.menu.list.length)%S.menu.list.length;draw()}}
let tx;function ptt(on){if(!S.on)return;if(on){if(S.ch===70){hint('PTT на канале 70 не создаёт голосового сообщения.');log('PTT на CH70 отклонён: голос запрещён','ptt_blocked',{ch:70});mark('VHF10');return}
S.tx=1;$('ptt').classList.add('on');$('ptt').setAttribute('aria-pressed',true);log('TX начат, CH'+S.ch+(S.hi?' 25 Вт':' 0,5 Вт'),'ptt_on',{ch:S.ch});mark('VHF05');if(S.dist&&S.ch===16)mark('PROC01');clearTimeout(tx);tx=setTimeout(()=>ptt(0),60000)}
else if(S.tx){S.tx=0;$('ptt').classList.remove('on');$('ptt').setAttribute('aria-pressed',false);log('TX окончен, приём','ptt_off',{ch:S.ch});clearTimeout(tx)}draw()}
function flap(){S.flap=!S.flap;$('flap').setAttribute('aria-pressed',S.flap);$('flap').textContent='Крышка DISTRESS: '+(S.flap?'открыта':'закрыта');$('dist').disabled=!S.flap;hint(S.flap?'удерживайте красную кнопку 3 секунды.':'крышка закрыта.')}
let dt,t0;function dStart(){if(!S.on||!S.flap)return;t0=Date.now();const p=$('dprog');dt=setInterval(()=>{const k=Math.min(1,(Date.now()-t0)/3000);p.style.width=k*100+'%';if(k>=1){dStop(1);sendDist(0)}},60)}
function dStop(ok){clearInterval(dt);$('dprog').style.width=0;if(dt&&!ok&&t0&&Date.now()-t0<3000&&S.on&&S.flap){log('Удержание <3 с: подготовка отменена, нажатия не суммируются')}t0=0}
function sendDist(und){if(!S.on)return;if(S.dscFault){log('DISTRESS не отправлен: DSC неисправен','distress_blocked',{und:und?1:0});hint('DSC неисправен. И это срочность, а не бедствие: DISTRESS здесь не нужен.');return}S.dist=1;log((und?'Undesignated ':'')+'DSC DISTRESS отправлен на CH70'+(S.gnss?'':' (без GNSS)'),'distress_sent',{und:und?1:0,gnss:S.gnss?1:0});mark('DSC04');if(und||!S.gnss)mark('DSC04a');mark('DSC07');hint('теперь канал 16, PTT, MAYDAY ×3, идентификация, позиция, характер бедствия.');setTimeout(()=>{if(S.dist){S.dist=2;log('Автоповтор DISTRESS');draw()}},4000);draw()}
function cancelDist(){if(!S.dist){log('Отмена: активного distress нет');return}S.dist=0;log('Distress отменён: повторы остановлены, self-cancel','distress_cancel',{own:1});mark('PROC03');hint('передайте голосовую отмену на канале 16 и продолжайте слушать.');draw()}
$('pwr').onclick=pw;/* кнопки канала: короткое нажатие — шаг, удержание — быстрая перемотка (чем дольше держите, тем быстрее) */
function holdStep(btn,d){let t=null,n=0,moved=0;const fin=()=>{clearTimeout(t);t=null;if(moved){moved=0;setCh(S.ch)}};
 const run=()=>{moved=1;setCh(S.ch+d*(n>25?5:n>12?2:1),true);n++;t=setTimeout(run,n>25?45:n>12?70:130)};
 btn.addEventListener('pointerdown',e=>{if(e.button>0)return;e.preventDefault();n=0;moved=0;setCh(S.ch+d);n=1;t=setTimeout(()=>{if(t!==null)run()},420)});
 ['pointerup','pointerleave','pointercancel'].forEach(ev=>btn.addEventListener(ev,fin));
 btn.addEventListener('click',e=>{if(e.detail===0)setCh(S.ch+d)});btn.style.touchAction='none'}
holdStep($('chu'),1);holdStep($('chd'),-1);$('c16').onclick=()=>setCh(16);
$('hl').onclick=hl;$('dw').onclick=()=>toggle('dw','dw','Двойное наблюдение','VHF11');$('scan').onclick=()=>toggle('scan','scan','Сканирование','VHF11');$('gnss').onclick=gn;
$('menu').onclick=openMenu;$('up').onclick=()=>nav(-1);$('dn').onclick=()=>nav(1);$('ent').onclick=ent;$('back').onclick=back;
$('call').onclick=()=>{if(S.on){openMenu();log('Открыто меню DSC-вызова')}};
$('ptt').onpointerdown=e=>{e.preventDefault();ptt(1)};$('ptt').onpointerup=()=>ptt(0);$('ptt').onpointerleave=()=>ptt(0);
window.addEventListener('blur',()=>ptt(0));
$('flap').onclick=flap;$('dist').onpointerdown=dStart;$('dist').onpointerup=()=>dStop(0);$('dist').onpointerleave=()=>dStop(0);
['vol','sql','dim'].forEach(i=>$(i).oninput=()=>{if(i==='vol'||i==='sql'){log((i==='vol'?'Громкость ':'SQL ')+$(i).value);mark('VHF04')}draw()});
function setMode(m){document.querySelectorAll('.modes button').forEach(x=>x.setAttribute('aria-pressed',x.dataset.m===m));S.mode=m}
document.querySelectorAll('.modes button').forEach(b=>b.onclick=()=>{if(S.inAtt)return;setMode(b.dataset.m);log('Режим: '+S.mode);hint(S.mode==='Обучение'?'подсказки включены.':'')});
let held=0;document.addEventListener('keydown',e=>{if(e.target.tagName==='INPUT'||e.target.tagName==='SELECT')return;mark('UI04');if(e.code==='Space'){e.preventDefault();if(!held){held=1;ptt(1)}}else if(e.key==='ArrowRight')setCh(S.ch+1);else if(e.key==='ArrowLeft')setCh(S.ch-1);else if(e.key==='1')setCh(16);else if(e.key==='m')openMenu();else if(e.key==='Enter'&&!(e.target.tagName==='BUTTON'))ent();else if(e.key==='Escape')back();else if(e.key==='ArrowDown'&&S.menu){e.preventDefault();nav(1)}else if(e.key==='ArrowUp'&&S.menu){e.preventDefault();nav(-1)}});
document.addEventListener('keyup',e=>{if(e.code==='Space'){held=0;ptt(0)}});
setInterval(()=>{if(S.on&&!S.menu)draw()},1000);hint('включите станцию кнопкой PWR.');draw();

/* ---- S05: форма DSC «Срочность (PAN PAN)», неисправность DSC, приём ответа берега ---- */
const UCH=[6,8,9,10,13,16,67,69,72,73,77];
const esc=s=>String(s).replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function urgRows(){const u=S.urg;return[u.cat==='safety'?'Категория: SAFETY (безопасность)':'Категория: URGENCY (срочность)','Адресат: '+(u.addr?'береговая '+(S.coast||'(не задана)'):'ВСЕ СУДА (all ships)'),'Рабочий канал: '+String(UCH[u.wi]).padStart(2,'0')+' (ENT — следующий)','ОТПРАВИТЬ на CH70']}
function urgHtml(){return'<div class="bar">DSC · '+(S.urg.cat==='safety'?'Безопасность (SECURITE)':'Срочность (PAN PAN)')+'</div><ul>'+urgRows().map((x,i)=>`<li class="${i===S.urg.row?'sel':''}" data-i="${i}">${esc(x)}</li>`).join('')+'</ul><div class="bar" style="margin-top:6px">▲▼ строка · ENT изменить · BACK выход</div>'}
function urgEnt(){const u=S.urg;if(u.row===1)u.addr=u.addr?0:1;else if(u.row===2)u.wi=(u.wi+1)%UCH.length;else if(u.row===3){urgSend();return}draw()}
function urgSend(){const u=S.urg;S.urg=null;S.menu=null;S.leaf=null;
 if(S.dscFault){log('DSC URGENCY не отправлен: DSC неисправен','urgency_blocked',{});hint('DSC недоступен: объявите PAN PAN голосом на канале 16.');draw();return}
 const w=UCH[u.wi],a=u.addr?'coast':'all',sf=u.cat==='safety',K=sf?'SAFETY':'URGENCY';S.urgSent=w;S.urgCat=K;S.calls.push((sf?'Safety':'Urgency')+', раб. канал '+w);
 log('DSC '+K+' ('+(a==='all'?'всем судам':'береговой '+(S.coast||''))+') отправлен на CH70, рабочий канал '+w,sf?'safety_sent':'urgency_sent',{addr:a,wch:w});mark('DSC07');mark('PROC05');
 hint('перейдите на рабочий канал '+w+' и передайте '+(sf?'SECURITE':'PAN PAN')+' голосом.');draw()}
const L1='font-size:18px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis';
function rx(m){S.rx=m;S.seq++;const d=document.createElement('div');d.textContent=String(S.seq).padStart(3,'0')+' '+utc().slice(0,8)+' ПРИЁМ CH'+m.ch+': '+m.text;$('log').prepend(d);
 let p=$('t-rx');if(!p){p=document.createElement('p');p.id='t-rx';p.className='note';$('t-hint').before(p)}
 p.textContent='Принято по радио, CH'+m.ch+': «'+m.text+'»'+(m.ru?' ('+m.ru+')':'');say(m.text);if($('scn').value==='S05')mark('PROC05');draw()}
function say(t){try{if(!window.speechSynthesis||!S.on)return;const u=new SpeechSynthesisUtterance(t);u.lang='en-GB';u.rate=0.9;u.volume=$('vol').value/10;speechSynthesis.cancel();speechSynthesis.speak(u)}catch(e){}}
function clearExtras(){S.flap=0;$('flap').setAttribute('aria-pressed',false);$('flap').textContent='Крышка DISTRESS: закрыта';$('dist').disabled=true;S.menu=null;S.leaf=null;S.dscFault=0;S.gnssFault=0;S.urg=null;S.urgSent=0;S.rx=null;S.dist=0;S.busy=0;S.busyS=0;S.busyDone=0;S.shipInfo=null;const p=$('t-rx');if(p)p.remove();try{speechSynthesis.cancel()}catch(e){}draw()}
function updVar(){let w=$('varw');
 if(!w){w=document.createElement('label');w.id='varw';w.innerHTML='Вариант (набор данных и ветвь) <select id="var"></select><span id="varnote"></span>';$('scn').parentNode.after(w)}
 const sc=(A.scList||[]).find(s=>s.id===$('scn').value),vs=sc&&sc.variants&&sc.variants.length?sc.variants:null;
 w.style.display=vs&&S.mode!=='Теор. экзамен'?'':'none';if(!vs)return;
 const sel=$('var'),exam=S.mode==='Практ. экзамен',free=S.mode==='Свободная практика',key=sc.id+(free?'/free':'');
 if(sel.dataset.sid!==key){sel.innerHTML='';if(free){const o=document.createElement('option');o.value='random';o.textContent='Случайный вариант (как на экзамене)';sel.appendChild(o)}vs.forEach(v=>{const o=document.createElement('option');o.value=v.id;o.textContent=v.label;sel.appendChild(o)});sel.dataset.sid=key}
 sel.disabled=exam||!!A.attempt;$('varnote').textContent=exam?'В экзамене вариант выбирается случайно.':''}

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
    if(d.result){$('task').hidden=true;showResult(d.result,d.attempt.mode)}else{$('result').hidden=true;if(d.scenario)showTask(d.scenario);else $('task').hidden=true}}
  catch(e){authMsg(e.message)}
}
function renderAuth(hist){
  const on=!!A.user;$('auth-out').hidden=on;$('auth-in').hidden=!on;S.logged=on;if(on)$('hint').textContent='';
  if(!on)return;
  $('who').textContent=A.user.full_name||A.user.username;
  $('att').textContent=A.attempt?'попытка №'+A.attempt+' идёт':'попытка не начата';
  $('start').disabled=!!A.attempt;$('finish').disabled=!A.attempt;$('scn').disabled=!!A.attempt;S.inAtt=!!A.attempt;if(S.inAtt)$('hint').textContent='';updVar();modeUi();
  if(hist){const ul=$('hist');ul.innerHTML='';hist.forEach(a=>{const li=document.createElement('li');
    li.style.cursor='pointer';li.title='Показать журнал этой попытки';li.onclick=()=>showAttempt(a.id);li.textContent='№'+a.id+' · '+a.scenario_id+' · '+a.mode+' · '+a.started_at.replace('T',' ').slice(0,16)+' · '+({in_progress:'идёт',finished:'завершена',abandoned:'прервана'}[a.status]||a.status);ul.appendChild(li)})}
}
async function loadMe(showLog){
  try{const d=await api('/api/me');A.user=d.user;A.attempt=d.active_attempt;S.exam=d.active_exam||null;S.examAt=Date.now();const act=(d.attempts||[]).find(a=>a.id===d.active_attempt);if(act)setMode(act.mode);renderAuth(d.attempts);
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
const PL={ship_name:'Судно',callsign:'Позывной',mmsi:'MMSI',position_text:'Положение',time_utc:'Время (UTC)',people_on_board:'Людей на борту',incident:'Что случилось',coast_station:'Береговая станция',work_channel:'Разрешённый рабочий канал',dsc_state:'Состояние DSC',alert_time:'Время ложного сигнала (UTC)',gnss_state:'GNSS'};
function showHint(h){if(S.tx&&A.attempt)return;  /* пока удерживается PTT, прежняя подсказка и образец остаются; новая придёт после отпускания */
 $('t-hint').textContent=h?('Подсказка: '+h):''}
function showTask(sc){
  $('result').hidden=true;$('task').hidden=false;
  $('t-title').textContent=sc.title;$('t-cond').textContent=sc.condition;
  const dl=$('t-par');dl.innerHTML='';
  Object.keys(PL).forEach(k=>{if(sc.parameters&&sc.parameters[k]!==undefined){
    const dt=document.createElement('dt');dt.textContent=PL[k];const dd=document.createElement('dd');dd.textContent=sc.parameters[k];dl.appendChild(dt);dl.appendChild(dd)}});
}
function applyScenario(sc){
  const i=sc.initial_state||{};
  S.on=i.power==='on'?1:0;S.ch=i.channel||16;S.gnss=i.gnss==='ok'?1:0;S.hi=1;S.tx=0;S.dw=i.dw==='on'?1:0;S.scan=i.scan==='on'?1:0;S.busy=0;S.busyDone=0;S.busyS=i.busy16_s||0;S.shipInfo=sc.parameters||{};S.dist=i.distress_active?2:0;S.flap=0;S.menu=null;S.leaf=null;S.calls=[];S.dscFault=i.dsc==='fault'?1:0;S.urg=null;S.urgSent=0;S.rx=null;S.coast=(sc.parameters&&sc.parameters.coast_station)||'';S.gnssFault=i.gnss==='fault'?1:0;
  if(sc.parameters&&sc.parameters.position_display){S.basePos=sc.parameters.position_display;S.pos=S.basePos}
  if(S.gnssFault)S.pos='нет позиции GNSS';
  $('pwr').setAttribute('aria-pressed',!!S.on);$('gnss').setAttribute('aria-pressed',!!S.gnss);
  ['dw','scan','hl'].forEach(x=>$(x).setAttribute('aria-pressed',x==='hl'?false:!!S[x]));
  $('flap').setAttribute('aria-pressed',false);$('flap').textContent='Крышка DISTRESS: закрыта';$('dist').disabled=true;
  draw();
}
function showResult(r,mode){
  $('result').hidden=false;
  let rm=$('res-mode');if(!rm){rm=document.createElement('p');rm.id='res-mode';rm.className='note';$('res-score').before(rm)}
  rm.textContent=RES_MODE[mode]||mode||'';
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
  A.scList=list;updVar();
}
async function startAttempt(){
  if(S.mode==='Практ. экзамен'){startExam();return}
  try{const id=$('scn').value||'S03';
    const d=await api('/api/attempts',{method:'POST',body:JSON.stringify({scenario_id:id,mode:S.mode,variant:($('varw')&&$('varw').style.display!=='none')?$('var').value:null})});
    A.attempt=d.id;resetLog();clearExtras();applyScenario(d.scenario);showTask(d.scenario);showHint(d.hint);
    log('Попытка №'+d.id+' начата, сценарий '+id+', режим «'+S.mode+'»','attempt_start',{});authMsg('');await loadMe()}
  catch(e){authMsg(e.message)}
}
async function finishAttempt(){
  if(!A.attempt)return;
  try{log('Попытка №'+A.attempt+' завершена','attempt_finish',{});const id=A.attempt;
    await new Promise(r=>setTimeout(r,400));
    const d=await api('/api/attempts/'+id+'/finish',{method:'POST'});if(d.next||d.exam_result){examAfter(d);return}A.attempt=null;resetLog();clearExtras();authMsg('');
    $('task').hidden=true;if(d.result)showResult(d.result,S.mode);await loadMe()}
  catch(e){authMsg(e.message)}
}
async function logout(){try{if(A.attempt&&!S.exam)await api('/api/attempts/'+A.attempt+'/finish',{method:'POST'})}catch(e){}try{localStorage.removeItem('mbtoken')}catch(e){}location.reload()}
$('login').onclick=()=>authDo('login');$('reg').onclick=()=>authDo('register');
$('again').onclick=()=>{$('result').hidden=true;startAttempt()};$('res-close').onclick=()=>{$('result').hidden=true};
$('start').onclick=startAttempt;$('finish').onclick=finishAttempt;$('logout').onclick=logout;
loadScenarios();
$('scn').addEventListener('change',()=>{if(!A.attempt)clearExtras();updVar()});
document.querySelectorAll('.modes button').forEach(b=>b.addEventListener('click',()=>{updVar();modeUi()}));
if(A.token)loadMe(true);

/* ---- Режимы: пояснение, блокировка во время попытки, свободная практика без подсказок ---- */
const MODE_NOTE={'Обучение':'тренировка с пошаговыми подсказками в карточке задания.','Свободная практика':'самопроверка без подсказок. Результат будет показан, но попытка не зачётная.','Теор. экзамен':'тест по теории (30 вопросов, 40 минут) в разработке, банк вопросов готовится.','Практ. экзамен':'без подсказок, вариант сценария выбирается случайно.'};
const RES_MODE={'Обучение':'Обучение · тренировка с подсказками','Свободная практика':'Свободная практика · самопроверка, попытка не зачётная','Практ. экзамен':'Практ. экзамен · зачёт: от 80 баллов из 100 и без критических ошибок'};
function modeUi(){if($('auth-in').hidden)return;
 let n=$('modenote');if(!n){n=document.createElement('p');n.id='modenote';n.className='note';$('scn').parentNode.before(n)}
 n.textContent='Режим «'+S.mode+'»: '+MODE_NOTE[S.mode];
 const theory=S.mode==='Теор. экзамен'&&!A.attempt;$('start').disabled=!!A.attempt||theory;
 document.querySelectorAll('.modes button').forEach(b=>b.disabled=!!A.attempt);
 $('rules').closest('.card').hidden=!!A.attempt&&S.mode!=='Обучение'}
modeUi();
const vh=document.querySelector('#auth h2');if(vh)vh.textContent='Кадет · версия 12.2';


/* ---- S01 (версия 12): занятость канала 16, судовые данные по ENT, повтор принятой речи ---- */
Object.assign(PL,{call_channel:'Канал вызова береговой станции',task_message:'Что передать'});
function shipData(it){const p=S.shipInfo||{};
 S.leaf=[it[0],'ship',p.ship_name?(p.ship_name+' · позывной '+(p.callsign||'не задан')+' · MMSI '+(p.mmsi||'не задан')):'Судовые данные задаются сценарием: начните попытку.'];
 log('Судовые данные: MMSI и позывной проверены','ship_data',{});mark('DSC01')}
function replayRx(it){if(replayOff())return;const m=S.rx;
 S.leaf=[it[0],'replay',m?('CH'+m.ch+' · '+(m.from||'')+': '+m.text):'Принятых голосовых сообщений нет.'];
 log('Повтор принятой речи'+(m?' (CH'+m.ch+')':': записей нет'),'replay',{ch:m?m.ch:null});if(m)say(m.text)}
/* кнопка REPLAY: станция повторяет последнее принятое голосовое сообщение */
function replayOff(){if(S.exam&&typeof A!=='undefined'&&A.cfg&&A.cfg.exam_replay===0){logLocal('REPLAY: в этом экзамене повтор принятой речи отключён профилем экзамена');return true}return false}
function replayBtn(){if(!S.on||replayOff()){return}if(!A.attempt){authMsg('Начните упражнение: повторять пока нечего');return}const m=S.rx;
 if(!m){logLocal('REPLAY: принятых сообщений ещё нет');return}
 log('REPLAY: повтор принятой речи (CH'+m.ch+')','replay',{ch:m.ch});logLocal('ПРИЁМ (повтор) CH'+m.ch+': '+m.text);say(m.text)}
$('rpl').onclick=replayBtn;
/* занятость: когда станция впервые стоит на 16 без сканирования, на канале идёт чужой обмен busy16_s секунд */
function busyTick(){if(!A.attempt||!S.busyS)return;
 if(!S.busy&&!S.busyDone&&S.on&&S.ch===16&&!S.scan){S.busy=1;S.busyEnd=Date.now()+S.busyS*1000;log('ПРИЁМ CH16: идёт чужой радиообмен, канал занят','busy',{on:1});draw()}
 else if(S.busy&&Date.now()>=S.busyEnd){S.busy=0;S.busyDone=1;log('CH16: чужой обмен закончен, канал свободен','busy',{on:0});mark('VHF09');draw()}}
setInterval(busyTick,500);

/* ---- Речь (Whisper): запись микрофона, пока удерживается PTT, отправка на сервер, текст в журнал ---- */
const SP={stream:null,rec:null,chunks:[],t0:0,pending:[],asked:0,warned:0,lineQ:[]};
async function micInit(){if(SP.stream||SP.asked)return SP.stream;SP.asked=1;
 try{SP.stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true}})}
 catch(e){logLocal('Микрофон недоступен: разрешите доступ к микрофону в браузере (значок слева от адреса) и обновите страницу')}
 return SP.stream}
function logLocal(t){S.seq++;const d=document.createElement('div');d.textContent=String(S.seq).padStart(3,'0')+' '+utc().slice(0,8)+' '+t;$('log').prepend(d);return d}
function setLine(d,t){if(!d)return logLocal(t);const h=d.textContent.slice(0,13);d.textContent=h+t;return d}
function recStart(){if(!A.attempt||!SP.stream||!window.MediaRecorder||(SP.rec&&SP.rec.state==='recording'))return;
 SP.chunks=[];SP.t0=Date.now();const att=A.attempt;
 try{SP.rec=new MediaRecorder(SP.stream)}catch(e){return}
 SP.rec.ondataavailable=e=>{if(e.data&&e.data.size)SP.chunks.push(e.data)};
 SP.rec.onstop=()=>{const ms=Date.now()-SP.t0;const type=(SP.rec&&SP.rec.mimeType)||'audio/webm';const blob=new Blob(SP.chunks,{type});const line=SP.lineQ.shift();
  if(ms<400||!blob.size){if(line)line.remove();return}  // случайное короткое нажатие не отправляем
  SP.pending.push(sendSpeech(att,blob,ms,line))};
 SP.rec.start()}
function recStop(){if(SP.rec&&SP.rec.state==='recording')SP.rec.stop()}
async function sendSpeech(att,blob,ms,line){
 const h={'Content-Type':blob.type};if(A.token)h.Authorization='Bearer '+A.token;
 try{const r=await fetch('/api/attempts/'+att+'/speech?ms='+ms,{method:'POST',headers:h,body:blob});const d=await r.json().catch(()=>({}));
  if(!r.ok){setLine(line,'ВЫ · речь не сохранена: '+(typeof d.detail==='string'?d.detail:'код '+r.status));return}
  if(d.error){setLine(line,'ВЫ · речь записана, но не распознана: '+d.error);if(!SP.warned)SP.warned=1;return}
  setLine(line,'ВЫ · CH'+d.ch+': «'+(d.text||'…')+'»'+(d.confidence!=null?' · уверенность '+Math.round(d.confidence*100)+'%':'')+(d.review?' · требуется проверка':''))}
 catch(e){setLine(line,'ВЫ · речь не отправлена: нет связи с сервером')}}
const _pttBase=ptt;
ptt=function(on){const was=S.tx;_pttBase(on);
 if(on&&S.tx&&!was){if(SP.stream)recStart();else micInit().then(()=>{if(S.tx)recStart()})}
 else if(!on&&was&&!S.tx){if(A.attempt&&SP.rec&&SP.rec.state==='recording')SP.lineQ.push(logLocal('ВЫ · CH'+S.ch+': передача завершена, распознаю речь…'));recStop()}};
$('start').addEventListener('click',()=>{micInit()});
const _finishBase=finishAttempt;
finishAttempt=async function(){recStop();await new Promise(r=>setTimeout(r,300));await Promise.allSettled(SP.pending);SP.pending=[];return _finishBase()};
$('finish').onclick=finishAttempt;
const _showResultBase=showResult;
/* результат из 100: панель (кнопки) + речь (voice_rules на сервере); пункт «на проверке» не даёт баллов, но и не ноль */
function resLi(ul,cls,title,note){const li=document.createElement('li');li.className='it '+cls;const b=document.createElement('b');b.textContent=title;li.appendChild(b);
 if(note){const p=document.createElement('span');p.textContent=note;li.appendChild(p)}ul.appendChild(li);return li}
showResult=function(r,mode){_showResultBase(r,mode);const sp=r.speech;if(!Array.isArray(sp))return;const ul=$('res-items');
 const v=r.voice;let vd=$('res-verdict');if(vd)vd.remove();$('res-score').classList.remove('neutral');
 if(v&&'total' in r){
  $('res-score').textContent='Итого: '+r.total+' из '+r.total_max;$('res-score').classList.add('neutral');
  vd=document.createElement('div');vd.id='res-verdict';const key=r.verdict_key||'review';vd.className='verdict '+key;
  const t=document.createElement('div');t.className='vt';t.textContent=r.verdict_title||(r.verdict||'').toUpperCase();
  const why=document.createElement('div');why.className='vr';why.textContent=(r.verdict_reason?'Причина: '+r.verdict_reason:'')+(mode==='Практ. экзамен'?'':' · тренировка, попытка не зачётная (оценка по критериям экзамена)');
  const sub=document.createElement('div');sub.className='vs';sub.textContent='Действия на панели: '+r.earned+' из '+r.max_auto+' · речь: '+v.earned+' из '+v.max+(r.review_points?' · на проверке: '+r.review_points:'');
  vd.appendChild(t);vd.appendChild(why);vd.appendChild(sub);$('res-score').after(vd);
  $('res-note').textContent=(v.note||'')+' '+(r.draft_note||'');
  const lab={ok:'✔ верно',partial:'◐ частично',fail:'✘ не выполнено',review:'? требуется проверка'};let grp='';
  const h=document.createElement('li');h.className='grp';h.textContent='Речь · '+v.earned+' из '+v.max;ul.appendChild(h);
  (v.items||[]).forEach(it=>{if(it.group!==grp){grp=it.group;const g=document.createElement('li');g.className='grp sub';g.textContent=grp;ul.appendChild(g)}
   const li=resLi(ul,it.status==='review'?'partial':it.status,lab[it.status]+' · '+it.earned+'/'+it.points+' · '+it.title,'');
   const ev=(cls,label,text)=>{const d=document.createElement('div');d.className='ev '+cls;const l=document.createElement('i');l.textContent=label;d.appendChild(l);d.appendChild(document.createTextNode(text));li.appendChild(d)};
   if(it.said&&it.said.length)it.said.forEach(q=>ev('q','Сказано: ',q));else if(Array.isArray(it.said))ev('q none','Сказано: ','— в распознанной речи этого нет');
   if(it.found)ev('f','Найдено: ',it.found);
   ev('n','Оценка: ',it.note)});
  (v.critical||[]).forEach(c=>{if(!(r.critical||[]).some(x=>x.id===c.id))resLi(ul,'fail','✘ Критическая ошибка · '+c.title,c.note)});
 }else $('res-note').textContent='Ещё '+r.voice_max+' баллов из '+r.total_max+' за речь: эта попытка завершена до подключения оценки речи. '+(r.draft_note||'');
 const h2=document.createElement('li');h2.className='grp';h2.textContent='Распознанная речь (полностью)';ul.appendChild(h2);
 if(!sp.length)resLi(ul,'','Записей речи нет.','');
 sp.forEach((s,i)=>resLi(ul,s.review?'partial':'','Передача '+(i+1)+' · CH'+s.ch+(s.confidence!=null?' · уверенность '+Math.round(s.confidence*100)+'%':'')+(s.review?' · требуется проверка':''),
  s.error?('не распознано: '+s.error):('«'+(s.text||'…')+'»')))};
const _showExamResultBase=showExamResult;
showExamResult=function(r){_showExamResultBase(r);const sc=$('res-score');let vd=$('res-verdict');if(vd)vd.remove();
 sc.textContent='Итог практического экзамена';sc.classList.add('neutral');
 const key=r.overall==='Сдал'?'pass':r.overall==='Не сдал'?'fail':'review';vd=document.createElement('div');vd.id='res-verdict';vd.className='verdict '+key;
 const t=document.createElement('div');t.className='vt';t.textContent=(r.overall||'').toUpperCase();
 const why=document.createElement('div');why.className='vr';const bad=(r.tasks||[]).filter(x=>x.status!=='pass');
 why.textContent=key==='pass'?'Все три задания зачтены.':'Причина: '+bad.map(x=>'задание '+x.pos+' ('+x.scenario_id+') — '+x.status_text).join('; ');
 vd.appendChild(t);vd.appendChild(why);sc.after(vd)};
{const vh2=document.querySelector('#auth h2');if(vh2&&!/речь/.test(vh2.textContent))vh2.textContent+=' · речь с оценкой 13.1';}

/* ---- Практический экзамен (версия 12.2): S03 + задание группы B + задание группы C, 40 минут на сервере ---- */
const _modeUi0=modeUi;
modeUi=function(){_modeUi0();examUi()};
function examUi(){if($('auth-in').hidden)return;const ex=S.mode==='Практ. экзамен';
 $('scn').parentNode.hidden=ex;const w=$('varw');if(w&&ex)w.style.display='none';
 $('start').textContent=ex?'Начать экзамен':'Начать';$('finish').textContent=ex&&A.attempt?'Завершить задание':'Завершить';
 let b=$('exambar');if(!b){b=document.createElement('p');b.id='exambar';b.className='examtime';$('att').parentNode.after(b)}
 b.hidden=!(S.exam&&A.attempt);examTick()}
function examLeft(){return S.exam?Math.max(0,S.exam.left-Math.floor((Date.now()-S.examAt)/1000)):0}
function examTick(){const b=$('exambar');if(!b||!S.exam||!A.attempt)return;const l=examLeft();
 b.textContent='Экзамен №'+S.exam.id+' · задание '+((S.exam.pos||0)+1)+' из '+S.exam.total+' · осталось '+String(Math.floor(l/60)).padStart(2,'0')+':'+String(l%60).padStart(2,'0');
 b.classList.toggle('low',l<300);
 if(l<=0&&!S.examEnding){S.examEnding=1;finishAttempt()}}
setInterval(examTick,1000);
async function startExam(){
 try{const d=await api('/api/exams',{method:'POST'});S.exam=d.exam;S.examAt=Date.now();S.examEnding=0;$('result').hidden=true;
  examTask(d.attempt);authMsg('');await loadMe()}
 catch(e){authMsg(e.message)}}
function examTask(a){A.attempt=a.id;resetLog();clearExtras();applyScenario(a.scenario);showTask(a.scenario);showHint(null);
 log('Экзамен №'+S.exam.id+': задание '+((S.exam.pos||0)+1)+' из '+S.exam.total+', сценарий '+a.scenario.scenario_id+', попытка №'+a.id,'attempt_start',{exam:S.exam.id})}
async function examAfter(d){
 if(d.next){S.exam=d.exam;S.examAt=Date.now();examTask(d.next);await loadMe();return}
 A.attempt=null;S.exam=null;S.examEnding=0;resetLog();clearExtras();$('task').hidden=true;showExamResult(d.exam_result);authMsg('');await loadMe()}
function showExamResult(r){$('result').hidden=false;
 let rm=$('res-mode');if(!rm){rm=document.createElement('p');rm.id='res-mode';rm.className='note';$('res-score').before(rm)}
 rm.textContent='Практ. экзамен №'+r.id+(r.status==='timeout'?' · время истекло':'')+' · '+RES_MODE['Практ. экзамен'];
 $('res-score').textContent='Итог экзамена: '+r.overall;$('res-note').textContent=r.note;
 const ul=$('res-items');ul.innerHTML='';
 r.tasks.forEach(t=>{const h=document.createElement('li');h.className='grp';h.textContent='Задание '+t.pos+' · '+t.scenario_id+(t.variant?' · вариант '+t.variant:'');ul.appendChild(h);
  const li=document.createElement('li');li.className='it '+(t.status==='pass'?'ok':t.status==='review'?'partial':'fail');const b=document.createElement('b');
  b.textContent=(t.result?(t.result.total!=null?'Итого '+t.result.total+' из '+t.result.total_max+' (панель '+t.result.earned+', речь '+t.result.voice_earned+') · ':'Действия на панели: '+t.result.earned+' из '+t.result.max_auto+' · '):'')+t.status_text;li.appendChild(b);ul.appendChild(li);
  ((t.result&&t.result.critical)||[]).forEach(c=>{const x=document.createElement('li');x.className='it fail';const bb=document.createElement('b');bb.textContent='✘ Критическая ошибка · '+c.title;const sp=document.createElement('span');sp.textContent=c.note;x.appendChild(bb);x.appendChild(sp);ul.appendChild(x)})})}

/* ---- версия 13.2: S06 SECURITE (DSC SAFETY, неисправность синтезатора) и S08 (отказ/устаревание GNSS, ручной ввод позиции и UTC) ---- */
Object.assign(PL,{hazard:'Опасность',hazard_position:'Место опасности',obs_time:'Время обнаружения (UTC)',radio_state:'Состояние станции',fix_time:'Время положения (UTC)',position_source:'Чем определено место',report_channel:'Канал докладов (по условию)'});
PL.gnss_state='GNSS';
/* ветвь S06-B2: доступны только каналы из ch_lock (16 и 70); переход на другой канал не выполняется и пишется в журнал */
const _setChBase=setCh;
setCh=function(n){if(!S.on)return;if(S.chLock){const c=((n-1+89)%89)+1;if(S.chLock.indexOf(c)<0){log('Канал '+c+' недоступен: неисправность синтезатора, работают только '+S.chLock.join(' и '),'channel_blocked',{ch:c});mark('PROC05');draw();return}}_setChBase(n)};
/* S08: устаревшее положение на экране; отказ GNSS — как в S03 (gnss: fault) */
const _applyBase=applyScenario;
applyScenario=function(sc){const i=sc.initial_state||{},p=sc.parameters||{};S.chLock=Array.isArray(i.ch_lock)?i.ch_lock:null;S.posStale=null;S.posMan=null;S.urgCat=null;
 _applyBase(sc);
 if(i.gnss==='stale'){S.gnss=0;S.gnssFault=1;S.posStale=p.stale_age||'давно';S.pos=(p.stale_display||'—')+' УСТАР.';$('gnss').setAttribute('aria-pressed',false);draw()}};
const _clearBase=clearExtras;
clearExtras=function(){S.chLock=null;S.posStale=null;S.posMan=null;S.urgCat=null;posClose();_clearBase()};
const _drawBase=draw;
draw=function(){_drawBase();if(!S.on||S.menu)return;const L=$('lcd'),sim=L.querySelector('.sim');let t='';
 if(S.posStale)t='<div class="bar" style="'+L1+'">⚠ GNSS: ПОЗИЦИЯ УСТАРЕЛА · '+esc(S.posStale)+' · введите вручную</div>';
 else if(S.gnssFault&&!S.posMan)t='<div class="bar" style="'+L1+'">⚠ NO GNSS: позиции нет · МЕНЮ → Судовые данные</div>';
 else if(S.posMan)t='<div style="'+L1+'">ПОЗИЦИЯ РУЧН. · UTC '+esc(S.posMan)+'</div>';
 if(S.chLock)t+='<div style="'+L1+'">НЕИСПР. СИНТЕЗАТОРА · только CH '+S.chLock.join('/')+'</div>';
 if(t&&sim)sim.insertAdjacentHTML('beforebegin',t)};
/* ручной ввод позиции и UTC (DSC02: проверка диапазонов, DSC08: никаких подстановок из эталона задания) */
function posForm(){S.leaf=null;let f=$('posf');
 if(!f){f=document.createElement('div');f.id='posf';f.className='lcd posf';f.setAttribute('role','dialog');f.setAttribute('aria-label','Ручной ввод позиции и UTC');$('lcd').after(f)}
 const m=/(\d+)°(\d+(?:\.\d+)?)′\s*([NS])\s+(\d+)°(\d+(?:\.\d+)?)′\s*([EW])/.exec(S.pos||'');
 const v=m?{a:+m[1],b:m[2],c:m[3],d:+m[4],e:m[5],f:m[6]}:{a:'',b:'',c:'N',d:'',e:'',f:'E'};
 const num=(id,val,max,w,step)=>`<input id="${id}" type="text" inputmode="decimal" autocomplete="off" maxlength="${step?4:3}" value="${val}" style="width:${w}" aria-label="0–${max}">`;
 f.innerHTML='<div class="bar">Судовые данные · Позиция и UTC (вручную)</div>'+
  '<div class="pr">Широта '+num('pf-la',v.a,90,'3.2em')+'° '+num('pf-lm',v.b,59.9,'3.6em',0.1)+'′ <select id="pf-lh"><option>N</option><option>S</option></select></div>'+
  '<div class="pr">Долгота '+num('pf-oa',v.d,180,'3.6em')+'° '+num('pf-om',v.e,59.9,'3.6em',0.1)+'′ <select id="pf-oh"><option>E</option><option>W</option></select></div>'+
  '<div class="pr">UTC положения '+num('pf-th','',23,'2.8em')+' : '+num('pf-tm','',59,'2.8em')+'</div>'+
  '<div class="pr"><button type="button" id="pf-ok">Сохранить (ENT)</button> <button type="button" id="pf-no">Отмена (BACK)</button></div><div id="pf-err" class="pe" role="alert"></div>';
 $('pf-lh').value=v.c;$('pf-oh').value=v.f;$('pf-ok').onclick=posSave;$('pf-no').onclick=()=>{posClose();draw()};
 f.querySelectorAll('input,select').forEach(x=>x.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();posSave()}else if(e.key==='Escape'){e.preventDefault();posClose();draw()}}));
 S.posf=1;$('lcd').hidden=true;f.hidden=false;log('Открыт ручной ввод позиции и UTC','pos_form',{});setTimeout(()=>$('pf-la').focus(),0)}
function posClose(){S.posf=0;const f=$('posf');if(f)f.hidden=true;$('lcd').hidden=false}
function posSave(){const g=id=>$(id).value.trim(),err=t=>{$('pf-err').textContent=t;log('Ручной ввод отклонён: '+t,'pos_invalid',{})};
 const la=g('pf-la'),lm=g('pf-lm').replace(',','.'),oa=g('pf-oa'),om=g('pf-om').replace(',','.'),th=g('pf-th'),tm=g('pf-tm');
 if(!/^\d{1,2}$/.test(la)||+la>90)return err('широта: градусы 0–90');
 if(!/^\d{1,2}(\.\d)?$/.test(lm)||+lm>=60||(+la===90&&+lm>0))return err('широта: минуты 0–59,9');
 if(!/^\d{1,3}$/.test(oa)||+oa>180)return err('долгота: градусы 0–180');
 if(!/^\d{1,2}(\.\d)?$/.test(om)||+om>=60||(+oa===180&&+om>0))return err('долгота: минуты 0–59,9');
 if(!/^\d{1,2}$/.test(th)||+th>23||!/^\d{1,2}$/.test(tm)||+tm>59)return err('UTC: часы 0–23, минуты 0–59');
 const lh=$('pf-lh').value,oh=$('pf-oh').value,lat=(+la*60+ +lm)*(lh==='S'?-1:1),lon=(+oa*60+ +om)*(oh==='W'?-1:1),utc=th.padStart(2,'0')+tm.padStart(2,'0');
 const disp=String(+la).padStart(2,'0')+'°'+(+lm).toFixed(1).padStart(4,'0')+'′'+lh+' '+String(+oa).padStart(3,'0')+'°'+(+om).toFixed(1).padStart(4,'0')+'′'+oh;
 S.pos=disp;S.posStale=null;S.posMan=utc.slice(0,2)+':'+utc.slice(2);posClose();S.menu=null;S.leaf=null;
 log('Позиция введена вручную: '+disp+', UTC '+S.posMan,'pos_manual',{lat:Math.round(lat*10)/10,lon:Math.round(lon*10)/10,utc:utc,src:'manual'});mark('DSC08');draw()}
const _entBase=ent,_backBase=back;
ent=function(){if(S.posf){posSave();return}_entBase()};
back=function(){if(S.posf){posClose();draw();return}_backBase()};
$('ent').onclick=ent;$('back').onclick=back;
{const vh3=document.querySelector('#auth h2');if(vh3)vh3.textContent='Кадет · версия 13.2 · речь с оценкой';}
/* 13.2: во время попытки карточка задания стоит первой в правой колонке, а выбор сценария (он всё равно заблокирован) скрыт:
   условие, координаты и кнопка PTT помещаются на один экран 1366×768 без прокрутки страницы */
const _renderAuthBase=renderAuth;
renderAuth=function(hist){_renderAuthBase(hist);document.body.classList.toggle('inatt',!!A.attempt)};

/* ---- версия 14.1: S02 индивидуальный DSC-вызов судна (форма вызова, адресная книга, ответ судна) ---- */
const IND_CATS=[['routine','ROUTINE (обычный)'],['safety','SAFETY (безопасность)'],['urgency','URGENCY (срочность)']];
function indBook(){const b=(S.shipInfo&&S.shipInfo.address_book)||[];return b.length?b:[{name:'(адресная книга пуста)',mmsi:''}]}
const _urgRowsBase=urgRows,_urgHtmlBase=urgHtml,_urgEntBase=urgEnt,_urgSendBase=urgSend;
urgRows=function(){const u=S.urg;if(!u.ind)return _urgRowsBase();const a=indBook()[u.ai%indBook().length];
 return['Категория: '+IND_CATS[u.ci][1]+' (ENT — следующая)','Адресат: '+a.name+(a.mmsi?' · MMSI '+a.mmsi:'')+' (ENT — следующий)','Рабочий канал: '+String(UCH[u.wi]).padStart(2,'0')+' (ENT — следующий)','ОТПРАВИТЬ на CH70']};
urgHtml=function(){const u=S.urg;if(!u.ind)return _urgHtmlBase();
 return'<div class="bar">DSC · Индивидуальный вызов</div><ul>'+urgRows().map((x,i)=>`<li class="${i===u.row?'sel':''}" data-i="${i}">${esc(x)}</li>`).join('')+'</ul><div class="bar" style="margin-top:6px">▲▼ строка · ENT изменить · BACK выход</div>'};
urgEnt=function(){const u=S.urg;if(!u.ind)return _urgEntBase();
 if(u.row===0)u.ci=(u.ci+1)%IND_CATS.length;else if(u.row===1)u.ai=(u.ai+1)%indBook().length;else if(u.row===2)u.wi=(u.wi+1)%UCH.length;else if(u.row===3){indSend();return}draw()};
function indSend(){const u=S.urg;S.urg=null;S.menu=null;S.leaf=null;const a=indBook()[u.ai%indBook().length],w=UCH[u.wi],cat=IND_CATS[u.ci][0];
 if(!a.mmsi){draw();return}
 S.calls.push('Индивидуальный: '+a.name+', '+cat.toUpperCase()+', раб. канал '+w);S.dscAck=null;
 log('DSC индивидуальный вызов → '+a.name+' (MMSI '+a.mmsi+'), '+cat.toUpperCase()+', раб. канал '+w+' отправлен на CH70','ind_sent',{mmsi:a.mmsi,name:a.name,cat:cat,wch:w});mark('DSC07');draw()}
/* ответ судна по DSC (key able/unable) приходит как входящее на CH70: показываем на экране и не озвучиваем голосом */
const _rxBase=rx;
rx=function(m){if(m&&m.dsc){const s=say;say=function(){};try{_rxBase(m)}finally{say=s}S.dscAck=(m.key==='able'?'ABLE · ':'UNABLE · ')+'канал '+String(m.wch).padStart(2,'0');draw();return}_rxBase(m)};
const _clearInd=clearExtras;
clearExtras=function(){S.dscAck=null;_clearInd()};
const _drawInd=draw;
draw=function(){_drawInd();if(!S.on||S.menu||!S.dscAck)return;const sim=$('lcd').querySelector('.sim');
 if(sim)sim.insertAdjacentHTML('beforebegin','<div style="'+L1+'">DSC ACK · '+esc(S.dscAck)+'</div>')};

/* ---- версия 14.2: S12 проверка станции и журнал (самопроверка, тест-вызов, запись в журнал), S10 слабый сигнал (регулировка приёма) ---- */
MENU.find(m=>m[0]==='Журналы')[1].push(['Запись в журнал','jrn','Журнал радиостанции: какие проверки выполнены, какая станция, результат.']);
const JRN_KINDS=[['self','САМОПРОВЕРКА'],['test','ТЕСТ-ВЫЗОВ'],['both','САМОПРОВЕРКА + ТЕСТ-ВЫЗОВ']];
const JRN_RES=[['ok','ИСПРАВНО'],['noans','НЕТ ОТВЕТА'],['fail','НЕИСПРАВНО']];
const _urgRowsInd=urgRows,_urgHtmlInd=urgHtml,_urgEntInd=urgEnt;
function stRow(u){const a=indBook()[u.ai%indBook().length];return'Станция: '+a.name+(a.mmsi?' · MMSI '+a.mmsi:'')+' (ENT — следующая)'}
urgRows=function(){const u=S.urg;
 if(u.test)return['Вид вызова: ТЕСТ (проверка, без бедствия)',stRow(u),'Канал: CH70 (DSC)','ОТПРАВИТЬ ТЕСТ на CH70'];
 if(u.jrn)return['Проверки: '+JRN_KINDS[u.ki][1]+' (ENT — следующее)',stRow(u),'Результат: '+JRN_RES[u.ri][1]+' (ENT — следующий)','ЗАПИСАТЬ в журнал'];
 return _urgRowsInd()};
urgHtml=function(){const u=S.urg;if(!u.test&&!u.jrn)return _urgHtmlInd();
 return'<div class="bar">'+(u.test?'DSC · Тест-вызов':'Журнал станции · Запись')+'</div><ul>'+urgRows().map((x,i)=>`<li class="${i===u.row?'sel':''}" data-i="${i}">${esc(x)}</li>`).join('')+'</ul><div class="bar" style="margin-top:6px">▲▼ строка · ENT изменить · BACK выход</div>'};
urgEnt=function(){const u=S.urg;if(!u.test&&!u.jrn)return _urgEntInd();
 if(u.row===1)u.ai=(u.ai+1)%indBook().length;
 else if(u.jrn&&u.row===0)u.ki=(u.ki+1)%JRN_KINDS.length;
 else if(u.jrn&&u.row===2)u.ri=(u.ri+1)%JRN_RES.length;
 else if(u.row===3){u.test?testSend():jrnSend();return}
 draw()};
function testSend(){const u=S.urg;S.urg=null;S.menu=null;S.leaf=null;const a=indBook()[u.ai%indBook().length];
 if(!a.mmsi){draw();return}
 S.calls.push('Тест-вызов: '+a.name);S.dscAck=null;
 log('DSC тест-вызов → '+a.name+' (MMSI '+a.mmsi+') отправлен на CH70','test_sent',{mmsi:a.mmsi,name:a.name});draw()}
function jrnSend(){const u=S.urg;S.urg=null;S.menu=null;S.leaf=null;const a=indBook()[u.ai%indBook().length],k=JRN_KINDS[u.ki],r=JRN_RES[u.ri];
 log('Запись в журнале станции: '+k[1]+' · '+a.name+' · '+r[1],'journal_entry',{kinds:k[0],mmsi:a.mmsi,name:a.name,result:r[0]});
 S.leaf=['Запись в журнале','info','Записано: '+k[1]+'; станция '+a.name+'; результат '+r[1]+'.'];S.leaf.jx=1;draw()}
const _entJ=ent;
ent=function(){if(S.leaf&&S.leaf.jx)return;if(S.on&&S.menu&&!S.urg&&!S.posf&&!S.leaf){const it=S.menu.list[S.cur];
  if(it&&it[0]==='Самопроверка'){log('Самопроверка станции: дисплей, звук, DSC, GNSS — норма','selftest',{});S.leaf=[it[0],'info','Самопроверка выполнена: дисплей, звук, DSC и GNSS в норме. DISTRESS не отправлялся.'];S.leaf.jx=1;draw();return}
  if(it&&it[0]==='Тест-вызов'){log('ENT: Вызов DSC → Тест-вызов','ent',{item:it[0]});S.urg={row:0,addr:0,wi:0,ind:1,test:1,ai:0,ci:0};draw();return}
  if(it&&it[1]==='jrn'){log('ENT: Журналы → Запись в журнал','ent',{item:it[0]});S.urg={row:0,addr:0,wi:0,ind:1,jrn:1,ki:0,ai:0,ri:0};draw();return}}
 _entJ()};
$('ent').onclick=ent;
const _rxT=rx;rx=function(m){_rxT(m);if(m&&m.dsc&&S.shipInfo&&S.shipInfo.test_call){S.dscAck='TEST · подтверждено';draw()}};
['vol','sql'].forEach(i=>$(i).addEventListener('input',()=>send('Регулировка приёма: '+i.toUpperCase()+' '+$(i).value,'rx_adj',{k:i,v:+$(i).value})));
/* ---- версия 15.2: S13 дисциплина радиообмена при бедствии, S14 связь «мостик — мостик» на канале 13 (подписи исходных данных) ---- */
Object.assign(PL,{distress_vessel:'Судно в бедствии',on_scene_channel:'Канал связи на месте операции',course_speed:'Курс и скорость',target_vessel:'Встречное судно',bridge_channel:'Канал «мостик — мостик»'});

Object.assign(PL,{distress_position:'Положение судна в бедствии',distress_nature:'Что случилось',distance_miles:'Расстояние до судна в бедствии',persons_distress:'Людей на судне в бедствии',relay_addressee:'Кому передать (адресат, канал)',vts_channel:'Канал VTS',report_items:'Что доложить'});
/* ---- версия 15.3: приём чужого DSC-сигнала бедствия на CH70 — тревога на экране станции и короткий звуковой сигнал вместо озвучивания текста ---- */
function dscAlarm(){try{const C=window.AudioContext||window.webkitAudioContext;if(!C||!S.on)return;const a=new C(),v=0.08*(+$('vol').value||5)/10;for(let i=0;i<8;i++){const o=a.createOscillator(),g=a.createGain();o.frequency.value=i%2?1300:2100;g.gain.value=v;o.connect(g);g.connect(a.destination);o.start(a.currentTime+i*0.25);o.stop(a.currentTime+i*0.25+0.22)}setTimeout(()=>{try{a.close()}catch(e){}},2600)}catch(e){}}
const _rxS04=rx;rx=function(m){if(m&&m.key==='dsc_alert'&&m.ch===70){const s=say;say=function(){};try{_rxS04(m)}finally{say=s}S.dscAlert={from:m.from||'',t:utc().slice(0,5)};dscAlarm();draw();return}_rxS04(m)};
const _clrS04=clearExtras;clearExtras=function(){S.dscAlert=null;_clrS04()};
const _drawS04=draw;draw=function(){_drawS04();if(!S.on||S.menu||!S.dscAlert)return;const sim=$('lcd').querySelector('.sim');if(sim)sim.insertAdjacentHTML('beforebegin','<div style="'+L1+';color:#c00;font-weight:bold">DSC DISTRESS RCVD · '+esc(S.dscAlert.from)+' · '+S.dscAlert.t+' UTC</div>')};

/* ---- A9 (UI01, UI04): текстовые метки питания/режима и доступность ---- */
const _drawA9=draw;
draw=function(){_drawA9();const L=$('lcd');if(!L)return;
 if(!S.on){L.setAttribute('aria-label','Питание выключено');return}
 const modeTag=S.dist?'ТРЕВОГА DISTRESS':S.tx?'ПЕРЕДАЧА TX':'ПРИЁМ RX';
 L.setAttribute('aria-label',modeTag+', канал '+S.ch+', '+(S.gnss?'GNSS в норме':'нет GNSS'));
 const sim=L.querySelector('.sim');
 if(sim&&!L.querySelector('.ui04-tag')){
  const tag=document.createElement('div');tag.className='ui04-tag';tag.style.cssText='font-size:16px;margin-top:2px';
  tag.textContent='СОСТОЯНИЕ: '+modeTag+(S.busy&&S.ch===16?' · ЗАНЯТО':'')+(S.dscFault||S.chLock?' · СБОЙ':'');
  sim.before(tag);
 }else if(sim&&L.querySelector('.ui04-tag')){
  const tag=L.querySelector('.ui04-tag');
  tag.textContent='СОСТОЯНИЕ: '+modeTag+(S.busy&&S.ch===16?' · ЗАНЯТО':'')+(S.dscFault||S.chLock?' · СБОЙ':'');
 }
};