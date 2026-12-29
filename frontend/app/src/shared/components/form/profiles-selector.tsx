import { Button, Spinner } from "@infrahub/ui";
import { useEffect, useId } from "react";

import { Icon } from "@/shared/components/display/icon";
import ErrorScreen from "@/shared/components/errors/error-screen";
import { LoadingIndicator } from "@/shared/components/loading/loading-indicator";
import { Badge } from "@/shared/components/ui/badge";
import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxItem,
  ComboboxList,
} from "@/shared/components/ui/combobox";
import Label from "@/shared/components/ui/label";
import { PopoverTrigger } from "@/shared/components/ui/popover";
import { inputStyle } from "@/shared/components/ui/style";
import { classNames } from "@/shared/utils/common";

import { getNodeLabel } from "@/entities/nodes/object/domain/rules/get-node-label";
import type { ProfileData } from "@/entities/nodes/profiles/domain/model/profile";
import { useGetProfiles } from "@/entities/nodes/profiles/ui/queries/get-profiles.query";
import type { PermissionDecision } from "@/entities/permission/domain/model/permission";
import type { NodeSchema } from "@/entities/schema/domain/model/schema";

type ProfilesSelectorProps = {
  schema: NodeSchema;
  profilesDecision?: PermissionDecision;
  value?: ProfileData[];
  defaultValue?: ProfileData[];
  onChange: (item: ProfileData[]) => void;
};

export const ProfilesSelector = ({
  schema,
  value,
  defaultValue,
  profilesDecision,
  onChange,
}: ProfilesSelectorProps) => {
  const id = useId();
  const { data: profiles = [], error, isPending } = useGetProfiles({ schema });

  useEffect(() => {
    if (!value && defaultValue && profiles.length && !isPending) {
      const defaultProfiles = defaultValue
        .map((defaultProfile) => {
          return profiles.find((profile) => {
            return profile.id === defaultProfile.id;
          });
        })
        .filter((profile): profile is ProfileData => {
          return !!profile?.id;
        });

      onChange(defaultProfiles);
    }
  }, [defaultValue, isPending, profiles, value, onChange]);

  if (isPending) return <LoadingIndicator className="p-4" />;

  if (error) return <ErrorScreen message={error.message} />;

  if (profilesDecision && !profilesDecision.isAllowed) {
    return (
      <div className="p-4">
        <div>Profiles</div>
        {defaultValue?.map((profile) => (
          <Badge key={profile.id}>{getNodeLabel(profile)}</Badge>
        ))}
        <p className="text-foreground-muted text-xs">
          You cannot change profiles. {profilesDecision.message}
        </p>
      </div>
    );
  }

  if (!profiles || profiles.length === 0) return null;

  const selectedValues = value ?? [];

  const handleChange = (profile: ProfileData) => {
    onChange([...selectedValues, profile]);
  };

  const handleRemove = (profile: ProfileData) => {
    onChange(selectedValues.filter((item) => item.id !== profile.id));
  };

  return (
    <div className="bg-surface/70 p-4">
      <Label htmlFor={id}>
        Select profiles <span className="ml-1 text-foreground-muted text-xs italic">optional</span>
      </Label>

      <Combobox>
        <PopoverTrigger asChild>
          <div
            className={classNames(
              inputStyle,
              "has-[>:last-child:focus]:border-ring has-[>:last-child:focus]:outline-hidden has-[>:last-child:focus]:ring-2 has-[>:last-child:focus]:ring-ring-halo",
              "cursor-pointer"
            )}
          >
            <div className="flex grow flex-wrap gap-2">
              {selectedValues?.map((profile) => (
                <Badge key={id} className="flex items-center gap-1 pr-0.5">
                  {getNodeLabel(profile)}

                  <Button
                    size="xs"
                    shape="circle"
                    variant="ghost"
                    preventFocusOnPress
                    onPress={() => {
                      handleRemove(profile);
                    }}
                    className="h-4 w-4 text-subtle-muted data-hovered:text-foreground"
                    aria-label="Remove"
                    data-testid="remove-option"
                  >
                    &times;
                  </Button>
                </Badge>
              ))}
            </div>

            {isPending && <Spinner className="ml-auto" />}

            <button id={id} type="button" className="h-3.5 w-3.5 text-subtle-muted outline-hidden">
              <Icon icon="mdi:unfold-more-horizontal" />
            </button>
          </div>
        </PopoverTrigger>

        <ComboboxContent>
          <ComboboxList>
            <ComboboxEmpty>No profiles found</ComboboxEmpty>
            {profiles
              .filter((profile) => !selectedValues.some((value) => value.id === profile.id))
              .map((item) => (
                <ComboboxItem
                  key={item.id}
                  value={getNodeLabel(item)}
                  onSelect={() => handleChange(item)}
                >
                  {getNodeLabel(item)}
                </ComboboxItem>
              ))}
          </ComboboxList>
        </ComboboxContent>
      </Combobox>
    </div>
  );
};
