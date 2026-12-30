const CACHE = 'sideboard-shell-v16';
const scope = new URL(self.registration.scope);
const shell = ['index.html','live-widget.html','live-widget.js','league-priority.js','controls.css','sideboard-config.js','sideboard-web.js','scc.js','roster.js','widget-sync.js','manifest.webmanifest','icons/icon-192.png?v=4','icons/sideboard.svg?v=4'];
const isPage = url => url.origin===scope.origin&&url.pathname.startsWith(scope.pathname);

self.addEventListener('install', event=>{
  event.waitUntil(caches.open(CACHE).then(cache=>cache.addAll(shell)).then(()=>self.skipWaiting()));
});
self.addEventListener('activate',event=>{
  event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(key=>key.startsWith('sideboard-shell-')&&key!==CACHE)
    .map(key=>caches.delete(key)))).then(()=>self.clients.claim()));
});
self.addEventListener('fetch',event=>{
  const request=event.request;
  const url=new URL(request.url);
  if(request.method!=='GET'||!isPage(url)) return;
  if(request.mode==='navigate'){
    event.respondWith((async()=>{
      try {
        const response=await fetch(request);
        if(response.ok){
          const cache=await caches.open(CACHE);
          await cache.put(new URL('index.html',scope),response.clone());
          return response;
        }
        return (await caches.match(new URL('index.html',scope)))||response;
      } catch {
        return (await caches.match(new URL('index.html',scope)))||Response.error();
      }
    })());
  } else if(shell.some(file=>new URL(file,scope).pathname===url.pathname)){
    event.respondWith(fetch(request).catch(async()=> (await caches.match(request))||Response.error()));
  }
});
async function showWatchlistPush(message){
  if(message?.page!=='watchlist') return;
  const test=message.kind==='test'&&message.tag==='sideboard-test';
  if(!test){
    if(!['live','start'].includes(message.kind)||!Array.isArray(message.ids)||!message.ids.length) return;
    const cache=await caches.open('sideboard-alert-settings');
    const saved=await cache.match(new URL('alert-follows',scope));
    if(saved){
      const ids=await saved.json();
      if(!message.ids.some(id=>ids.includes(id))) return;
    }
  }
  await self.registration.showNotification(message.title,{
    body:message.body,
    tag:message.tag,
    icon:new URL('icons/icon-192.png?v=4',scope).href,
    badge:new URL('icons/badge-96.png?v=4',scope).href,
    data:{page:'watchlist'},
  });
}
self.addEventListener('push',event=>{
  try { event.waitUntil(showWatchlistPush(event.data.json())); } catch {}
});
self.addEventListener('notificationclick',event=>{
  event.notification.close();
  const url=new URL('./',scope);
  event.waitUntil((async()=>{
    const existing=(await self.clients.matchAll({type:'window',includeUncontrolled:true}))
      .find(client=>client.url===url.href);
    if(existing) return existing.focus();
    const appWindow=(await self.clients.matchAll({type:'window',includeUncontrolled:true}))
      .find(client=>isPage(new URL(client.url)));
    if(appWindow){
      const moved=await appWindow.navigate(url.href);
      if(moved) return moved.focus();
    }
    return self.clients.openWindow(url.href);
  })());
});
