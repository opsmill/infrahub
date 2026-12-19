// A node mutation takes each relationship as an object that holds its peers, and can hold its owners and sources.

export function relationshipOneInput<Peer>(peer: Peer | null) {
  return { peer };
}

export function relationshipManyInput<Peer>(peers: Array<Peer>) {
  return { peers };
}
