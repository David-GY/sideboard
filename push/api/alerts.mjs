import { createHash, timingSafeEqual } from 'node:crypto';
import { del, get, list, put } from '@vercel/blob';
import { getCache } from '@vercel/functions';
import webpush from 'web-push';

const follows = new Set(['gsw','tomoa','japan','ami','t1lol','lewis','sen','prx','t1val','secret','ateneo','saintjude','wolfe','eala']);
const digest = value => createHash('sha256').update(value).digest();
const validSecret = (input, expected) => typeof expected === 'string' && expected.length >= 16
  && typeof input === 'string' && timingSafeEqual(digest(input), digest(expected));
const tokenPattern = /^[A-Za-z0-9_-]{43}$/;
const delivered=getCache({namespace:'sideboard-delivery-v1'});

function validSubscription(input) {
  if (!input || typeof input.endpoint !== 'string' || input.endpoint.length > 1000) return false;
  let url;
  try { url = new URL(input.endpoint); } catch { return false; }
  const host = url.hostname;
  const supported = host === 'fcm.googleapis.com' || host === 'updates.push.services.mozilla.com'
    || host === 'web.push.apple.com' || host.endsWith('.push.apple.com')
    || /^[a-z0-9-]+\.notify\.windows\.com$/.test(host);
  return supported && url.protocol === 'https:' && !url.port && !url.username && !url.password
    && !url.hash && url.pathname.length > 7
    && /^[A-Za-z0-9_-]{87}$/.test(input.keys?.p256dh || '')
    && /^[A-Za-z0-9_-]{22}$/.test(input.keys?.auth || '');
}

const devicePath = token => 'devices/' + digest(token).toString('hex') + '.json';
const selection = (items, allowed) => Array.isArray(items)
  ? [...new Set(items.filter(id => allowed.has(id)))].slice(0,allowed.size) : [];
const settings = body => ({
  subscription:{endpoint:body.subscription.endpoint,keys:{
    p256dh:body.subscription.keys.p256dh,auth:body.subscription.keys.auth,
  }},
  follows:selection(body.follows,follows),
});

async function read(path) {
  const blob = await get(path,{access:'private',useCache:false});
  return blob?.statusCode === 200 ? new Response(blob.stream).json() : null;
}

async function send(device, event) {
  const ids = (event.ids||[]).filter(id=>device.follows?.includes(id));
  const names = ids.map(id=>event.labels?.[event.ids.indexOf(id)]).filter(Boolean);
  const title = names.length ? names.join(' / ')+(event.kind==='live'?' is live':' starts soon') : event.title;
  const payload = JSON.stringify({title,ids,kind:event.kind,body:event.body,tag:event.id,page:event.page});
  try {
    await webpush.sendNotification(device.subscription,payload,{
      TTL:Math.min(900,Math.max(60,event.ttl||600)),urgency:'high',topic:event.id,timeout:7000,
    });
    return {state:'sent'};
  } catch (error) {
    const statusCode=Number(error.statusCode)||null;
    const providerCode=typeof error.code==='string'&&/^[A-Z_]{2,35}$/.test(error.code)?error.code:null;
    console.warn('Push provider response',statusCode||providerCode||error.name);
    return {state:[404,410].includes(statusCode)?'expired':'failed',statusCode,providerCode};
  }
}

function matches(device,event) {
  return event.ids.some(id=>device.follows?.includes(id));
}

function alertEvents(input) {
  return (Array.isArray(input) ? input : []).slice(0,50).filter(event =>
    event && typeof event.id==='string' && /^[a-f0-9]{24}$/.test(event.id)
    && typeof event.title==='string' && event.title.length<=100
    && typeof event.body==='string' && event.body.length<=210
    && event.page==='watchlist' && ['start','live'].includes(event.kind)
    && Array.isArray(event.ids) && event.ids.length>0 && event.ids.every(id=>follows.has(id)));
}

