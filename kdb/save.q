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
  `trades`ohlcv1m`ohlcv1d!(.kts.put[`trades;t;day]; .kts.put[`ohlcv1m;m;day]; .kts.put[`ohlcv1d;y;day])
  }
.kts.save:{[]
  times:();
  if[`trade in tables[]; times:times,trade`time];
  if[`ohlc in tables[]; times:times,ohlc`time];
  days:asc distinct `date$times;
  days:days where not null days;
  if[0=count days; :()];
  out:{.kts.part x} each days;
  .Q.chk .kts.root[];
  days!out
  }
