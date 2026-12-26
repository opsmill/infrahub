export interface AcceptedBranchDeletion {
  name: string;
  taskId: string | null;
}

export interface FailedBranchDeletion {
  name: string;
  reason: string | null;
}

/** The server checks a deletion before it answers, then deletes the branch in a task. */
export interface BranchDeletionAnswers {
  accepted: AcceptedBranchDeletion[];
  refused: FailedBranchDeletion[];
}
