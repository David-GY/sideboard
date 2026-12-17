import {randomBytes,createHash} from 'node:crypto';
import {get,put,del} from '@vercel/blob';
import {getCache} from '@vercel/functions';

const limits=getCache({namespace:'watchlist-create'});
const hash=s=>createHash('sha256').update(s).digest('hex');
export default async function handler(req,res){
  res.setHeader('Cache-Control','private, no-store');
  const origin=req.headers.origin;
  const web=origin && origin===process.env.SIDEBOARD_ORIGIN;
  if(origin&&!web)return res.status(403).end();
  if(web){
    res.setHeader('Access-Control-Allow-Origin',origin);
    res.setHeader('Access-Control-Allow-Headers','Authorization, Content-Type');
    res.setHeader('Access-Control-Allow-Methods','POST, GET, PUT, DELETE, OPTIONS');
    res.setHeader('Vary','Origin');
  }
  if(req.method==='OPTIONS')return res.status(204).end();
  const create=req.method==='POST';
  if(create&&!web)return res.status(403).end();
  const token=create?randomBytes(32).toString('base64url'):req.headers.authorization?.match(/^Bearer ([\w-]{43})$/)?.[1];
  if(!token)return res.status(401).end();
  const path='watchlists/'+hash(token)+'.json';
  try{
    let state={};
    let etag;
    if(!create){
      const blob=await get(path,{access:'private',useCache:false});
      if(!blob||blob.statusCode!==200)return res.status(404).end();
      state=await new Response(blob.stream).json();
      etag=blob.blob?.etag;
      if(req.method==='GET')return res.json({state});
      if(req.method==='DELETE'){await del(path);return res.status(204).end();}
      if(req.method!=='PUT')return res.status(405).end();
    }
    const changes=req.body?.changes;
    if(!changes||typeof changes!=='object'||Array.isArray(changes)||Object.keys(changes).length>250||
      Object.entries(changes).some(([k,v])=>!/^[a-z0-9][a-z0-9_-]{0,47}$/.test(k)||typeof v!=='boolean'))
      return res.status(400).end();
    const merged={...state,...changes};
    if(Object.keys(merged).length>250)return res.status(400).end();
    if(create){
      const key=hash(String(req.headers['x-real-ip']||req.headers['x-forwarded-for']||'unknown'));
      const n=Number(await limits.get(key)||0);
      if(n>=10)return res.status(429).end();
      await limits.set(key,n+1,{ttl:3600});
    }
    await put(path,JSON.stringify(merged),{access:'private',contentType:'application/json',addRandomSuffix:false,
      allowOverwrite:!create,...(etag?{ifMatch:etag}:{})});
    return res.json({state:merged,...(create?{token}:{})});
  }catch(error){
    return res.status(error.name?.includes('Precondition')?409:503).json({error:'Retry sync'});
  }
}
