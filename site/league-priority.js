// Preserve the user's ordering within live and non-live groups.
(function(root){
  function orderLeagues(groups, preferred, defaults){
    const order=[...new Set([...(Array.isArray(preferred)?preferred:[]),...defaults])];
    const rank=id=>order.indexOf(id)<0?order.length:order.indexOf(id);
    return [...groups].sort((a,b)=>Number(b.live.length>0)-Number(a.live.length>0)||rank(a.id)-rank(b.id));
  }
  if(typeof module!=='undefined'&&module.exports)module.exports={orderLeagues};
  else root.SIDEBOARD_LEAGUE_PRIORITY={orderLeagues};
})(typeof window!=='undefined'?window:globalThis);
