import type { ContextParams } from "@/shared/api/types";

import { getProfilesFromApi } from "@/entities/nodes/profiles/api/get-profiles-from-api";
import type { ProfileData } from "@/entities/nodes/profiles/domain/model/profile";
import { getProfileSchemas } from "@/entities/nodes/profiles/domain/rules/get-profile-schemas";
import type { NodeSchema } from "@/entities/schema/domain/model/schema";

export interface GetProfilesParams extends ContextParams {
  schema: NodeSchema;
}
export type GetProfiles = (params: GetProfilesParams) => Promise<ProfileData[]>;

export const getProfiles: GetProfiles = async ({ schema, branchName, atDate }) => {
  const profileSchemasToQuery = getProfileSchemas(schema);

  if (profileSchemasToQuery.length === 0) {
    return [];
  }

  const { data, errors } = await getProfilesFromApi({
    profileSchemas: profileSchemasToQuery,
    branchName,
    atDate,
  });

  if (errors) {
    throw new Error(errors.map((e) => e.message).join("; "));
  }

  return profileSchemasToQuery.reduce((acc, profileSchema) => {
    const profilesData =
      data[profileSchema.kind!]?.edges?.map((edge: { node: ProfileData }) => edge.node) ?? [];
    return [...acc, ...profilesData];
  }, [] as ProfileData[]);
};
