/* Проверка микрофона и гарнитуры перед экзаменом и по кнопке. Результат не оценивается. */
(function(){
const KEY='mbMicOk',DEV='mbMicId',FRESH=30*60*1000;
const fresh=()=>{try{return Date.now()-Number(sessionStorage.getItem(KEY)||0)<FRESH}catch(e){return false}};
const devId=()=>{try{return localStorage.getItem(DEV)||''}catch(e){return ''}};
function constraints(id){const a={echoCancellation:true,noiseSuppression:true};if(id)a.deviceId={exact:id};return{audio:a}}
micInit=async function(){if(SP.stream||SP.asked)return SP.stream;SP.asked=1;
  try{try{SP.stream=await navigator.mediaDevices.getUserMedia(constraints(devId()))}
      catch(e){if(devId())SP.stream=await navigator.mediaDevices.getUserMedia(constraints(''));else throw e}}
  catch(e){logLocal('Микрофон недоступен: разрешите доступ к микрофону в браузере (значок слева от адреса) и обновите страницу.')}
  return SP.stream};
const E=(t,a,...c)=>{const n=document.createElement(t);if(a)for(const k in a){if(k==='class')n.className=a[k];else if(k.startsWith('on'))n[k]=a[k];else n.setAttribute(k,a[k])}
  c.flat().forEach(x=>{if(x!=null)n.append(x.nodeType?x:document.createTextNode(x))});return n};
function openCheck(onGo){
  let stream=null,ctx=null,raf=0,peak=0,done=false;
  const st={perm:0,level:0,play:0,hear:0,net:0};
  const rows={};
  const mk=(k,t)=>{const s=E('span',{class:'mc-s'},'○');rows[k]=s;return E('li',null,s,' ',t)};
  const sel=E('select',{'aria-label':'Микрофон'});
  const bar=E('div',{class:'mc-bar'},E('i'));
  const msg=E('p',{class:'note mc-msg'});
  const go=E('button',{class:'k',disabled:'disabled'},'Продолжить'),skip=E('button',{class:'k ghost'},'Продолжить без проверки');
  const set=(k,ok,txt)=>{st[k]=ok?1:0;rows[k].textContent=ok?'✔':(ok===0?'✖':'○');if(txt!=null)msg.textContent=txt;upd()};
  const upd=()=>{const all=st.perm&&st.level&&st.play&&st.hear&&st.net;go.disabled=!all;if(all){try{sessionStorage.setItem(KEY,String(Date.now()))}catch(e){}}};
  function stop(){done=true;cancelAnimationFrame(raf);try{ctx&&ctx.close()}catch(e){}ctx=null;if(stream&&stream!==SP.stream)stream.getTracks().forEach(t=>t.stop())}
  function close(){stop();ov.remove()}
  async function open(id){
    if(stream&&stream!==SP.stream)stream.getTracks().forEach(t=>t.stop());
    try{
      if(SP.stream&&id!==undefined&&id!==devId()){SP.stream.getTracks().forEach(t=>t.stop());SP.stream=null;SP.asked=0}
      stream=SP.stream||await navigator.mediaDevices.getUserMedia(constraints(id||devId()));
      if(!SP.stream&&id!==undefined){SP.stream=stream;SP.asked=1}
      set('perm',1,'Микрофон доступен. Скажите несколько слов обычным голосом: шкала должна заметно подниматься.');
      const ds=(await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==='audioinput');
      const cur=stream.getAudioTracks()[0]&&stream.getAudioTracks()[0].getSettings().deviceId;
      sel.innerHTML='';ds.forEach((d,i)=>{const o=E('option',{value:d.deviceId},d.label||('Микрофон '+(i+1)));if(d.deviceId===cur)o.selected=true;sel.append(o)});
      meter()
    }catch(e){set('perm',0,'Нет доступа к микрофону. Разрешите его в браузере (значок слева от адреса), подключите гарнитуру и нажмите «Повторить».')}
  }
  function meter(){
    try{cancelAnimationFrame(raf);try{ctx&&ctx.close()}catch(e){}
      ctx=new (window.AudioContext||window.webkitAudioContext)();const an=ctx.createAnalyser();an.fftSize=1024;ctx.createMediaStreamSource(stream).connect(an);
      const buf=new Uint8Array(an.fftSize);peak=0;
      const tick=()=>{if(done)return;an.getByteTimeDomainData(buf);let m=0;for(const v of buf)m=Math.max(m,Math.abs(v-128)/128);
        peak=Math.max(peak,m);bar.firstChild.style.width=Math.min(100,Math.round(m*220))+'%';
        if(!st.level&&peak>0.08)set('level',1,'Уровень сигнала достаточный.');raf=requestAnimationFrame(tick)};tick()
    }catch(e){set('level',0,'Не удалось измерить уровень сигнала.')}}
  const rec=E('button',{class:'k'},'Записать 3 секунды и прослушать');
  rec.onclick=()=>{if(!stream||!window.MediaRecorder){set('play',0,'Запись в этом браузере недоступна.');return}
    const ch=[];const r=new MediaRecorder(stream);rec.disabled=true;rec.textContent='Идёт запись…';
    r.ondataavailable=e=>e.data&&e.data.size&&ch.push(e.data);
    r.onstop=()=>{rec.disabled=false;rec.textContent='Записать ещё раз';const b=new Blob(ch,{type:r.mimeType||'audio/webm'});
      if(!b.size){set('play',0,'Запись пустая.');return}
      const a=new Audio(URL.createObjectURL(b));a.onended=()=>{set('play',1,'Если слышали свой голос и входящее сообщение, отметьте галочку ниже.')};a.onerror=()=>set('play',0,'Запись не воспроизводится.');a.play().catch(()=>set('play',0,'Воспроизведение заблокировано браузером.'))};
    r.start();setTimeout(()=>r.state==='recording'&&r.stop(),3000)};
  const tts=E('button',{class:'k'},'Проиграть входящее сообщение');
  tts.onclick=()=>{try{say('Radio check. How do you read me?')}catch(e){}};
  const hear=E('label',{class:'mc-h'},E('input',{type:'checkbox'}),' Я слышу входящее сообщение и свою запись');
  hear.firstChild.onchange=e=>set('hear',e.target.checked?1:null);
  const net=E('button',{class:'k'},'Проверить соединение');
  net.onclick=async()=>{net.disabled=true;const t=[];let bad=0;
    for(let i=0;i<5;i++){const t0=performance.now();try{const r=await fetch('/api/health',{cache:'no-store'});if(!r.ok)throw 0;t.push(performance.now()-t0)}catch(e){bad++}}
    net.disabled=false;t.sort((a,b)=>a-b);const med=t.length?Math.round(t[t.length>>1]):0;
    if(bad===0&&med<500)set('net',1,'Соединение устойчивое: задержка около '+med+' мс.');
    else set('net',0,bad?('Потеряно запросов: '+bad+' из 5. Проверьте сеть.'):('Большая задержка: около '+med+' мс. Проверьте сеть.'))};
  sel.onchange=()=>{try{localStorage.setItem(DEV,sel.value)}catch(e){}st.level=0;rows.level.textContent='○';open(sel.value)};
  const retry=E('button',{class:'k'},'Повторить');retry.onclick=()=>open('');
  go.onclick=()=>{close();onGo&&onGo()};skip.onclick=()=>{close();onGo&&onGo()};
  if(!onGo){go.textContent='Готово';skip.remove()}
  const ov=E('div',{class:'ovl',onclick:e=>{if(e.target===ov)close()}},
    E('div',{class:'dlg',role:'dialog','aria-modal':'true','aria-label':'Проверка микрофона'},
      E('div',{class:'dlg-h'},E('h2',null,'Проверка микрофона и гарнитуры'),E('button',{class:'x','aria-label':'Закрыть',onclick:close},'✕')),
      E('div',{class:'dlg-b'},
        E('p',{class:'note'},'Проверка не оценивается. Подключите гарнитуру, которой будете пользоваться на экзамене.'),
        E('ul',{class:'mc-l'},mk('perm','Доступ к микрофону'),mk('level','Уровень сигнала'),mk('play','Запись и воспроизведение'),mk('hear','Входящее сообщение слышно'),mk('net','Соединение')),
        E('label',{class:'fld'},'Микрофон ',sel),bar,
        E('div',{class:'mc-b'},rec,tts,net,retry),hear,msg),
      E('div',{class:'dlg-f mc-f'},skip,go)));
  document.body.append(ov);open()}
window.micCheck=openCheck;
const arow=document.querySelector('#start')&&document.querySelector('#start').parentNode;
if(arow&&!document.getElementById('micchk')){const b=E('button',{class:'k',id:'micchk',type:'button'},'Проверить микрофон');b.onclick=()=>openCheck(null);arow.append(b)}
const s=document.getElementById('start');
if(s){s.onclick=function(){if(S.mode==='Практ. экзамен'&&!fresh()&&!A.attempt){openCheck(()=>startAttempt());return}startAttempt()}}
})();
