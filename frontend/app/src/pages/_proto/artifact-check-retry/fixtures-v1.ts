// PROTOTYPE design-jam artifact-check-retry
// Frozen after rev 1 of every direction: copy to fixtures-v2.ts to change the data, so older revisions keep showing what was reviewed.

export type Conclusion = "success" | "failure" | "unknown";
export type ValidatorState = "queued" | "in_progress" | "completed";
export type ValidatorKind =
  | "CoreArtifactValidator"
  | "CoreDataValidator"
  | "CoreSchemaValidator"
  | "CoreGeneratorValidator"
  | "CoreRepositoryValidator"
  | "CoreUserValidator";

export type ProtoCheck = {
  id: string;
  /** `<artifact name>: <target name>`, as the backend names artifact checks. */
  name: string;
  targetName: string;
  /** Null while the artifact is rendering. */
  conclusion: Conclusion | null;
  severity: "success" | "info" | "warning" | "error" | "critical";
  message: string;
  createdAt: string;
  /** Set when a check that had failed was rendered again: what the new render concluded. */
  retryResult?: "passed" | "failed";
};

export type ProtoValidator = {
  id: string;
  kind: ValidatorKind;
  label: string;
  state: ValidatorState;
  conclusion: Conclusion;
  startedAt: string;
  completedAt: string | null;
  definition?: { id: string; name: string };
  checks: ProtoCheck[];
};

export type Dataset = {
  isAuthenticated: boolean;
  validators: ProtoValidator[];
};

export const DATASETS = [
  "Worst case",
  "Nothing failed",
  "One small definition",
  "No checks",
  "Signed out",
] as const;
export type DatasetName = (typeof DATASETS)[number];

export const KIND_LABELS: Record<ValidatorKind, string> = {
  CoreArtifactValidator: "Artifact",
  CoreDataValidator: "Data",
  CoreSchemaValidator: "Schema",
  CoreGeneratorValidator: "Generator",
  CoreRepositoryValidator: "Repository",
  CoreUserValidator: "User",
};

const SITES = ["ams1", "fra3", "lon2", "nyc4", "sjc1", "sin2", "tyo1", "syd1"];
const ROLES = ["leaf", "spine", "border-leaf", "super-spine", "oob-mgmt", "core-router"];

/** Deterministic, so a shared link shows the same rows to every reviewer. */
const pick = <T>(list: readonly T[], n: number): T => list[n % list.length] as T;

const targetNameFor = (index: number): string => {
  if (index === 3) {
    return "fra3-colo-equinix-fr5-cage-221-border-leaf-spine-interconnect-0001.mgmt.network-operator.example.net";
  }
  if (index === 7) return "東京-dc1-ポッド02-leaf-0007";
  // A node with no display label: the check falls back to the node ID.
  if (index === 11) return "18a4c2f0-9b7e-4d1a-bc35-7f2e0c6a91d4";
  if (index === 15) return "x";
  const site = pick(SITES, index);
  const pod = String((index % 12) + 1).padStart(2, "0");
  const rack = String((index % 40) + 1).padStart(2, "0");
  const role = pick(ROLES, Math.floor(index / 3));
  return `${site}-dc2-pod${pod}-rack${rack}-${role}-${String(index).padStart(4, "0")}`;
};

const FAILURE_MESSAGES = [
  [
    "Failed to render artifact: jinja2.exceptions.UndefinedError: 'dict object' has no attribute 'mtu'",
    '  File "templates/junos/interfaces.j2", line 42, in top-level template code',
    "    mtu {{ interface.mtu }};",
  ].join("\n"),
  [
    "Failed to render artifact: GraphQL query 'device_startup_configuration' returned errors:",
    "  Cannot query field 'loopback_ipv6' on type 'DcimDevice'. Did you mean 'loopback_ipv4'?",
  ].join("\n"),
  "Failed to render artifact: transform 'junos_startup_config' raised KeyError: 'bgp_asn' while processing the peer groups of the underlay",
];
const UNKNOWN_MESSAGE =
  "The artifact did not finish rendering: the task worker stopped responding after 600 seconds.";

type DefinitionSpec = {
  id: string;
  name: string;
  targets: number;
  failedAt: number[];
  unknownAt?: number[];
  state?: ValidatorState;
  /** For a validator still running: how many targets have a result so far. */
  finished?: number;
};

const createdAt = "2026-11-27T09:14:00Z";

const artifactValidator = (spec: DefinitionSpec): ProtoValidator => {
  const failed = new Set(spec.failedAt);
  const unknown = new Set(spec.unknownAt ?? []);
  const state = spec.state ?? "completed";
  const finished = spec.finished ?? spec.targets;
  const checks: ProtoCheck[] = Array.from({ length: Math.min(finished, spec.targets) }, (_, i) => {
    const targetName = targetNameFor(i);
    const isFailed = failed.has(i);
    const isUnknown = unknown.has(i);
    return {
      id: `${spec.id}-check-${i}`,
      name: `${spec.name}: ${targetName}`,
      targetName,
      conclusion: isUnknown ? "unknown" : isFailed ? "failure" : "success",
      severity: isFailed ? "error" : isUnknown ? "warning" : "success",
      message: isUnknown
        ? UNKNOWN_MESSAGE
        : isFailed
          ? pick(FAILURE_MESSAGES, i)
          : "Artifact rendered successfully",
      createdAt,
    };
  });
  const hasFailure = checks.some((c) => c.conclusion !== "success");
  return {
    id: `validator-${spec.id}`,
    kind: "CoreArtifactValidator",
    label: `Artifact Validator: ${spec.name}`,
    state,
    conclusion: state === "completed" ? (hasFailure ? "failure" : "success") : "unknown",
    startedAt: "2026-11-27T09:12:31Z",
    completedAt: state === "completed" ? "2026-11-27T09:31:07Z" : null,
    definition: { id: `definition-${spec.id}`, name: spec.name },
    checks,
  };
};

