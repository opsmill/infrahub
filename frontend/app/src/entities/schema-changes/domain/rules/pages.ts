/**
 * The offsets of the pages that hold the items after a first page of `firstLimit` items, when
 * `count` items exist on all pages.
 */
export function getNextPageOffsets(count: number, firstLimit: number, pageSize: number): number[] {
  const offsets: number[] = [];
  for (let offset = firstLimit; offset < count; offset += pageSize) {
    offsets.push(offset);
  }
  return offsets;
}
