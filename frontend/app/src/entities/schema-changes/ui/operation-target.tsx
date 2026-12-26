import React from "react";

/** An operation of a schema change that the view scrolls to once that schema change shows. */
export interface OperationTarget {
  schemaChangeId: string;
  position: number;
}

interface OperationTargetState {
  target: OperationTarget | null;
  setTarget: (target: OperationTarget | null) => void;
}

const OperationTargetContext = React.createContext<OperationTargetState>({
  target: null,
  setTarget: () => {},
});

/** Holds the operation to scroll to between the overview that selects it and the list that shows it. */
export function OperationTargetProvider({ children }: { children: React.ReactNode }) {
  const [target, setTarget] = React.useState<OperationTarget | null>(null);
  return <OperationTargetContext value={{ target, setTarget }}>{children}</OperationTargetContext>;
}

export function useOperationTarget(): OperationTargetState {
  return React.use(OperationTargetContext);
}
