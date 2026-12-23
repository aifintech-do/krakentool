/ Write the realtime trades and candles into the historical database.
/ Copyright (C) 2026 aifintech-do
/ SPDX-License-Identifier: GPL-3.0-or-later
/ Runs on kdb+, licensed separately by KX Systems, Inc. See NOTICE.
/ The live tables stay in memory. .Q.dpft removes only the copy it writes.

.kts.root:{hsym `$ .ktb.here,"/hdb"}
.kts.put:{[name;data;day]
  if[0=count data; :0];
  data:`sym`time xasc data;
  name set data;
  .Q.dpft[.kts.root[]; day; `sym; name];
  count data
  }
.kts.part:{[day]
  t:$[`trade in tables[]; select time, sym, asset, side, typ:kind, price, qty, tradeId from trade where day=`date$time; ()];
  m:$[`ohlc in tables[]; select time, sym, asset, interval, open, high, low, close, vwap, volume, n, gap:0b from ohlc where (day=`date$time), interval<>1440; ()];
  y:$[`ohlc in tables[]; select time, sym, asset, interval, open, high, low, close, vwap, volume, n, gap:0b from ohlc where (day=`date$time), interval=1440; ()];
  oo:$[`ownOrder in tables[]; select time, sym, asset, kind, status, side, price, limitPrice, qty, filled, fee, orderId from ownOrder where day=`date$time; ()];
  ot:$[`ownTrade in tables[]; select time, sym, asset, kind, side, price, qty, fee, maker, orderId, tradeId from ownTrade where day=`date$time; ()];
  `trades`ohlcv1m`ohlcv1d`ownOrders`ownTrades!(.kts.put[`trades;t;day]; .kts.put[`ohlcv1m;m;day]; .kts.put[`ohlcv1d;y;day]; .kts.put[`ownOrders;oo;day]; .kts.put[`ownTrades;ot;day])
  }
.kts.bars:{[rows]
  if[0=count rows; :0];
  if[98h<>type rows; rows:flip rows];
  t:([] time:.kt.time each rows`time; sym:{`$x} each rows`sym; asset:{`$x} each rows`asset; interval:count[rows]#1440i; open:`float$rows`open; high:`float$rows`high; low:`float$rows`low; close:`float$rows`close; vwap:`float$rows`vwap; volume:`float$rows`volume; n:`long$rows`n; gap:count[rows]#0b);
  days:asc distinct `date$t`time;
  days:days where not null days;
  / Read the mapped table once. A later partition write makes that map stale.
  existing:$[`ohlcv1d in tables[]; 0!select time, sym, asset, interval, open, high, low, close, vwap, volume, n, gap from ohlcv1d; ()];
  lastDay:max days;
  {[tab;held;lastDay;day]
    fresh:select from tab where day=`date$time;
    old:select from held where day=`date$time;
    missing:select from fresh where not sym in exec distinct sym from old;
    / Older days stay put once both symbols are stored. The latest day is rewritten.
    if[(day=lastDay) or count missing;
      if[count old; old:select from old where not sym in exec distinct sym from fresh];
      .kts.put[`ohlcv1d; $[0=count old; fresh; old,fresh]; day]
     ]
    }[t;existing;lastDay] each days;
  .Q.chk .kts.root[];
  count t
  }
.kts.save:{[]
  times:();
  if[`trade in tables[]; times:times,trade`time];
  if[`ohlc in tables[]; times:times,ohlc`time];
  if[`ownOrder in tables[]; times:times,ownOrder`time];
  if[`ownTrade in tables[]; times:times,ownTrade`time];
  days:asc distinct `date$times;
  days:days where not null days;
  if[0=count days; :()];
  out:{.kts.part x} each days;
  .Q.chk .kts.root[];
  days!out
  }
