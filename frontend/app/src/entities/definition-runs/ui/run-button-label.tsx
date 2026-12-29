import { PlayIcon } from "lucide-react";
import type React from "react";

export interface RunButtonLabelProps {
  isPending?: boolean;
  children?: React.ReactNode;
}

export function RunButtonLabel({ isPending = false, children = "Run" }: RunButtonLabelProps) {
  return (
    <>
      {!isPending && <PlayIcon className="size-4" />}
      {children}
    </>
  );
}
