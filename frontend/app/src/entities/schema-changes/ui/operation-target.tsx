import { createContext, type ReactNode, use, useState } from "react";

/** An operation of a schema change that the view scrolls to once that schema change shows. */
export interface OperationTarget {
  schemaChangeId: string;
  position: number;
}

interface OperationTargetState {
  target: OperationTarget | null;
  setTarget: (target: OperationTarget | null) => void;
}

const OperationTargetContext = createContext<OperationTargetState>({
  target: null,
  setTarget: () => {},
});

/** Holds the operation to scroll to between the overview that selects it and the list that shows it. */
export function OperationTargetProvider({ children }: { children: ReactNode }) {
  const [target, setTarget] = useState<OperationTarget | null>(null);
  return <OperationTargetContext value={{ target, setTarget }}>{children}</OperationTargetContext>;
}

export function useOperationTarget(): OperationTargetState {
  return use(OperationTargetContext);
}
