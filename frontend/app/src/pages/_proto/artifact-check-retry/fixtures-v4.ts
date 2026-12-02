// PROTOTYPE design-jam artifact-check-retry
// fixtures-v3 plus "Many definitions": 24 artifact definitions and 9 user-defined checks, so a category of the list
// holds more rows than it shows before "Show all".

import {
  DATASETS as DATASETS_V3,
  type Dataset,
  loadDataset as loadDatasetV3,
  type ProtoValidator,
} from "./fixtures-v3";

export const DATASETS = [...DATASETS_V3, "Many definitions"] as const;
export type DatasetName = (typeof DATASETS)[number];

const ARTIFACT_NAMES = [
  "ntp_configuration",
  "snmp_v3_users_and_views",
  "syslog_forwarding_to_regional_collectors",
  "acl_edge_ingress_filtering",
  "bgp_route_maps_for_transit_providers",
  "qos_policies_for_voice_and_video",
  "lldp_and_cdp_settings",
  "aaa_tacacs_servers",
  "evpn_vxlan_overlay_vrfs",
  "mlag_peer_links",
  "port_channel_members_for_server_racks",
  "dhcp_relay_helpers",
  "netflow_exporters",
  "banner_motd_legal_notice",
  "loopback_and_router_id_assignments",
  "static_routes_for_out_of_band_management",
  "stp_root_bridge_priorities",
  "interface_descriptions_from_cabling_plan",
  "ospf_area_assignments",
  "firewall_address_groups",
];

const USER_CHECK_NAMES = [
  "check_device_names_follow_the_site_convention",
  "check_every_leaf_has_two_uplinks",
  "check_ip_prefixes_do_not_overlap",
  "check_vlan_ids_are_reserved_per_tenant",
  "check_asn_assignments_are_unique",
  "check_management_ips_are_in_the_oob_pool",
  "check_spines_have_matching_platforms",
];

/** Copies a validator under a new name, so the copies keep the failures and messages of the original. */
const copyOf = (v: ProtoValidator, index: number, name: string): ProtoValidator => {
  const oldName = v.definition?.name ?? v.label.replace(/^[^:]+: /, "");
  const id = `${v.id}-copy-${index}`;
  return {
    ...v,
    id,
    label: v.label.replace(oldName, name),
    definition: v.definition ? { id: `${id}-definition`, name } : undefined,
    checks: v.checks.map((c) => ({
      ...c,
      id: `${c.id}-copy-${index}`,
      name: c.name.replace(oldName, name),
    })),
  };
};

const manyDefinitions = (): ProtoValidator[] => {
  const base = loadDatasetV3("Worst case").validators;
  const artifacts = base.filter(
    (v) => v.kind === "CoreArtifactValidator" && v.state === "completed"
  );
  const users = base.filter((v) => v.kind === "CoreUserValidator");
  // One copy in six fails, so most added rows pass and the failed rows are spread across the list.
  const passed = artifacts.find((v) => v.conclusion === "success") ?? artifacts[0];
  const failed = artifacts.find((v) => v.conclusion === "failure") ?? artifacts[0];
  const passedUser = users.find((v) => v.conclusion === "success") ?? users[0];
  const failedUser = users.find((v) => v.conclusion === "failure") ?? users[0];
  const extraArtifacts = ARTIFACT_NAMES.map((name, i) =>
    copyOf(i % 6 === 4 && failed ? failed : (passed as ProtoValidator), i, name)
  );
  const extraUsers = USER_CHECK_NAMES.map((name, i) =>
    copyOf(i === 3 && failedUser ? failedUser : (passedUser as ProtoValidator), i, name)
  );
  const firstUser = base.findIndex((v) => v.kind === "CoreUserValidator");
  return [...base.slice(0, firstUser), ...extraArtifacts, ...base.slice(firstUser), ...extraUsers];
};

export const loadDataset = (name: DatasetName): Dataset =>
  name === "Many definitions"
    ? { isAuthenticated: true, validators: manyDefinitions() }
    : loadDatasetV3(name);
