// PB-449 (parity E9): Calls in the side menu, the Mac's Daybook Calls screen (DayCalls.swift) in its first form: the
// search of the calls and the PM's own past calls in the main column, the week and Insights beside them. The Calls
// card fills it after this one (the list by day, project colours, the organization filter).
import { useEffect, useRef } from "react";
import type { Ctx } from "./ctx";
import { Columns } from "./daybook";
import { CallList, Title } from "./screens";
import { CallSearch, WeekStats } from "./search";

export function CallsScreen({ c, open, goStats, focusSearch }: { c: Ctx; open: (id: string) => void; goStats: () => void; focusSearch?: number }) {
  const { t } = c;
  const searchBox = useRef<HTMLDivElement>(null);
  // Search in the side menu or the header: the keys go to the search field
  useEffect(() => {
    if (focusSearch) searchBox.current?.querySelector<HTMLInputElement>('input[type="search"]')?.focus();
  }, [focusSearch]);
  return (
    <main className="screen wide" aria-labelledby="h">
      <Title id="h">{t("day.nav.calls")}</Title>
      <Columns
        main={<>
          <div ref={searchBox}><CallSearch c={c} open={open} /></div>
          <h2>{t("home.recentCalls")}</h2>
          <CallList c={c} openNotes={open} />
        </>}
        side={<WeekStats c={c} openStats={goStats} />}
      />
    </main>
  );
}
