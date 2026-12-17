// Public Chess.com player handles for Speed Chess Championship XI.
const sccPlayers=[
  ['Carlsen','magnuscarlsen',/\b(?:carlsen|magnus)\b/i],
  ['Movahed','sina-movahed',/\bmovahed\b/i],
  ['Keymer','vincentkeymer',/\bkeymer\b/i],
  ['Abdusattorov','chesswarrior7197',/\b(?:abdusattorov|nodirbek)\b/i],
  ['Nakamura','hikaru',/\b(?:hikaru|nakamura)\b/i],
  ['Sarin','nihalsarin',/\b(?:nihal|sarin)\b/i],
  ['Lazavik','denlaz',/\blazavik\b/i],
  ['Praggnanandhaa','rpragchess',/\bpragg(?:nanandhaa)?\b/i],
  ['Firouzja','firouzja2003',/\b(?:alireza|firouzja)\b/i],
  ['Sindarov','javokhir_sindarov05',/\b(?:sindarov|javokhir)\b/i],
  ['Caruana','fabianocaruana',/\b(?:caruana|fabiano|fabi)\b/i],
  ['Niemann','hansontwitch',/\bniemann\b/i],
  ['So','gmwso',/\bwesley\b/i],
  ['Artemiev','sibelephant',/\bartemiev\b/i],
  ['Erdogmus','legendisback1',/\berdogmus\b/i],
  ['Andreikin','fairchess_on_youtube',/\bandreikin\b/i]
];

function sccMatch(row){
  if(!/\b(?:speed chess championship|SCC)\b/i.test(row.title||'')) return null;
  const title=row.title.normalize('NFD').replace(/[\u0300-\u036f]/g,'');
  const players=sccPlayers.filter(p=>p[2].test(title));
  if(players.length!==2) return null;
  // Keep the same panel when a scheduled card becomes the broadcast.
  return players.map(p=>p[1]).sort().join('.');
}
