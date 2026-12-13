/* Оформление интерфейса: плашка режима, объединённый раздел «Слушатели и сеансы» */
(function(){
function updBadge(){const b=document.querySelector('.top .badge');if(b)b.hidden=!!(A.user&&V.tab!=='trainer')}
const _st=showTab;showTab=function(k,sub){_st(k,sub);updBadge()};
const _rt=renderTabs;renderTabs=function(){_rt();updBadge()};
const _cm=cabMenu;cabMenu=function(){const g=_cm();g.forEach(([h,items])=>{if(h!=='Инструктор')return;
  const i=items.findIndex(x=>x[0]==='members');if(i>=0)items.splice(i,1);
  const j=items.findIndex(x=>x[0]==='sessions');if(j>=0)items[j]=['sessions','Слушатели и сеансы']});return g};
cabSessions=function(v){cabMembers(v);const h=v.querySelector('h1'),n=h&&h.parentNode.querySelector('p');
  if(h)h.textContent='Слушатели и сеансы';
  if(n)n.textContent='Все слушатели ваших групп. У тех, кто сейчас занимается, видны этап, канал и сбои, а в карточке слушателя доступны пауза, помехи, реплика собеседника и возврат к контрольной точке. «Запустить» начинает учебное упражнение; экзамен начинает сам слушатель.'};
updBadge();
})();
