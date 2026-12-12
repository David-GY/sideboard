const CACHE = 'sideboard-shell-v6';
const scope = new URL(self.registration.scope);
const shell = ['index.html','controls.css','sideboard-config.js','sideboard-web.js','manifest.webmanifest','icons/icon-192.png'];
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
self.addEventListener('push',event=>{
  let message={};
  try { message=event.data?.json()||{}; } catch {}
  const page=message.page==='leagues'?'leagues':'watchlist';
  event.waitUntil(self.registration.showNotification(message.title||'Sideboard',{
    body:message.body||'Open Sideboard to see what’s on.',
    tag:message.tag||'sideboard',
    icon:new URL('icons/icon-192.png',scope).href,
    badge:new URL('icons/badge-96.png',scope).href,
    data:{page},
  }));
});
self.addEventListener('notificationclick',event=>{
  event.notification.close();
  const url=new URL(event.notification.data?.page==='leagues'?'?page=leagues':'./',scope);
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
