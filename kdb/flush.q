/ Ask the running browser to store its trades and candles, then reload history.
/ Copyright (C) 2026 aifintech-do
/ SPDX-License-Identifier: GPL-3.0-or-later
/ Runs on kdb+, licensed separately by KX Systems, Inc. See NOTICE.
/ q kdb/flush.q

.kflush.at:{[addr]
  h:@[{hopen hsym `$x}; addr; {0Ni}];
  if[null h; :0b];
  ok:@[{
    x "system \"l \",.ktb.here,\"/kdb/save.q\"";
    show x ".kts.save[]";
    show x ".ktb.savedaily[]";
    x "system \"l \",.ktb.here,\"/hdb\"";
    1b
   }; h; { -1 "history save failed: ",x; 0b}];
  hclose h;
  ok
  }
if[not .kflush.at "127.0.0.1:5012"; -1 "history was not saved"];
exit 0
