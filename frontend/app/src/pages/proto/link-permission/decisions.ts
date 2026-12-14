/**
 * Mocked answers of a link check that the backend does not offer yet. The draft change check
 * (#11922) refuses a link only at Save, with `side` naming the refused end; these scenarios stand
 * for what the backend would answer for each link change before Save.
 */
export type LinkCheck =
  | { decision: "ALLOW" }
  | { decision: "ALLOW_OTHER" | "DENY"; message: string };

export type Peer = {
  id: string;
  display_label?: string | null;
  __typename: string;
  hfid?: string[] | null;
};

export type Scenario = {
  name: string;
  /** Adding a link from the edited interface to this peer. */
  link: (peer: Peer) => LinkCheck;
  /** Removing the link that is stored today. */
  unlink: (peer: Peer) => LinkCheck;
};

const ALLOW: LinkCheck = { decision: "ALLOW" };
const BRANCH_ONLY: LinkCheck = {
  decision: "ALLOW_OTHER",
  message: "You can change the links of interfaces only in a branch.",
};

/** Devices of the sites whose interfaces the engineer cannot edit. */
const OTHER_TEAM_SITES = ["ord1", "jfk1"];

function deviceOf(peer: Peer) {
  return peer.hfid && peer.hfid.length > 1 ? peer.hfid[0] : null;
}

function describePeer(peer: Peer) {
  const device = deviceOf(peer);
  return device ? `${peer.display_label} on ${device}` : (peer.display_label ?? peer.id);
}

const denied = (peer: Peer): LinkCheck => ({
  decision: "DENY",
  message: `You can't edit the connected endpoint of ${describePeer(peer)}.`,
});

export const SCENARIOS: Scenario[] = [
  {
    name: "Some peers refused",
    link: (peer) =>
      OTHER_TEAM_SITES.some((site) => deviceOf(peer)?.startsWith(site)) ? denied(peer) : ALLOW,
    unlink: () => ALLOW,
  },
  { name: "Only this side checked", link: () => ALLOW, unlink: () => ALLOW },
  { name: "Current link locked", link: () => ALLOW, unlink: denied },
  { name: "Only in a branch", link: () => BRANCH_ONLY, unlink: () => BRANCH_ONLY },
];

/**
 * The backend's message refusing to replace the stored link with `next`, or to clear it when `next`
 * is null; null when the change is allowed.
 */
export function pickRefusal({
  scenario,
  stored,
  next,
  isDefaultBranch,
}: {
  scenario: Scenario;
  stored: Peer | null;
  next: Peer | null;
  isDefaultBranch: boolean;
}): string | null {
  if (stored?.id === next?.id) return null;

  const refusal = (check: LinkCheck) =>
    check.decision === "ALLOW" || (check.decision === "ALLOW_OTHER" && !isDefaultBranch)
      ? null
      : check.message;

  const unlinkRefusal = stored && refusal(scenario.unlink(stored));
  if (unlinkRefusal) return `You can't remove the current link. ${unlinkRefusal}`;

  return (next && refusal(scenario.link(next))) ?? null;
}
