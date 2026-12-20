import type { FormOwnersValue } from "@/shared/components/form/type";

type OwnerChoiceId = Exclude<FormOwnersValue["status"], "has-owners">;

export interface OwnerChoices {
  labels: Record<OwnerChoiceId, string>;
  offered: OwnerChoiceId[];
  notSetDescription: string;
}

export interface MetadataChoices {
  owners: OwnerChoices;
  acceptsProfileSources: boolean;
}

export const INHERITED_METADATA_CHOICES: MetadataChoices = {
  owners: {
    labels: { "not-set": "Inherited", "no-owner": "No owner" },
    offered: ["not-set", "no-owner"],
    notSetDescription: "inherited owners",
  },
  acceptsProfileSources: true,
};

// An object reads a value with a profile in its sources as set by that profile, so a given profile source would reset it.
export const GIVEN_METADATA_CHOICES: MetadataChoices = {
  owners: {
    labels: { "not-set": "Same owner as object", "no-owner": "No owner" },
    offered: ["not-set", "no-owner"],
    notSetDescription: "same owner as object",
  },
  acceptsProfileSources: false,
};

// With nothing to inherit from, leaving owners unset and choosing no owner both mean no owner.
export const NOTHING_TO_INHERIT_METADATA_CHOICES: MetadataChoices = {
  owners: {
    labels: { "not-set": "No owner", "no-owner": "No owner" },
    offered: ["not-set"],
    notSetDescription: "no owner",
  },
  acceptsProfileSources: true,
};

// A profile has no profile of its own, so a field left unset takes the owners of the profile.
export const PROFILE_FIELD_METADATA_CHOICES: MetadataChoices = {
  owners: {
    labels: { "not-set": "Same owner as profile", "no-owner": "No owner" },
    offered: ["not-set", "no-owner"],
    notSetDescription: "same owner as profile",
  },
  acceptsProfileSources: false,
};

export const TEMPLATE_FIELD_METADATA_CHOICES: MetadataChoices = {
  owners: {
    labels: { "not-set": "Same owner as template", "no-owner": "No owner" },
    offered: ["not-set", "no-owner"],
    notSetDescription: "same owner as template",
  },
  acceptsProfileSources: false,
};
