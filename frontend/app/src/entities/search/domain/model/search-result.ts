export type ObjectResult = { id: string; kind: string };

export type SearchResultBatch = {
  matchingObjects: Array<ObjectResult>;
  hasMore: boolean;
  parentPrefixes: Array<ObjectResult> | null;
};
