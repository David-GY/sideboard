import { createHash,timingSafeEqual } from 'node:crypto';
import { getCache } from '@vercel/functions';
import { QueueClient } from '@vercel/queue';

export const INTERVAL=300000;
export const topic='sideboard-refresh-v1';
export const cache=getCache({namespace:'sideboard-fallback-v1'});
export const queue=new QueueClient({region:'iad1'});
export const base='https://sideboard-push.vercel.app';
export const raw='https://raw.githubusercontent.com/David-GY/sideboard/refs/heads/feeds/';
export const nowSlot=()=>Math.floor(Date.now()/INTERVAL);
export const auth=()=>({Authorization:'Bearer '+process.env.SIDEBOARD_JOB_TOKEN});

export function authorized(input){
  const secret=process.env.SIDEBOARD_JOB_TOKEN;
  if(!secret||typeof input!=='string') return false;
  const digest=s=>createHash('sha256').update(s).digest();
  return timingSafeEqual(digest(input),digest('Bearer '+secret));
}

export async function enqueue(slot){
  const delaySeconds=Math.max(0,Math.ceil((slot*INTERVAL-Date.now())/1000));
  await queue.send(topic,{slot},{delaySeconds,idempotencyKey:'sideboard-slot-'+slot,retentionSeconds:3600});
}

export async function github(file){
  try{
    const response=await fetch(raw+file+'?v='+nowSlot(),{signal:AbortSignal.timeout(6000),cache:'no-store'});
    return response.ok?await response.json():null;
  }catch{return null;}
}
