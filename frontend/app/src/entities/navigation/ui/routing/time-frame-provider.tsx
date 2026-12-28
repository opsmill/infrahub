import { useSetAtom } from "jotai";
import { parseAsIsoDateTime, useQueryState } from "nuqs";
import React from "react";

import { QSP } from "@/shared/config/qsp";
import { datetimeAtom } from "@/shared/stores/time.atom";

export const TimeFrameContext = React.createContext<Date | null>(null);

export function TimeFrameProvider({ children }: { children: React.ReactNode }) {
  const [date] = useQueryState(QSP.DATETIME, parseAsIsoDateTime);
  const setTimeMachineDate = useSetAtom(datetimeAtom);

  // Queries still read the atom. Redirects need the URL date on the first render.
  React.useLayoutEffect(() => {
    setTimeMachineDate(date);
  }, [date, setTimeMachineDate]);

  return <TimeFrameContext value={date}>{children}</TimeFrameContext>;
}