export default async function handler(req,res) {
  const origin = req.headers.origin;
  const allowed = origin && origin===process.env.SIDEBOARD_ORIGIN;
  if (allowed) {
    res.setHeader('Access-Control-Allow-Origin',origin);
    res.setHeader('Access-Control-Allow-Headers','Content-Type, Authorization');
    res.setHeader('Access-Control-Allow-Methods','GET, POST, PUT, DELETE, OPTIONS');
    res.setHeader('Vary','Origin');
  }
  res.setHeader('Cache-Control','no-store');
  res.setHeader('X-Content-Type-Options','nosniff');
  if (req.method==='OPTIONS') return res.status(allowed?204:403).end();

  const action = req.query.action;
  if (origin && !allowed) return res.status(403).json({error:'Origin not allowed'});
  if (action==='config' && req.method==='GET') {
    return res.json({key:process.env.VAPID_PUBLIC_KEY||null});
  }
  if (Number(req.headers['content-length'])>65536) return res.status(413).json({error:'Request too large'});
  let body;
  try { body = typeof req.body==='string' ? JSON.parse(req.body) : req.body || {}; }
  catch { return res.status(400).json({error:'Invalid request'}); }
  const token = String(req.headers.authorization||'').replace(/^Bearer /,'');
  try {
    if (action==='tick' && req.method==='POST') {
      if (!validSecret(token,process.env.SIDEBOARD_JOB_TOKEN)) return res.status(403).json({error:'Unauthorized'});
      const events = alertEvents(body.events);
      if (!events.length) return res.json({sent:0,failed:0,expired:0});
      webpush.setVapidDetails(process.env.VAPID_CONTACT,process.env.VAPID_PUBLIC_KEY,process.env.VAPID_PRIVATE_KEY);
      const {blobs} = await list({prefix:'devices/',limit:40});
      const counts = {sent:0,failed:0,expired:0};
      await Promise.all(blobs.map(async blob=>{
        const device = await read(blob.pathname);
        if (!device) return;
        for (const event of events.filter(e=>matches(device,e))) {
          const deliveryKey=blob.pathname+':'+event.id;
          const wasSent=await delivered.get(deliveryKey).catch(()=>false);
          if(wasSent) continue;
          const result = await send(device,event);
          counts[result.state]++;
          if(result.state==='sent'){
            await delivered.set(deliveryKey,true,{ttl:3*86400}).catch(()=>{});
          }
          if (result.state==='expired') break;
        }
      }));
      return res.json(counts);
    }

    if (!allowed) return res.status(403).json({error:'Open the Sideboard app to manage this device'});
    if (!tokenPattern.test(token)) return res.status(401).json({error:'Device credential required'});
    const path = devicePath(token);
    if (action==='test' && req.method==='POST') {
      const device = await read(path);
      if (!device) return res.status(404).json({error:'Enable notifications first'});
      webpush.setVapidDetails(process.env.VAPID_CONTACT,process.env.VAPID_PUBLIC_KEY,process.env.VAPID_PRIVATE_KEY);
      const result = await send(device,{title:'Sideboard test',kind:'test',body:'Notifications are working on this device.',
        id:'sideboard-test',page:'watchlist'});
      if(result.state==='sent') return res.json({result:'sent'});
      if(result.state==='expired') return res.status(410).json({error:'The push provider expired this subscription. Turn alerts off, then enable them again.'});
      const code=result.statusCode||result.providerCode;
      return res.status(502).json({error:'The push provider could not deliver the test'+(code?' ('+code+').':'.')});
    }
    if (action!=='device') return res.status(404).json({error:'Route not found'});
    const previous = await read(path);
    if (req.method==='DELETE') {
      if (previous) await del(path);
      return res.status(204).end();
    }
    if (!['POST','PUT'].includes(req.method)) return res.status(405).json({error:'Method not allowed'});
    if (!previous && !(req.method==='POST' && validSecret(body.code,process.env.SIDEBOARD_INSTALL_CODE))) {
      return res.status(403).json({error:'Check your Sideboard setup code'});
    }
    if (!validSubscription(body.subscription)) return res.status(400).json({error:'This browser subscription is unsupported'});
    await put(path,JSON.stringify(settings(body)),{access:'private',addRandomSuffix:false,
      allowOverwrite:true,contentType:'application/json'});
    return res.json({registered:true});
  } catch (error) {
    console.error('Sideboard request failed',error.name);
    return res.status(503).json({error:'Alert service unavailable. Try again shortly.'});
  }
}
