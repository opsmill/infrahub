/** A page was read from a newer check of the merge than the result that the page belongs to. */
export class BeforeMergeResultReplacedError extends Error {
  constructor() {
    super("A newer check of the merge replaced this result while it was read. Check again.");
    this.name = "BeforeMergeResultReplacedError";
  }
}
