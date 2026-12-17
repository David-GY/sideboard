(()=>{
  const box=document.querySelector('#widget-pair');
  if(!config.push||isLeaguePage)return;
  box.hidden=false;
  const endpoint=new URL('watchlist',config.push);
  const key='sideboard.link.v1',queue=key+'.pending';
  const status=query('#pair-status'),field=query('#pair-key'),button=query('#pair-start'),remove=query('#pair-remove');
  const pending=()=>JSON.parse(localStorage.getItem(queue)||'{}');
  const token=()=>localStorage.getItem(key);
  function controls(){
    button.textContent=token()?'Copy widget key':'Pair Android widget';
    remove.hidden=!token();
  }
  async function call(method,secret,changes){
    const r=await fetch(endpoint,{method,cache:'no-store',signal:AbortSignal.timeout(10000),
      headers:{...(secret?{Authorization:'Bearer '+secret}:{}),...(changes?{'Content-Type':'application/json'}:{})},
      body:changes?JSON.stringify({changes}):undefined});
    if(!r.ok)throw Error(String(r.status));
    return r.status===204?{}:r.json();
  }
  let busy=false;
  async function sync(){
    const secret=token();
    if(!secret||busy||document.hidden)return;
    busy=true;
    try{
      const delta=pending(),write=Object.keys(delta).length>0;
      const {state}=await call(write?'PUT':'GET',secret,write?delta:null);
      if(secret!==token())return;
      const remain=pending();
      for(const [id,on] of Object.entries(delta))if(remain[id]===on)delete remain[id];
      localStorage.setItem(queue,JSON.stringify(remain));
      const merged={...state,...remain};
      const next=allIds.filter(id=>merged[id]??false);
      if(next.length!==followed.size||next.some(id=>!followed.has(id))){
        followed=new Set(next);
        localStorage.setItem(followsKey,JSON.stringify(next));
        for(const update of rosterUpdates)update();
        render();
        window.dispatchEvent(new Event('sideboard-follows-changed'));
      }
      status.textContent='Linked · open the widget and refresh to pull changes.';
    }catch(e){
      if(e.message==='404'){
        localStorage.removeItem(key);localStorage.removeItem(queue);controls();
        status.textContent='Link expired. Pair again.';
      }else status.textContent='Waiting to sync. Your choices are saved here.';
    }finally{busy=false;}
  }
  window.addEventListener('sideboard-edit',e=>{
    if(!token()&&!button.disabled)return;
    localStorage.setItem(queue,JSON.stringify({...pending(),[e.detail]:followed.has(e.detail)}));
    sync();
  });
  button.onclick=async()=>{
    button.disabled=true;
    try{
      if(!token()){
        const packet=Object.fromEntries(allIds.map(id=>[id,followed.has(id)]));
        const created=await call('POST',null,packet);
        localStorage.setItem(key,created.token);
      }
      controls();
      try{await navigator.clipboard.writeText(token());status.textContent='Private key copied. Paste in the Sideboard widget app. Keep it secret.';}
      catch{field.hidden=false;field.value=token();field.select();status.textContent='Copy this private key into the widget app. Keep it secret.';}
    }catch{status.textContent='Could not create a link. Try again later.';}
    finally{button.disabled=false;}
  };
  remove.onclick=async()=>{
    if(!confirm('Delete the shared list and disconnect all paired widgets? Your local choices will stay.'))return;
    try{await call('DELETE',token());}catch(e){if(e.message!=='404'){status.textContent='Unable to disconnect. Try again.';return;}}
    localStorage.removeItem(key);localStorage.removeItem(queue);field.hidden=true;field.value='';
    controls();status.textContent='Disconnected.';
  };
  controls();sync();setInterval(sync,30000);
  for(const event of ['online','focus','storage'])window.addEventListener(event,ev=>{
    if(event!=='storage'||ev.key===key||ev.key===followsKey){controls();sync();}
  });
  document.addEventListener('visibilitychange',sync);
})();
