(()=>{
  const config=window.SIDEBOARD_CONFIG||{};
  const button=document.querySelector('#alerts-open');
  if(!button) return;
  const dialog=document.querySelector('#alerts-dialog');
  const status=document.querySelector('#alert-status');
  const install=document.querySelector('#install-app');
  const enable=document.querySelector('#alerts-enable');
  const test=document.querySelector('#alerts-test');
  const stop=document.querySelector('#alerts-stop');
  const code=document.querySelector('#alerts-code');
  const leagueBox=document.querySelector('#alert-leagues');
  const deviceKey='sideboard.push-device.v1';
  const leagueKey='sideboard.alert-leagues.v1';
  const followKey='sideboard.follows.v2';
  const choices={
    nba:'NBA',climb:'Bouldering',skate:'Women’s figure skating',chess:'Chess',
    lol:'League of Legends',geo:'GeoGuessr',val:'Valorant',uaap:'UAAP',
  };
  const everyone=['gsw','tomoa','japan','ami','t1lol','lewis','sen','prx','t1val','secret','ateneo','saintjude'];
  const read=(key,defaultValue)=>{
    try { return JSON.parse(localStorage.getItem(key))??defaultValue; } catch { return defaultValue; }
  };
  const save=(key,value)=>localStorage.setItem(key,JSON.stringify(value));
  const notify=message=>{status.textContent=message;};
  const isApple=/iPhone|iPad|iPod/.test(navigator.userAgent)||
    (navigator.platform==='MacIntel'&&navigator.maxTouchPoints>1);
  const installed=matchMedia('(display-mode: standalone)').matches||navigator.standalone;
  const support=Boolean(config.push&&navigator.serviceWorker&&'PushManager' in window&&'Notification' in window);
  let installPrompt;
  window.addEventListener('beforeinstallprompt',event=>{
    event.preventDefault();
    installPrompt=event;
    install.hidden=false;
  });
  window.addEventListener('appinstalled',()=>{installPrompt=null;install.hidden=true;});
  if(!installed&&config.push){
    install.hidden=false;
    install.addEventListener('click',async()=>{
      if(installPrompt){
        await installPrompt.prompt();
        await installPrompt.userChoice;
        installPrompt=null;
        return;
      }
      notify(isApple?'In Safari, tap Share, then Add to Home Screen. Open Sideboard from its new icon.':
        'Use your browser menu and choose Install app or Add to Home screen.');
    });
  }

  const ready=config.push&&navigator.serviceWorker
    ?navigator.serviceWorker.register('./sw.js',{scope:'./'}).then(()=>navigator.serviceWorker.ready).catch(()=>null)
    :Promise.resolve(null);
  let busy=false;
  let lastSignature='';
  let writes=Promise.resolve();
  const updateButtons=()=>{
    const device=read(deviceKey,null);
    enable.hidden=!!device;
    enable.disabled=!support;
    test.hidden=!device;
    stop.hidden=!device;
    document.querySelector('#alerts-code-row').hidden=!!device||!support;
  };
  function encode(bytes){
    return btoa(String.fromCharCode(...bytes)).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
  }
  function decode(value){
    const base=value.replace(/-/g,'+').replace(/_/g,'/');
    return Uint8Array.from(atob(base.padEnd(Math.ceil(base.length/4)*4,'=')),c=>c.charCodeAt(0));
  }
  async function api(action,method='GET',token,body){
    const url=new URL(config.push);
    url.searchParams.set('action',action);
    const response=await fetch(url,{
      method,
      headers:{...(token?{Authorization:'Bearer '+token}:{}),...(body?{'Content-Type':'application/json'}:{})},
      body:body?JSON.stringify(body):undefined,
      signal:AbortSignal.timeout(12000),
    });
    const data=response.status===204?{}:await response.json().catch(()=>({}));
    if(!response.ok) throw Error(data.error||'The alert service couldn’t complete the request.');
    return data;
  }
  const settings=sub=>({
    subscription:sub.toJSON(), follows:read(followKey,everyone), leagues:read(leagueKey,Object.keys(choices)),
  });
  function sync(){
    writes=writes.catch(()=>{}).then(async()=>{
      const saved=read(deviceKey,null);
      if(!saved||!support||busy) return;
      const registration=await ready;
      const sub=await registration?.pushManager.getSubscription();
      if(!sub){
        localStorage.removeItem(deviceKey);
        updateButtons();
        notify('This browser subscription ended. Turn on alerts again to reconnect it.');
        return;
      }
      const packet=settings(sub);
      const signature=JSON.stringify(packet);
      if(signature===lastSignature||signature===saved.signature) return;
      try {
        await api('device','PUT',saved.token,packet);
        lastSignature=signature;
        save(deviceKey,{...saved,signature});
        if(dialog.open) notify('Alert preferences saved on this device.');
      } catch { notify('Couldn’t sync alert preferences. Reopen Alerts to retry.'); }
    });
    return writes;
  }
  for(const [id,name] of Object.entries(choices)){
    const label=document.createElement('label');
    const input=document.createElement('input');
    input.type='checkbox';
    input.checked=read(leagueKey,Object.keys(choices)).includes(id);
    input.name='alert-league';
    input.value=id;
    input.addEventListener('change',()=>{
      save(leagueKey,[...leagueBox.querySelectorAll('input:checked')].map(item=>item.value));
      sync();
    });
    label.append(input,document.createTextNode(name));
    leagueBox.append(label);
  }
  button.addEventListener('click',()=>{
    updateButtons();
    if(!config.push) notify('Open the GitHub Pages edition to set up alerts.');
    else if(isApple&&!installed) notify('Add Sideboard to your Home Screen in Safari, then open it from the app icon.');
    else if(!support) notify('This browser doesn’t support background notifications.');
    else if(Notification.permission==='denied') notify('Notifications are blocked in your device settings.');
    else if(read(deviceKey,null)) notify('Alerts are enabled on this device.');
    else notify('Enter your Sideboard setup code to enable alerts on this device.');
    dialog.showModal();
    sync();
  });
  window.addEventListener('sideboard-follows-changed',sync);
  window.addEventListener('storage',event=>{if(event.key===followKey) sync();});
  window.addEventListener('online',sync);
  if(support&&read(deviceKey,null)) sync();

  enable.addEventListener('click',async()=>{
    if(!support||busy) return;
    if(isApple&&!installed){
      notify('Open Sideboard from its Home Screen icon first.');
      return;
    }
    const installCode=code.value.trim();
    if(!installCode){notify('Enter your Sideboard setup code first.');return;}
    busy=true;
    enable.disabled=true;
    try {
      const allowed=await Notification.requestPermission();
      if(allowed!=='granted') throw Error('Allow notifications in your browser or device settings.');
      notify('Registering this device…');
      const registration=await ready;
      if(!registration) throw Error('Couldn’t start the notification service worker.');
      const publicKey=(await api('config')).key;
      if(!publicKey) throw Error('Push setup is unavailable.');
      let subscription=await registration.pushManager.getSubscription();
      if(!subscription||encode(new Uint8Array(subscription.options.applicationServerKey||[]))!==publicKey){
        if(subscription) await subscription.unsubscribe();
        subscription=await registration.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:decode(publicKey)});
      }
      const token=encode(crypto.getRandomValues(new Uint8Array(32)));
      const packet=settings(subscription);
      await api('device','POST',token,{code:installCode,...packet});
      save(deviceKey,{token,signature:JSON.stringify(packet)});
      code.value='';
      lastSignature=JSON.stringify(packet);
      notify('Alerts are enabled. Send a test to check delivery.');
    } catch (error) { notify(error.message); }
    finally {busy=false;updateButtons();}
  });
  test.addEventListener('click',async()=>{
    const device=read(deviceKey,null);
    if(!device||busy) return;
    test.disabled=true;
    try {
      await api('test','POST',device.token);
      notify('Test sent to this device. Check your notifications.');
    } catch (error) {notify(error.message);}
    finally {test.disabled=false;}
  });
  stop.addEventListener('click',async()=>{
    const device=read(deviceKey,null);
    if(!device||busy) return;
    stop.disabled=true;
    busy=true;
    try {
      const registration=await ready;
      const sub=await registration?.pushManager.getSubscription();
      if(sub){
        const removed=await sub.unsubscribe();
        if(!removed) throw Error('Couldn’t turn off notifications for this device.');
      }
      try { await api('device','DELETE',device.token); } catch {}
      localStorage.removeItem(deviceKey);
      lastSignature='';
      notify('Alerts are off on this device.');
    } catch (error) {notify(error.message);}
    finally {stop.disabled=false;busy=false;updateButtons();}
  });
})();
