const test=require('node:test');
const assert=require('node:assert/strict');
const {orderLeagues}=require('../site/league-priority.js');

test('live leagues always precede saved favorites; saved order breaks ties',()=>{
  const groups=[{id:'nba',live:[]},{id:'geo',live:[{}]},{id:'chess',live:[{}]},{id:'val',live:[]}];
  assert.deepEqual(orderLeagues(groups,['nba','chess','val','geo'],['nba','geo','chess','val']).map(x=>x.id),
    ['chess','geo','nba','val']);
  assert.deepEqual(groups.map(x=>x.id),['nba','geo','chess','val']);
  assert.deepEqual(orderLeagues(groups,null,['nba','geo','chess','val']).map(x=>x.id),
    ['geo','chess','nba','val']);
});
