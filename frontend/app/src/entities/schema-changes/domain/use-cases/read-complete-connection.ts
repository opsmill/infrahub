interface Connection<T> {
  count: number;
  edges: T[];
}

export async function readCompleteConnection<T>(
  first: Connection<T>,
  readPage: (offset: number) => Promise<Connection<T>>
): Promise<Connection<T>> {
  if (first.edges.length === first.count) return first;

  const edges = [...first.edges];
  while (edges.length < first.count) {
    const page = await readPage(edges.length);
    if (
      page.count !== first.count ||
      !page.edges.length ||
      edges.length + page.edges.length > first.count
    ) {
      throw new Error("The records changed while loading their pages. Please retry.");
    }
    edges.push(...page.edges);
  }
  return { count: first.count, edges };
}
