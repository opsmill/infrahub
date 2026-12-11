import { Button, Popover } from "@infrahub/ui";
import { PencilIcon } from "lucide-react";
import { DialogTrigger } from "react-aria-components";
import { type FieldValues, useForm } from "react-hook-form";

import { Form, FormSubmit } from "@/shared/components/ui/form";
import { pluralize } from "@/shared/utils/string";

import type { NodeCore } from "@/entities/nodes/object/domain/model/node";
import {
  GroupCard,
  GroupPanelBody,
  GroupPanelHeader,
} from "@/entities/nodes/object/ui/object-table/toolbar/actions/groups/group-panel";

import { notifyPrototype, ObjectLineage, SelectedObjects, useBulkFields } from "./bulk-shared";
import { FieldCard } from "./field-card";

/** The real bulk Edit, whose form gets the decided owners and sources: the ⋮ on each field and the Device metadata line. */
export function EditWithLineageAction({ selectedRows }: { selectedRows: Array<NodeCore> }) {
  return (
    <DialogTrigger>
      <Button variant="outline" size="xs">
        <PencilIcon className="size-3" />
        Edit
      </Button>
      <Popover placement="top start" className="border-transparent bg-transparent shadow-none">
        <EditPanels selectedRows={selectedRows} />
      </Popover>
    </DialogTrigger>
  );
}

function EditPanels({ selectedRows }: { selectedRows: Array<NodeCore> }) {
  const form = useForm<FieldValues>();
  const { fields } = useBulkFields();

  return (
    <div className="relative">
      <SelectedObjects selectedRows={selectedRows} />

      {/* biome-ignore lint/nursery/noTailwindArbitraryValue: calc: positions the panel relative to its own parent's width, as the real bulk edit does */}
      <GroupCard className="absolute bottom-0 left-[calc(100%+0.5rem)] w-100">
        <GroupPanelHeader>Set bulk changes</GroupPanelHeader>
        <GroupPanelBody>
          <Form
            form={form}
            className="p-4"
            onSubmit={() =>
              notifyPrototype(
                `the changes would apply to ${pluralize(selectedRows.length, "device")}.`
              )
            }
          >
            <ObjectLineage />
            {fields.map((field) => (
              <FieldCard key={field.name} field={field} />
            ))}
            <div className="flex justify-end">
              <FormSubmit>Save</FormSubmit>
            </div>
          </Form>
        </GroupPanelBody>
      </GroupCard>
    </div>
  );
}
