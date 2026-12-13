/* Каналовый план: правила каналов из /api/channel-plan (версионируемые данные) */
(function(){
let PLAN=null,BY={};
let busy=0;
function load(){if(PLAN||busy||typeof A==='undefined'||!A.token)return;busy=1;api('/api/channel-plan').then(p=>{if(!p||!p.channels)return;PLAN=p;BY={};p.channels.forEach(c=>BY[c.channel]=c);draw()}).catch(()=>{}).then(()=>{busy=0})}
window.chPlan=function(n){return BY[n]||null};
function lowOnly(n){const c=BY[n];return !!(c&&c.max_power==='low')}
function applyPower(quiet){
 if(!PLAN||!S.on)return;
 if(lowOnly(S.ch)&&S.hi){S.hi=0;const b=$('hl');if(b)b.setAttribute('aria-pressed',true);
  if(!quiet){log('Канал '+S.ch+': по плану каналов только малая мощность, установлено LOW 0,5 Вт');hint('Канал '+S.ch+': допустима только малая мощность (LOW).')}}
}
const _setCh=setCh;
setCh=function(n,quiet){_setCh(n,quiet);applyPower(quiet);if(!quiet&&PLAN&&S.on){const c=BY[S.ch];if(c&&c.purpose){const e=$('chinfo');if(e)e.textContent='CH'+c.designation+': '+c.purpose}}};
const _hl=hl;
hl=function(){if(S.on&&PLAN&&lowOnly(S.ch)&&!S.hi){log('Мощность HIGH на канале '+S.ch+' запрещена планом каналов','power_blocked',{ch:S.ch});hint('На канале '+S.ch+' высокая мощность запрещена планом каналов.');return}_hl()};
const _ptt=ptt;
ptt=function(on){
 if(on&&S.on&&PLAN&&!S.tx){const c=BY[S.ch];
  if(!c){hint('Канал '+S.ch+' не входит в международный каналовый план: голосовая передача недоступна.');log('PTT на CH'+S.ch+' отклонён: канала нет в плане','ptt_blocked',{ch:S.ch});return}
  if(!c.voice&&S.ch!==70){hint('На канале '+S.ch+' голосовая передача не используется.');log('PTT на CH'+S.ch+' отклонён: голос не разрешён','ptt_blocked',{ch:S.ch});return}
  applyPower(false)}
 _ptt(on)};
load();setInterval(load,1500);
})();
