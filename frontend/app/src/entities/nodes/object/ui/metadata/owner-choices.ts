import type { FormOwnersValue } from "@/shared/components/form/type";

type OwnerChoiceId = Exclude<FormOwnersValue["status"], "has-owners">;

export interface OwnerChoices {
  labels: Record<OwnerChoiceId, string>;
  offered: OwnerChoiceId[];
  notSetDescription: string;
}

export const INHERITED_OWNER_CHOICES: OwnerChoices = {
  labels: { "not-set": "Inherited", "no-owner": "No owner" },
  offered: ["not-set", "no-owner"],
  notSetDescription: "inherited owners",
};

export const GIVEN_OWNER_CHOICES: OwnerChoices = {
  labels: { "not-set": "Same owner as object", "no-owner": "No owner" },
  offered: ["not-set", "no-owner"],
  notSetDescription: "same owner as object",
};

// With nothing to inherit from, leaving owners unset and choosing no owner both mean no owner.
export const NOTHING_TO_INHERIT_OWNER_CHOICES: OwnerChoices = {
  labels: { "not-set": "No owner", "no-owner": "No owner" },
  offered: ["not-set"],
  notSetDescription: "no owner",
};