const otherValidator = (
  id: string,
  kind: ValidatorKind,
  label: string,
  conclusion: Conclusion,
  failedMessages: string[] = []
): ProtoValidator => ({
  id: `validator-${id}`,
  kind,
  label,
  state: "completed",
  conclusion,
  startedAt: "2026-11-27T09:12:31Z",
  completedAt: "2026-11-27T09:13:02Z",
  checks:
    failedMessages.length > 0
      ? failedMessages.map((message, i) => ({
          id: `${id}-check-${i}`,
          name: label,
          targetName: label,
          conclusion: "failure" as const,
          severity: "error" as const,
          message,
          createdAt,
        }))
      : [
          {
            id: `${id}-check-0`,
            name: label,
            targetName: label,
            conclusion: "success" as const,
            severity: "success" as const,
            message: "",
            createdAt,
          },
        ],
});

const spread = (count: number, total: number, offset: number) =>
  Array.from({ length: count }, (_, i) => Math.floor(((i + 1) * total) / (count + 1)) + offset);

const worstCase = (): ProtoValidator[] => [
  artifactValidator({
    id: "startup",
    name: "device_startup_configuration_for_juniper_junos_and_arista_eos_spine_leaf_fabric",
    targets: 1000,
    failedAt: [3, 7, 11, 15, ...spread(5, 1000, 0)],
    unknownAt: [911],
  }),
  artifactValidator({
    id: "descriptions",
    name: "interface-descriptions",
    targets: 250,
    failedAt: spread(46, 250, 1),
    unknownAt: [248],
  }),
  artifactValidator({
    id: "bgp",
    name: "bgp_peering_summary",
    targets: 120,
    failedAt: [],
  }),
  artifactValidator({
    id: "firewall",
    name: "firewall_policy_export_for_palo_alto_panorama_device_groups",
    targets: 600,
    failedAt: [41, 212],
    state: "in_progress",
    finished: 340,
  }),
  otherValidator("data", "CoreDataValidator", "Data Conflict", "failure", [
    "Conflict on DcimInterface 'ams1-dc2-pod01-rack01-leaf-0001 / et-0/0/48' attribute 'description': changed in both branches",
    "Conflict on IpamIPAddress '10.200.14.7/31' relationship 'interface': changed in both branches",
  ]),
  otherValidator("schema", "CoreSchemaValidator", "Schema Integrity", "success"),
  otherValidator("generator", "CoreGeneratorValidator", "Generator: dc_fabric_topology", "success"),
  otherValidator(
    "repository",
    "CoreRepositoryValidator",
    "Repository: network-automation-templates-and-transforms-monorepo",
    "failure",
    ["check_hostnames_follow_naming_standard: 3 devices do not match ^[a-z]{3}[0-9]-dc[0-9]-"]
  ),
  otherValidator(
    "user",
    "CoreUserValidator",
    "check_vlan_ranges_are_contiguous_across_sites",
    "success"
  ),
];

const nothingFailed = (): ProtoValidator[] => [
  artifactValidator({
    id: "startup",
    name: "device_startup_configuration_for_juniper_junos_and_arista_eos_spine_leaf_fabric",
    targets: 1000,
    failedAt: [],
  }),
  artifactValidator({ id: "bgp", name: "bgp_peering_summary", targets: 120, failedAt: [] }),
  otherValidator("schema", "CoreSchemaValidator", "Schema Integrity", "success"),
];

const oneSmallDefinition = (): ProtoValidator[] => [
  artifactValidator({ id: "ntp", name: "ntp", targets: 3, failedAt: [1] }),
];

export const loadDataset = (name: DatasetName): Dataset => {
  switch (name) {
    case "Nothing failed":
      return { isAuthenticated: true, validators: nothingFailed() };
    case "One small definition":
      return { isAuthenticated: true, validators: oneSmallDefinition() };
    case "No checks":
      return { isAuthenticated: true, validators: [] };
    case "Signed out":
      return { isAuthenticated: false, validators: worstCase() };
    default:
      return { isAuthenticated: true, validators: worstCase() };
  }
};

export const PROPOSED_CHANGE = {
  name: "Upgrade the spine-leaf fabric templates to Junos 23.4 and move interface descriptions to the 2027 naming standard",
  author: "Marie-Claire Vandenberghe-Okonkwo",
  sourceBranch: "fabric-templates-junos-23-4-and-interface-naming-2027",
  destinationBranch: "main",
};

export const isUnresolved = (check: ProtoCheck) =>
  check.conclusion === "failure" || check.conclusion === "unknown";

export const formatCount = (n: number) => new Intl.NumberFormat("en-US").format(n);
