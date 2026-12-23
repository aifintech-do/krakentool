/ krakentool data browser. Serves web/ over HTTP and answers table reads over a websocket.
/ Copyright (C) 2026 aifintech-do
/ SPDX-License-Identifier: GPL-3.0-or-later
/ Runs on kdb+, licensed separately by KX Systems, Inc. See NOTICE.
/ q kdb/browser.q localhost:5010 hdb -p 5012
/ An address follows that tickerplant. A path loads history.
/ Pass both so Live and History are tabs on one page.
/ No argument follows localhost:5010. An address follows that tickerplant.
/ A path loads a historical database. Pass both to serve live and history together.
/ The page calls mode, catalog, columns, rows, dates, subscribe, quote, range, ordercheck, orderplace, openorders, and ordercancel. It cannot evaluate arbitrary q.

.ktb.dir:{
  p:ssr[string .z.f;"\\";"/"];
  slash:last where "/"=p;
  $[null slash; ""; (slash+1)#p]
  };
.ktb.here:system "cd";
.ktb.kdb:.ktb.here,"/",.ktb.dir[];
.ktb.web:.ktb.here,"/",.ktb.dir[],"../web";
.ktb.addr:"";
.ktb.path:"";
{[a]
  if[":" in a; if[0=count .ktb.addr; .ktb.addr:a]];
  if[not ":" in a; if[0=count .ktb.path; .ktb.path:a]];
 } each .z.x;
.ktb.wantlive:(0=count .z.x) or 0<count .ktb.addr;
if[0=count .ktb.addr; .ktb.addr:"localhost:5010"];
.ktb.live:0b;
.ktb.history:0b;
.ktb.source:"";
.ktb.feedpid:"/tmp/kt-feed.pid";
.ktb.feedlog:"/tmp/kt-feed.log";
.ktb.feedchannels:{
  lines:@[read0; hsym `$.ktb.feedpid; {()}];
  if[0=count lines; :`ticker`trade];
  if[()~key hsym `$"/proc/",first lines; :`ticker`trade];
  text:raze @[system; "tr '\\0' ' ' < /proc/",(first lines),"/cmdline"; {""}];
  if[not text like "*--channels *"; :`ticker`trade];
  token:first " " vs last ("--channels " vs text);
  found:(),`ticker`trade`book`ohlc`level3 inter `$"," vs token;
  $[0=count found; `ticker`trade; found]
  };
.ktb.channels:.ktb.feedchannels[];
.ktb.clients:`int$();
if[0<count .ktb.path;
  .ktb.db:hsym `$.ktb.path;
  .ktb.filled:.Q.chk .ktb.db;
  system "l ",.ktb.path;
  .ktb.history:1b;
 ];

.ktb.limit:{[x]
  n:$[(abs type x) in 5 6 7 8 9h; "j"$x; 10h=type x; "J"$x; 200];
  1|n&2000
  };
