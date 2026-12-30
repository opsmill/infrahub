/** A page was read from a newer check of the merge than the result that the page belongs to. */
export class BeforeMergeResultReplacedError extends Error {
  constructor() {
    super(
      "The pre-merge schema checks returned a new result while this one was loading. Check again."
    );
    this.name = "BeforeMergeResultReplacedError";
  }
}
