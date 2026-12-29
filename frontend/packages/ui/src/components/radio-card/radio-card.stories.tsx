import type { Meta, StoryObj } from "@storybook/react-vite";
import type { ComponentProps } from "react";

import { RadioCard, RadioCardGroup } from "./radio-card";

const meta: Meta<typeof RadioCardGroup> = {
  component: RadioCardGroup,
  parameters: {
    layout: "centered",
  },
  args: {
    "aria-label": "Fruit",
    defaultValue: "banana",
    isDisabled: false,
  },
  argTypes: {
    isDisabled: { control: "boolean" },
  },
};

export default meta;

type Story = StoryObj<typeof meta>;

const FRUITS = [
  { value: "apple", label: "Apple" },
  { value: "banana", label: "Banana" },
  { value: "cherry", label: "Cherry" },
] as const;

function DefaultRender(args: ComponentProps<typeof RadioCardGroup>) {
  return (
    <RadioCardGroup {...args} className="w-72">
      {FRUITS.map((fruit) => (
        <RadioCard key={fruit.value} value={fruit.value}>
          {fruit.label}
        </RadioCard>
      ))}
    </RadioCardGroup>
  );
}

function DisabledOptionRender(args: ComponentProps<typeof RadioCardGroup>) {
  return (
    <RadioCardGroup {...args} className="w-72">
      {FRUITS.map((fruit) => (
        <RadioCard key={fruit.value} value={fruit.value} isDisabled={fruit.value === "cherry"}>
          {fruit.label}
        </RadioCard>
      ))}
    </RadioCardGroup>
  );
}

function WithDescriptionRender(args: ComponentProps<typeof RadioCardGroup>) {
  return (
    <RadioCardGroup {...args} className="w-72">
      {FRUITS.map((fruit) => (
        <RadioCard key={fruit.value} value={fruit.value}>
          <span className="flex flex-col gap-0.5">
            {fruit.label}
            <span className="text-foreground-muted text-xs">Picked fresh this morning</span>
          </span>
        </RadioCard>
      ))}
    </RadioCardGroup>
  );
}

export const Default: Story = {
  render: DefaultRender,
};

export const DisabledOption: Story = {
  render: DisabledOptionRender,
};

export const WithDescription: Story = {
  render: WithDescriptionRender,
};
