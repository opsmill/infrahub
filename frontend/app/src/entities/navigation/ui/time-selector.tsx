import { Transition } from "@headlessui/react";
import { Button } from "@infrahub/ui";
import { isPast } from "date-fns";
import { useAtom } from "jotai";
import { parseAsIsoDateTime, useQueryState } from "nuqs";
import React from "react";
import DateTimePicker from "react-datepicker";

import { Icon } from "@/shared/components/display/icon";
import { QSP } from "@/shared/config/qsp";
import { useFormatDate } from "@/shared/context/date-preferences-context";
import { datetimeAtom } from "@/shared/stores/time.atom";
import { classNames } from "@/shared/utils/common";

import "react-datepicker/dist/react-datepicker.css";
import "@/shared/components/inputs/datepicker-overrides.css";

export const TimeFrameSelector = () => {
  const [qspDate, setQspDate] = useQueryState(QSP.DATETIME, parseAsIsoDateTime);
  const [date, setDate] = useAtom(datetimeAtom);
  const { formatDate } = useFormatDate();

  React.useEffect(() => {
    if (date === qspDate) return;
    setDate(qspDate ?? null);
  }, []);

  const onChange = (newDate: Date | null) => {
    setDate(newDate);
    setQspDate(newDate);
  };

  const reset = () => {
    setDate(null);
    setQspDate(null);
  };

  return (
    <div
      className={classNames(
        "inline-flex h-8 shrink-0 items-center overflow-hidden rounded-lg border",
        date && "bg-neutral-800"
      )}
    >
      <DateTimePicker
        customInput={
          <Button
            size="sm"
            shape="square"
            variant="ghost"
            aria-label="Select historical time"
            data-testid="timeframe-selector"
          >
            <Icon icon="mdi:calendar-clock" className="text-xl" />
          </Button>
        }
        className="h-8 w-8"
        selected={date}
        onChange={onChange}
        showTimeSelect
        timeIntervals={1}
        calendarStartDay={1}
        maxDate={new Date()}
        filterTime={(date) => isPast(date)}
        popperPlacement="bottom-start"
        popperClassName="z-50!"
      />

      <Transition
        as="div"
        show={!!date}
        enter="linear duration-300"
        enterFrom="w-0 opacity-0"
        enterTo="w-39.5 opacity-100"
        leave="linear duration-300"
        leaveFrom="w-39.5 h-full w-full opacity-100"
        leaveTo="w-0 opacity-0"
        className="inline-flex items-center text-white text-xxs"
      >
        <Icon icon="mdi:history" className="m-1.5 text-xl" />

        <div className="flex flex-col items-center truncate">
          <span className="font-medium">Current view time</span>
          {date && <span>{formatDate(date, "datetime")}</span>}
        </div>

        <Button
          shape="square"
          variant="ghost"
          onPress={reset}
          className="h-8 w-8 data-hovered:bg-neutral-700"
          data-testid="reset-timeframe-selector"
          aria-label="Return to current time"
        >
          <Icon icon="mdi:close" />
        </Button>
      </Transition>
    </div>
  );
};
