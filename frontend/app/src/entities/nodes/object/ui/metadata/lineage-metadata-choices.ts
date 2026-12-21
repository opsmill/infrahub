import type { LineageMetadataChoices } from "@/shared/components/form/type";

export const LEAVE_UNCHANGED_LABEL = "Leave unchanged";
export const NO_SOURCE_LABEL = "No source";

export const INHERITED_LINEAGE_METADATA_CHOICES: LineageMetadataChoices = {
  owners: {
    labels: { "not-set": "Inherited", "no-owner": "No owner" },
    offered: ["not-set", "no-owner"],
    notSetDescription: "inherited owners",
    inheritsWhenUnset: true,
  },
  acceptsProfileSources: true,
};

// An object reads a value with a profile in its sources as set by that profile, so a given profile source would reset it.
export const TARGET_LINEAGE_METADATA_CHOICES: LineageMetadataChoices = {
  owners: {
    labels: { "not-set": "Same owner as object", "no-owner": "No owner" },
    offered: ["not-set", "no-owner"],
    notSetDescription: "same owner as object",
    inheritsWhenUnset: false,
  },
  acceptsProfileSources: false,
};

// With nothing to inherit from, leaving owners unset and choosing no owner both mean no owner.
export const NOTHING_TO_INHERIT_LINEAGE_METADATA_CHOICES: LineageMetadataChoices = {
  owners: {
    labels: { "not-set": "No owner", "no-owner": "No owner" },
    offered: ["not-set"],
    notSetDescription: "no owner",
    inheritsWhenUnset: false,
  },
  acceptsProfileSources: true,
};

// A profile has no profile of its own to give it a list of sources, and the backend refuses any other list that holds a profile.
export const PROFILE_LINEAGE_METADATA_CHOICES: LineageMetadataChoices = {
  ...NOTHING_TO_INHERIT_LINEAGE_METADATA_CHOICES,
  acceptsProfileSources: false,
};

// The backend gives a field without owners the owners of its profile or template.
export const PROFILE_FIELD_LINEAGE_METADATA_CHOICES: LineageMetadataChoices = {
  owners: {
    labels: { "not-set": "Same owner as profile", "no-owner": "No owner" },
    offered: ["not-set", "no-owner"],
    notSetDescription: "same owner as profile",
    inheritsWhenUnset: true,
  },
  acceptsProfileSources: false,
};

export const TEMPLATE_FIELD_LINEAGE_METADATA_CHOICES: LineageMetadataChoices = {
  owners: {
    labels: { "not-set": "Same owner as template", "no-owner": "No owner" },
    offered: ["not-set", "no-owner"],
    notSetDescription: "same owner as template",
    inheritsWhenUnset: true,
  },
  acceptsProfileSources: false,
};