.ktb.asSym:{[x] $[(abs type x)=11h; x; 10h=type x; `$x; `]};
.ktb.asDate:{[x]
  if[14h=abs type x; :x];
  s:.ktb.s x;
  if[0=count s; :0Nd];
  s:ssr[s;"-";"."];
  d:@[{"D"$x}; s; {0Nd}];
  if[null d; '"expected a date"];
  d
  };
.ktb.view:{[which]
  kind:"";
  day:0Nd;
  if[10h=type which; kind:which];
  if[-11h=type which; kind:string which];
  if[99h=type which;
    if[`view in key which; kind:.ktb.s which`view];
    if[`date in key which; day:.ktb.asDate which`date]
   ];
  `kind`day!(kind; day)
  };
.ktb.table:{[name]
  t:.ktb.asSym name;
  if[not t in tables[]; '"unknown table"];
  t
  };
.ktb.catalog:{[which]
  names:asc tables[];
  parsed:.ktb.view which;
  kind:parsed`kind;
  day:parsed`day;
  if[(kind~"history") and (not null day) and not day in .ktb.week[]; '"date is outside the last week"];
  if[kind~"history"; names:names inter `ohlcv1d`ohlcv1m`trades`ownOrders`ownTrades];
  if[kind~"live"; names:names except `ohlcv1d`ohlcv1m`trades`ownOrders`ownTrades];
  {[n;day]
    t:value n;
    rows:$[(not null day) and `date in cols t; count select from t where date=day; count t];
    `name`rows`columns!(string n; rows; string cols t)
   }[;day] each names
  };
.ktb.week:{[]
  lastDay:max (.z.d; max .Q.pv);
  firstDay:lastDay-6;
  .Q.pv where .Q.pv within (firstDay; lastDay)
  };
.ktb.dates:{[ignored]
  if[not .ktb.history; :()];
  ssr[;".";"-"] each string .ktb.week[]
  };
.ktb.columns:{[name]
  m:0!meta value .ktb.table name;
  flip `c`t`f`a!(string m`c; string each m`t; string m`f; string m`a)
  };
.ktb.plain:{[data]
  if[98h<>type data; :data];
  {[data;c]
    v:data c;
    $[11h=type first v; ![data; (); 0b; (enlist c)!enlist {raze string x} each v]; data]
   }/[data; cols data]
  };
.ktb.day:{[data;day;wanted;lim]
  slice:$[null wanted;
    select from data where date=day;
    select from data where date=day, sym=wanted];
  if[`time in cols slice; slice:`time xdesc slice];
  lim sublist slice
  };
.ktb.rows:{[spec]
  name:spec;
  lim:200;
  wanted:`;
  if[99h=type spec;
    name:$[`table in key spec; spec`table; `];
    lim:$[`limit in key spec; .ktb.limit spec`limit; 200];
    wanted:$[`sym in key spec; .ktb.asSym spec`sym; `];
   ];
  t:.ktb.table name;
  data:value t;
  if[`date in cols data;
    day:0Nd;
    if[(99h=type spec) and `date in key spec; day:.ktb.asDate spec`date];
    if[not null day;
      if[not day in .ktb.week[]; '"date is outside the last week"];
      if[not day in .Q.pv; :()];
      :.ktb.plain .ktb.day[data; day; wanted; lim]
     ];
    days:desc .Q.pv;
    acc:();
    i:0;
    while[(i<count days) and lim>count acc;
      slice:.ktb.day[data; days i; wanted; lim-count acc];
      acc:$[0=count acc; slice; acc,slice];
      i+:1
     ];
    :.ktb.plain acc
   ];
  data:0!data;
  if[not null wanted; if[`sym in cols data; data:select from data where sym=wanted]];
  if[`time in cols data; data:`time xdesc data];
  .ktb.plain lim sublist data
  };
.ktb.mode:{[ignored] `live`source`history`channels!(.ktb.live; .ktb.source; .ktb.history; string .ktb.channels)};
.ktb.ip:{0x0 sv "x"$"I"$/: "." vs x};
.ktb.own24:{
  raw:system "hostname -I";
  if[0h=type raw; raw:" " sv raw];
  if[not 10h=type raw; :`int$()];
  raw:raw except "\r\n\t";
  toks:" " vs raw;
  toks:toks where {all x in .Q.n,"."} each toks;
  toks:toks where 4=count each "." vs/: toks;
  distinct (.ktb.ip each toks) div 256
  };
.ktb.nets:.ktb.own24[];
.ktb.local:{
  a:.z.a;
  if[not -6h=type a; :0b];
  if[127=a div 16777216; :1b];
  (a div 256) in .ktb.nets
  };
.ktb.asint:{[x]
  $[(abs type x) in 5 6 7 8 9h; "j"$x; 10h=type x; "J"$x; 0Nj]
  };
.ktb.symok:{[s]
  t:$[10h=type s; s; -11h=type s; string s; ""];
  parts:"/" vs t;
  if[2<>count parts; :0b];
  if[any 0=count each parts; :0b];
  all {all x in .Q.A,.Q.n} each parts
  };
.ktb.channames:{[raw]
  items:$[0h=type raw; raw; 10h=type raw; enlist raw; ()];
  (),.ktb.order inter `$items
  };
.ktb.order:`ticker`trade`book`ohlc`level3;
.ktb.bookok:10 25 100 500 1000;
.ktb.ohlcok:1 5 15 30 60 240 1440 10080 21600;
.ktb.l3ok:10 100 1000;
.ktb.addrok:{[addr]
  parts:":" vs addr;
  if[2<>count parts; :0b];
  if[0=count parts 1; :0b];
  if[not all (parts 1) in .Q.n; :0b];
  all (parts 0) in .Q.an,"."
  };
.ktb.note:{[lines]
  if[10h=type lines; lines:enlist lines];
  if[0=count lines; :""];
  hit:lines where {any x like/: ("*ERROR*";"*Error*";"*subscribed*";"*watching*") } each lines;
  if[0=count hit; :""];
  line:last hit;
  if[any line like/: ("*secret*";"*token*";"*API_KEY*";"*api-key*"); :"feed updated"];
  200 sublist line
  };
.ktb.pidalive:{
  lines:@[read0; hsym `$.ktb.feedpid; {()}];
  if[0=count lines; :0b];
  not ()~key hsym `$"/proc/",first lines
  };
.ktb.stopfeed:{
  lines:("#!/bin/sh";
    "here=",.ktb.here;
    "for f in /tmp/kt-feed.pid $here/run/feed.pid; do";
    "pid=$(cat $f 2>/dev/null || true)";
    "case $pid in '' ) ;; *) kill -- -$pid 2>/dev/null || true; pkill -P $pid 2>/dev/null || true; kill $pid 2>/dev/null || true ;; esac";
    "done";
    "pgrep -af '[k]rakentool.*--q ",.ktb.addr,"' | while read pid cmd; do case \" $cmd \" in *\" krakentool history \"*) ;; *) kill $pid 2>/dev/null || true ;; esac; done";
    "exit 0");
  (hsym `$"/tmp/kt-feed-stop.sh") 0: lines;
  system "sh /tmp/kt-feed-stop.sh";
  };
.ktb.runsh:{[cmd]
  f:hsym `$"/tmp/kt-feed-start.sh";
  f 0: ("#!/bin/sh"; cmd);
  system "sh /tmp/kt-feed-start.sh"
  };
.ktb.subscribe:{[spec]
  if[not .ktb.local[]; '"subscribe is only accepted from this network"];
  if[not .ktb.live; '"this browser is not following a tickerplant"];
  if[not 99h=type spec; '"expected a channel, symbols, and depths"];
  if[not .ktb.addrok .ktb.addr; '"tickerplant address is not usable"];
  chs:.ktb.channames $[`channels in key spec; spec`channels; ()];
  if[0=count chs; '"pick ticker, trade, book, ohlc, or level3"];
  rawsym:$[`symbols in key spec; spec`symbols; ()];
  syms:$[0h=type rawsym; rawsym; 10h=type rawsym; enlist rawsym; ()];
  syms:syms where .ktb.symok each syms;
  if[8<count syms; '"at most 8 symbols"];
  if[0=count syms; syms:("BTC/USD";"EUR/USD")];
  if[10h=type syms; syms:enlist syms];
  book:.ktb.asint $[`bookDepth in key spec; spec`bookDepth; 10];
  ohlc:.ktb.asint $[`ohlcInterval in key spec; spec`ohlcInterval; 1];
  l3:.ktb.asint $[`l3Depth in key spec; spec`l3Depth; 10];
  if[not book in .ktb.bookok; '"book depth must be 10, 25, 100, 500, or 1000"];
  if[not ohlc in .ktb.ohlcok; '"ohlc interval is not one of the Kraken sizes"];
  if[not l3 in .ktb.l3ok; '"level3 depth must be 10, 100, or 1000"];
  .ktb.stopfeed[];
  cmd:"cd '",.ktb.here,"' && uv=${KRAKENTOOL_UV:-$HOME/.local/bin/uv}; nohup \"$uv\" run krakentool ",(" " sv syms)," --channels ",("," sv string chs)," --book-depth ",string[book]," --ohlc-interval ",string[ohlc]," --l3-depth ",string[l3]," --q ",.ktb.addr," --q-only >>",.ktb.feedlog," 2>&1 & echo $! > ",.ktb.feedpid,"; echo $! > '",.ktb.here,"/run/feed.pid'";
  .ktb.runsh cmd;
  system "sleep 0.8";
  alive:.ktb.pidalive[];
  note:.ktb.note @[system; "tail -n 30 ",.ktb.feedlog; {()}];
  if[not alive;
    if[`level3 in chs;
      rest:(),chs except `level3;
      if[0<count rest;
        .ktb.stopfeed[];
        cmd2:"cd '",.ktb.here,"' && uv=${KRAKENTOOL_UV:-$HOME/.local/bin/uv}; nohup \"$uv\" run krakentool ",(" " sv syms)," --channels ",("," sv string rest)," --book-depth ",string[book]," --ohlc-interval ",string[ohlc]," --l3-depth ",string[l3]," --q ",.ktb.addr," --q-only >>",.ktb.feedlog," 2>&1 & echo $! > ",.ktb.feedpid,"; echo $! > '",.ktb.here,"/run/feed.pid'";
        .ktb.runsh cmd2;
        system "sleep 0.8";
        if[.ktb.pidalive[];
          .ktb.channels:rest;
          kept:"level3 did not stay up. The feed stayed on ",", " sv string rest;
          :`channels`note!(string rest; kept)
         ]
       ]
     ];
    '"feed exited before the subscription was up"
   ];
  .ktb.channels:chs;
  `channels`note!(string chs; "Subscribed ",", " sv string chs)
  };
.ktb.s:{[x]
  $[-11h=type x; string x; 10h=type x; x; -10h=type x; enlist x; (abs type x) in 5 6 7 8 9h; string x; ""]
  };
.ktb.bool:{[x] $[1h=abs type x; x; 0b]};
.ktb.orderrun:{[payload]
  if[not .ktb.local[]; '"orders are only accepted from this network"];
  stamp:string[.z.w],"-",string["j"$.z.p];
  path:"/tmp/kt-order-",stamp,".json";
  out:path,".out";
  script:path,".sh";
  (hsym `$path) 0: enlist .j.j payload;
  (hsym `$script) 0: ("#!/bin/sh";
    "cd '",.ktb.here,"'";
    "uv=${KRAKENTOOL_UV:-$HOME/.local/bin/uv}";
    "\"$uv\" run python -m krakentool.orders ",path," >",out," 2>/tmp/kt-order.err";
    "exit 0");
  system "sh ",script;
  lines:@[read0; hsym `$out; {()}];
  @[system; "rm -f ",path," ",out," ",script; {}];
  if[0=count lines; '"the order command returned nothing"];
  parsed:@[.j.k; "\n" sv lines; {`}];
  if[not 99h=type parsed; '"the order command returned an unreadable result"];
  if[`ok in key parsed;
    if[not .ktb.bool parsed`ok;
      err:.ktb.errtext $[`error in key parsed; parsed`error; "order failed"];
      'err
     ]
   ];
  if[`result in key parsed; :parsed`result];
  parsed
  };
.ktb.quote:{[spec]
  if[not .ktb.local[]; '"orders are only accepted from this network"];
  if[not 99h=type spec; '"expected a pair"];
  if[not `pair in key spec; '"expected a pair"];
  .ktb.orderrun `action`pair!("quote"; .ktb.s spec`pair)
  };
.ktb.keepbars:{[res]
  if[not `candles in key res; :res];
  system "l ",.ktb.here,"/kdb/save.q";
  .kts.bars res`candles;
  system "l ",.ktb.here,"/hdb";
  `candles _ res
  };
.ktb.hdbRange:{[pair]
  if[not .ktb.history; :()];
  if[not `ohlcv1d in tables[]; :()];
  s:.ktb.asSym pair;
  dates:@[{[x] select date from ohlcv1d where sym=x}; s; {()}];
  if[0=count dates; :()];
  lastDate:max dates`date;
  if[null lastDate; :()];
  if[lastDate<.z.d-1; :()];
  start:lastDate-364;
  t:select low, high from ohlcv1d where date>=start, date<=lastDate, sym=s;
  if[300>count t; :()];
  `pair`low`high`days!(pair; min t`low; max t`high; count t)
  };
.ktb.pullRange:{[pair]
  .ktb.keepbars .ktb.orderrun `action`pair!("range"; pair)
  };
.ktb.range:{[spec]
  if[not .ktb.local[]; '"orders are only accepted from this network"];
  if[not 99h=type spec; '"expected a pair"];
  if[not `pair in key spec; '"expected a pair"];
  pair:.ktb.s spec`pair;
  cached:.ktb.hdbRange pair;
  if[count cached; :cached];
  .ktb.pullRange pair
  };
.ktb.savedaily:{[]
  syms:();
  if[`ohlc in tables[]; syms:syms,exec distinct sym from ohlc];
  if[`trade in tables[]; syms:syms,exec distinct sym from trade];
  syms:distinct syms,`$"DOGE/USD";
  {.ktb.pullRange string x} each syms;
  syms
  };
.ktb.ordercheck:{[spec]
  if[not .ktb.local[]; '"orders are only accepted from this network"];
  if[not 99h=type spec; '"expected an order"];
  if[not all `pair`side`volume in key spec; '"expected a pair, side, and volume"];
  .ktb.orderrun `action`pair`side`ordertype`volume`price`price2`displayvol`trigger!("check"; .ktb.s spec`pair; .ktb.s spec`side; .ktb.s $[`ordertype in key spec; spec`ordertype; "limit"]; .ktb.s spec`volume; .ktb.s $[`price in key spec; spec`price; ""]; .ktb.s $[`price2 in key spec; spec`price2; ""]; .ktb.s $[`displayvol in key spec; spec`displayvol; ""]; .ktb.s $[`trigger in key spec; spec`trigger; ""])
  };
.ktb.orderplace:{[spec]
  if[not .ktb.local[]; '"orders are only accepted from this network"];
  if[not 99h=type spec; '"expected an order"];
  if[not 1b~.ktb.bool $[`confirm in key spec; spec`confirm; 0b]; '"confirm the order before it is sent"];
  if[not all `pair`side`volume in key spec; '"expected a pair, side, and volume"];
  .ktb.orderrun `action`pair`side`ordertype`volume`price`price2`displayvol`trigger`confirm!("place"; .ktb.s spec`pair; .ktb.s spec`side; .ktb.s $[`ordertype in key spec; spec`ordertype; "limit"]; .ktb.s spec`volume; .ktb.s $[`price in key spec; spec`price; ""]; .ktb.s $[`price2 in key spec; spec`price2; ""]; .ktb.s $[`displayvol in key spec; spec`displayvol; ""]; .ktb.s $[`trigger in key spec; spec`trigger; ""]; 1b)
  };
.ktb.openorders:{[ignored]
  if[not .ktb.local[]; '"orders are only accepted from this network"];
  .ktb.orderrun enlist[`action]!enlist "open"
  };
.ktb.ordercancel:{[spec]
  if[not .ktb.local[]; '"orders are only accepted from this network"];
  if[not 99h=type spec; '"expected an order id"];
  if[not 1b~.ktb.bool $[`confirm in key spec; spec`confirm; 0b]; '"confirm the cancel before it is sent"];
  if[not `txid in key spec; '"expected an order id"];
  .ktb.orderrun `action`txid`confirm!("cancel"; .ktb.s spec`txid; 1b)
  };
.ktb.calls:`mode`catalog`columns`rows`dates`subscribe`quote`range`ordercheck`orderplace`openorders`ordercancel!(.ktb.mode;.ktb.catalog;.ktb.columns;.ktb.rows;.ktb.dates;.ktb.subscribe;.ktb.quote;.ktb.range;.ktb.ordercheck;.ktb.orderplace;.ktb.openorders;.ktb.ordercancel);
.ktb.push:{[name;row]
  if[0=count .ktb.clients; :()];
  rec:first .ktb.plain enlist row;
  msg:.j.j `push`table`row!(1b; string name; rec);
  {[h;m] @[neg[h]; m; {}]}[;msg] each .ktb.clients;
  };
.ktb.onfeed:{[name;row]
  .[insert; (name; row); {`}];
  .ktb.push[name; row];
  };
.ktb.attach:{[addr]
  .ktb.source:addr;
  system "l ",.ktb.kdb,"schema.q";
  .kt.init[];
  .kt.on:.ktb.onfeed;
  .ktb.link:@[{hopen hsym `$x}; addr; {0Ni}];
  if[null .ktb.link; -1 "tickerplant ",addr," is not open"; :()];
  .ktb.link(`.kt.sub; `ticker`trade`book`level3`ohlc`ownTrade`ownOrder);
  .ktb.live:1b;
  -1 "following ",addr;
  };
if[.ktb.wantlive; .ktb.attach .ktb.addr];
.z.wo:{.ktb.clients,:.z.w};
.z.wc:{.ktb.clients:.ktb.clients except x};
.ktb.errtext:{[body]
  $[10h=type body; body; -11h=type body; string body; raze string body]
  };
.ktb.send:{[id;ok;body]
  msg:$[ok; `id`ok`result!(id;1b;body); `id`ok`error!(id;0b;.ktb.errtext body)];
  neg[.z.w] .j.j msg
  };
.ktb.onmsg:{[raw]
  if[4h=abs type raw; raw:"c"$raw];
  parsed:@[.j.k; raw; {x}];
  if[not 99h=type parsed; :.ktb.send[0;0b;"expected a json object"]];
  id:0;
  if[`id in key parsed; id:"j"$parsed`id];
  fn:`;
  if[`func in key parsed; fn:`$parsed`func];
  if[not fn in key .ktb.calls; :.ktb.send[id;0b;"unknown call"]];
  arg:();
  if[`obj in key parsed; arg:parsed`obj];
  res:@[(.ktb.calls fn); arg; {x}];
  if[10h=type res; :.ktb.send[id;0b;res]];
  .ktb.send[id;1b;res]
  };
.z.ws:{[raw] .[.ktb.onmsg; enlist raw; {[e] .ktb.send[0;0b;e]}] };

.ktb.mime:("html";"css";"js";"txt")!("text/html; charset=utf-8";"text/css; charset=utf-8";"text/javascript; charset=utf-8";"text/plain; charset=utf-8");
.ktb.reply:{[status;mime;body]
  "HTTP/1.1 ",status,"\r\nContent-Type: ",mime,"\r\nCache-Control: no-store\r\nContent-Length: ",(string count body),"\r\nConnection: close\r\n\r\n",body
  };
.ktb.missing:{.ktb.reply["404 Not Found";"text/plain"; "not found"]};
.z.ph:{[x]
  raw:x 0;
  path:$[raw like "GET *"; (" " vs raw) 1; raw];
  path:first "?" vs path;
  if[path like "/*"; path:1_path];
  if[path in (""; "/"); path:"index.html"];
  if[0<count ss[path; ".."]; :.ktb.missing[]];
  ext:last "." vs path;
  if[not ext in key .ktb.mime; :.ktb.missing[]];
  file:hsym `$ .ktb.web,"/",path;
  if[()~key file; :.ktb.missing[]];
  lines:read0 file;
  body:$[0=count lines; ""; ("\n" sv lines),"\n"];
  .ktb.reply["200 OK"; .ktb.mime ext; body]
  };
-1 "krakentool browser http://localhost:",string[system "p"],"/";
