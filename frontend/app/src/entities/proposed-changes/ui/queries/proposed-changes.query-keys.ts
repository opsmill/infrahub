import type { Filter } from "@/entities/nodes/filters/domain/model/filter";
import {
  type ObjectListRequest,
  objectQueryKeys,
} from "@/entities/nodes/object/ui/queries/object.query-keys";
import type { Sort } from "@/entities/nodes/sort/domain/model/sort";
import { PROPOSED_CHANGE_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change";
import { PROPOSED_CHANGES_THREAD_OBJECT } from "@/entities/proposed-changes/domain/model/proposed-change-thread";

export interface ProposedChangesCountKeysParams {
  filters?: Filter[];
}

export interface ProposedChangesListKeysParams extends ProposedChangesCountKeysParams {
  sort?: Sort[];
  request: ObjectListRequest;
}

export const proposedChangesQueryKeys = {
  all: [...objectQueryKeys.all, PROPOSED_CHANGE_OBJECT] as const,
  list: ({ filters, sort, request }: ProposedChangesListKeysParams) =>
    [...proposedChangesQueryKeys.all, "list", { filters, sort, request }] as const,
  count: ({ filters }: ProposedChangesCountKeysParams) =>
    [...proposedChangesQueryKeys.all, "count", filters] as const,
  detail: (proposedChangeId: string) =>
    [...proposedChangesQueryKeys.all, proposedChangeId] as const,
  actions: (proposedChangeId: string) =>
    [...proposedChangesQueryKeys.detail(proposedChangeId), "actions"] as const,
  thread: (threadId: string) =>
    [...objectQueryKeys.all, PROPOSED_CHANGES_THREAD_OBJECT, threadId] as const,
} as const;
