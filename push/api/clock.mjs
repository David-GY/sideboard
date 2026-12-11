import { authorized,cache,enqueue,nowSlot } from '../lib/clock.mjs';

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
  if(!['watchlist','leagues'].includes(action)) return res.status(404).end();
  const data=await cache.get('feed:'+action);
  return data?res.json(data):res.status(404).end();
}
