import { auth,base,cache,enqueue,github,nowSlot,queue } from '../lib/clock.mjs';

const ttl=3*60*60;
const stateTtl=7*24*60*60;

async function collect(slot,state){
  const response=await fetch(base+'/api/gather',{
    method:'POST',headers:{...auth(),'Content-Type':'application/json'},
    body:JSON.stringify(state),signal:AbortSignal.timeout(38000),
  });
  if(!response.ok) throw Error('Source collector returned '+response.status);
  const {feeds,upcoming,generatedAt,delivered,liveLeagues}=await response.json();
  for(const [key,isLeague] of [['watchlist',false],['leagues',true]]){
    await cache.set('feed:'+key,{generatedAt,feeds:Object.values(feeds).filter(
      row=>row.key.startsWith('league:')===isLeague),...(isLeague?{liveLeagues}: {})},{ttl});
  }
  // Save the fetched data before requesting delivery so a push outage
  // leaves fresh schedules visible and alerts eligible for retry.
  await cache.set('state',{previous:feeds,delivered},{ttl:stateTtl});
  let result={sent:0,failed:0,expired:0};
  if(upcoming.length){
    const sent=await fetch(base+'/api/alerts?action=tick',{
      method:'POST',headers:{...auth(),'Content-Type':'application/json'},
      body:JSON.stringify({events:upcoming}),signal:AbortSignal.timeout(14000),
    });
    if(!sent.ok) throw Error('Push dispatch returned '+sent.status);
    result=await sent.json();
    if(!result.failed){
      for(const alert of upcoming) delivered[alert.id]=generatedAt;
      await cache.set('state',{previous:feeds,delivered},{ttl:stateTtl});
    }
  }
  await cache.set('status',{lastTick:new Date().toISOString(),slot,source:'vercel',generatedAt,...result},{ttl});
  if(result.failed) throw Error('Push delivery incomplete');
}

export default queue.handleNodeCallback(async ({slot})=>{
  if(!Number.isInteger(slot)||slot>nowSlot()+1) return;
  // Queue the next tick first. Source failures and deployments then
  // cannot stop the recurring timer.
  await enqueue(Math.max(slot,nowSlot())+1);
  if(slot<nowSlot()-1) return;
  const prior=await cache.get('status');
  if(prior?.slot>=slot&&prior.failed===0) return;
  try{
    const latest=await github('watchlist.json');
    const githubAge=Date.now()-Date.parse(latest?.generatedAt);
    if(Number.isFinite(githubAge)&&githubAge<9*60000){
      await cache.set('status',{lastTick:new Date().toISOString(),slot,source:'github',
        generatedAt:latest.generatedAt,failed:0},{ttl});
      return;
    }
    const stored=await cache.get('state');
    const [previous,delivered]=await Promise.all([github('source-state.json'),github('alert-state.json')]);
    const baseFeeds={...(previous||{})};
    for(const [key,value] of Object.entries(stored?.previous||{})){
      if(!baseFeeds[key]||(Date.parse(value.updated)||0)>(Date.parse(baseFeeds[key].updated)||0)) baseFeeds[key]=value;
    }
    await collect(slot,{previous:baseFeeds,delivered:{...(delivered||{}),...(stored?.delivered||{})}});
  }catch(error){
    await cache.set('status',{lastTick:new Date().toISOString(),slot,source:'retrying',failed:1},{ttl});
    throw error;
  }
},{retry:(_,metadata)=>metadata.deliveryCount>=2?{acknowledge:true}:{afterSeconds:60}});
