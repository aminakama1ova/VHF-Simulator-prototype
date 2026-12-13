/* MB-VHF-DSC, версия 16: единый голос станции во всех сценариях.
   Голос выбирает администратор в «Параметрах» (список голосов этого компьютера + «Прослушать»);
   если выбранного голоса на компьютере нет, берётся ближайший локальный английский. Используются только локальные голоса. */
const TTS={rate:0.9,sample:'ALTYN STAR, this is AKTAY RESCUE. Received your acknowledgement. Stand by on channel one six. Over.'};
function ttsVoices(){try{return speechSynthesis.getVoices()||[]}catch(e){return[]}}
function ttsPick(name){const vs=ttsVoices();if(!vs.length)return null;
 if(name){const v=vs.find(x=>x.name===name&&x.localService)||vs.find(x=>x.name===name);if(v)return v}
 const en=vs.filter(x=>/^en/i.test(x.lang)&&x.localService);
 return en.find(x=>/^en-GB/i.test(x.lang))||en.find(x=>/^en-US/i.test(x.lang))||en[0]||vs.find(x=>/^en/i.test(x.lang))||null}
function ttsSpeak(t,vol,name){try{if(!window.speechSynthesis)return;const u=new SpeechSynthesisUtterance(t);const v=ttsPick(name);
 if(v){u.voice=v;u.lang=v.lang}else u.lang='en-GB';u.rate=TTS.rate;u.volume=vol;speechSynthesis.cancel();speechSynthesis.speak(u)}catch(e){}}
say=function(t){if(!S.on)return;const weak=S.ctl&&S.ctl.weak;ttsSpeak(t,Math.min(1,($('vol').value/10)/(weak?3:1)),A.cfg&&A.cfg.tts_voice)};
try{speechSynthesis.addEventListener('voiceschanged',()=>{})}catch(e){}
{const _ap=aParams;aParams=async function(v){await _ap(v);
  const m=el('p',{class:'vmsg'}),sel=el('select',{style:'max-width:100%'});let cur='';
  const fill=()=>{const vs=ttsVoices().filter(x=>/^en/i.test(x.lang));sel.innerHTML='';sel.appendChild(el('option',{value:''},'автоматически (ближайший английский)'));
   vs.forEach(x=>sel.appendChild(el('option',{value:x.name,selected:x.name===cur||null},x.name+' · '+x.lang+(x.localService?'':' · онлайн, не рекомендуется'))))};
  try{const s=await api('/api/admin/settings');cur=s.tts_voice||''}catch(e){}
  fill();try{speechSynthesis.addEventListener('voiceschanged',fill)}catch(e){}
  v.appendChild(el('div',{class:'card'},el('h2',null,'Голос станции'),el('p',{class:'note'},'Один голос для всех ответов станции во всех сценариях. Список зависит от голосов, установленных на этом компьютере; выбор сохраняется для всех рабочих мест.'),
   el('div',{class:'form2'},field('Голос',sel)),
   el('div',{class:'arow'},el('button',{class:'k mini',onclick:()=>ttsSpeak(TTS.sample,1,sel.value)},'Прослушать'),
    el('button',{class:'k mini',onclick:async()=>{const r=await act(m,()=>api('/api/admin/settings',{method:'PUT',body:JSON.stringify({tts_voice:sel.value})}),'Голос сохранён');if(r&&A.cfg)A.cfg.tts_voice=sel.value}},'Сохранить голос')),m))}}
