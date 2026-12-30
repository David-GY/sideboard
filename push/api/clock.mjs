import { authorized,cache,enqueue,nowSlot,github } from '../lib/clock.mjs';

export default async function handler(req,res){
  res.setHeader('Cache-Control','no-store');
  res.setHeader('X-Content-Type-Options','nosniff');
  const origin=req.headers.origin;
  if(origin&&origin!==process.env.SIDEBOARD_ORIGIN) return res.status(403).end();
  if(origin){
    res.setHeader('Access-Control-Allow-Origin',origin);
    res.setHeader('Vary','Origin');
  }
  const action=req.query.action;
  if(req.method==='POST'&&action==='start'){
    if(!authorized(req.headers.authorization)) return res.status(403).end();
    await enqueue(nowSlot());
    return res.status(202).json({queued:true});
  }
  if(req.method!=='GET') return res.status(405).end();
  if(action==='health') return res.json(await cache.get('status')||{});
  if(action==='widget'){
    const published=await github('leagues.json');
    const cached=await cache.get('feed:leagues');
    const data=[published,cached].filter(d=>Array.isArray(d?.liveLeagues)).sort((a,b)=>Date.parse(b.generatedAt)-Date.parse(a.generatedAt))[0];
    return data?res.json({generatedAt:data.generatedAt,liveLeagues:data.liveLeagues}):res.status(404).end();
  }
  if(!['watchlist','leagues'].includes(action)) return res.status(404).end();
  const data=await cache.get('feed:'+action);
  return data?res.json(data):res.status(404).end();
}
