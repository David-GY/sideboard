(()=>{
  const status=document.querySelector('#status'), root=document.querySelector('#live');
  const button=document.querySelector('#refresh');
  let data=null, busy=false;
  const ttl=12*60*1000;
  const fresh=value=>{
    const age=Date.now()-Date.parse(value);
    return Number.isFinite(age)&&age>=-60000&&age<=ttl;
  };
  function render(){
    root.replaceChildren();
    if(!data||!fresh(data.generatedAt)){
      status.textContent='Live status unavailable. Refresh to check again.';
      return;
    }
    const groups=(data.liveLeagues||[]).map(g=>({...g,events:(g.events||[]).filter(e=>fresh(e.observed))}))
      .filter(g=>g.events.length);
    status.textContent=groups.length?groups.reduce((n,g)=>n+g.events.length,0)+' live events · Manila time':
      'No confirmed live events in the sources checked.';
    for(const group of groups){
      const section=document.createElement('section'), title=document.createElement('h2');
      title.textContent=group.label+' · '+group.events.length+' live';
      section.append(title);
      const list=document.createElement('ul');
      for(const event of group.events){
        const li=document.createElement('li'), a=document.createElement('a');
        try{
          const url=new URL(event.url);
          if(url.protocol==='https:'){a.href=url.href;a.target='_blank';a.rel='noopener noreferrer';}
        }catch{}
        a.textContent=event.title;
        li.append(a);
        if(event.score){const score=document.createElement('small');score.textContent=' · '+event.score;li.append(score);}
        list.append(li);
      }
      section.append(list);root.append(section);
    }
  }
  async function read(url){
    const response=await fetch(url,{cache:'no-store',signal:AbortSignal.timeout(8000)});
    if(!response.ok)throw Error('Source unavailable');
    const result=await response.json();
    if(!Array.isArray(result.liveLeagues))throw Error('Missing live league data');
    return result;
  }
  async function sync(){
    if(busy)return;
    busy=true;button.disabled=true;
    try{
      const config=window.SIDEBOARD_CONFIG||{};
      const primary=config.feeds?config.feeds+'leagues.json?v='+Math.floor(Date.now()/60000):'/api/leagues';
      let next;
      try{next=await read(primary);if(!fresh(next.generatedAt))throw Error('Stale feed');}catch(e){if(!config.push)throw e;
        const fallback=new URL('clock',config.push);fallback.searchParams.set('action','widget');
        next=await read(fallback);
      }
      data=next;render();
    }catch{data=null;render();}
    finally{busy=false;button.disabled=false;}
  }
  button.onclick=sync;
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)sync();});
  setInterval(sync,30000);
  sync();
})();
