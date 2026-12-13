/* Радиообстановка: полудуплекс судовой станции, наложение передач, частоты канала, приоритет канала 16 при DW и SCAN. */
(function(){
const _rx=rx,_ptt=ptt,_draw=draw,_da=(typeof dscAlarm==='function')?dscAlarm:null;
let held=null;
function scanOff(why,txt){if(!S.scan)return false;S.scan=0;const b=$('scan');if(b)b.setAttribute('aria-pressed',false);log(txt,'scan',{on:0,by:why});mark('VHF11');return true}
/* входящая передача во время собственной передачи на том же канале не принимается (полудуплекс) */
rx=function(m){
  if(S.tx&&S.ch===m.ch){held=m;log('Наложение: во время вашей передачи на CH'+m.ch+' пришла передача «'+(m.from||'станция')+'». Вы передавали и не слышали её.','overlap',{kind:'rx_over_tx',ch:m.ch,from:m.from||''});mark('VHF09');
    hint('Пока нажат PTT, станция ничего не принимает. Отпустите PTT и прослушайте канал.');return}
  S.rxCh=m.ch;S.rxUntil=Date.now()+Math.max(2500,String(m.text||'').length*70);_rx(m)};
/* PTT: останавливает SCAN; передача поверх идущего приёма фиксируется */
ptt=function(on){
  if(on&&S.on&&!S.tx){
    scanOff('ptt','Сканирование остановлено: нажат PTT (передача на выбранном канале)');
    if(!S.dist&&S.rxCh===S.ch&&Date.now()<(S.rxUntil||0)){
      log('Наложение: PTT нажат во время приёма на CH'+S.ch+'. Сначала дослушайте и убедитесь, что канал свободен.','overlap',{kind:'tx_over_rx',ch:S.ch});mark('VHF09');
      try{speechSynthesis.cancel()}catch(e){}
      hint('Канал был занят: передача идёт поверх чужой. Перед передачей слушайте канал.')}}
  const was=S.tx;_ptt(on);
  if(!on&&was&&held){const m=held;held=null;setTimeout(()=>{S.rxCh=m.ch;S.rxUntil=Date.now()+Math.max(2500,String(m.text||'').length*70);_rx(m)},700)}};
/* Частоты и тип канала на экране */
draw=function(){_draw();
  if(!S.on||S.menu||S.leaf)return;const L=$('lcd');if(!L||typeof chPlan!=='function')return;const c=chPlan(S.ch);if(!c)return;
  const sim=L.querySelector('.sim');if(!sim)return;
  const d=document.createElement('div');d.className='chf';
  d.textContent=(c.mode==='duplex'?'ДУПЛЕКС':'СИМПЛЕКС')+' · TX '+c.tx_mhz.toFixed(3)+' · RX '+c.rx_mhz.toFixed(3);
  d.style.cssText='font-size:13px;opacity:.85;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis';
  sim.before(d)};
/* Сигнал бедствия по DSC: наблюдение за CH16 не должно прерываться сканированием */
if(_da){dscAlarm=function(){_da();if(S.on&&scanOff('dsc_alarm','Тревога DSC: сканирование выключено, включено двойное наблюдение с CH16')){S.dw=1;const b=$('dw');if(b)b.setAttribute('aria-pressed',true);draw()}}}
draw();
})();
