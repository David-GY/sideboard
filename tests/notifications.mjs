import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
import {createHash,timingSafeEqual} from 'node:crypto';
import test from 'node:test';

const read=file=>readFileSync(new URL('../'+file,import.meta.url),'utf8');

test('tick only sends selected watchlist participants, including shared matches',async()=>{
  const devices={one:['ami'],two:['lewis'],three:[],four:['sen']};
  const sent=[];
  const context={
    process:{env:{SIDEBOARD_JOB_TOKEN:'dummy-test-only-key'}},Response,createHash,timingSafeEqual,
    getCache:()=>({get:async()=>false,set:async()=>{}}),
    list:async()=>({blobs:Object.keys(devices).map(pathname=>({pathname}))}),
    get:async pathname=>({statusCode:200,stream:JSON.stringify({subscription:pathname,follows:devices[pathname]})}),
    webpush:{setVapidDetails(){},sendNotification:async(device,payload)=>sent.push([device,JSON.parse(payload)])},
  };
  const handler=vm.runInNewContext(read('push/api/alerts.mjs').replace(/^import .*$/gm,'')
    .replace('export default async function handler','async function handler')+'\nhandler',context);
  const start={id:'a'.repeat(24),page:'watchlist',kind:'start',ids:['ami'],title:'Ami starts soon',body:'Skating'};
  const events=[start,{...start,page:'leagues'},{...start,page:'philippines'},
    {...start,ids:['nba']},{...start,ids:['tomoa']},{...start,kind:'news'},
    {...start,kind:'live',ids:['prx','sen'],labels:['Paper Rex','Sentinels']}];
  await handler({method:'POST',query:{action:'tick'},headers:{authorization:'Bearer dummy-test-only-key'},
                 body:{events}}, {setHeader(){},json:r=>assert.equal(r.sent,2)});
  assert.deepEqual(sent.map(([id,p])=>[id,p.title,p.ids]).sort(),
    [['four','Sentinels is live',['sen']],['one','Ami starts soon',['ami']]]);
});

test('service worker blocks stale opt-outs, league alerts and news even offline',async()=>{
  const shown=[];
  const context={URL,self:{addEventListener(){},registration:{scope:'https://example.org/',
    showNotification:async title=>shown.push(title)}},
    caches:{open:async()=>({match:async()=>({json:async()=>['ami']})})}};
  const show=vm.runInNewContext(read('site/sw.js')+'\nshowWatchlistPush',context);
  const active={page:'watchlist',kind:'live',title:'Ami',ids:['ami']};
  for(const msg of [active,{...active,page:'leagues'},{...active,page:'philippines'},
    {...active,ids:['lewis']},{...active,ids:[]},{...active,kind:'news'},{}]) await show(msg);
  assert.deepEqual(shown,['Ami']);
});
