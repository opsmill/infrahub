import React from "react";

export function useScrollIntoViewWhenOpen(isOpen: boolean) {
  const ref = React.useRef<HTMLDivElement>(null);

  React.useEffect(() => {
    if (isOpen && ref.current) {
      ref.current.scrollIntoView({ behavior: "instant", block: "start" });
    }
  }, [isOpen]);

  return ref;
}
