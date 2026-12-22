import type React from "react";
import { describe, expect, it, vi } from "vitest";
import { userEvent } from "vitest/browser";

import {
  Form,
  FormActions,
  FormField,
  type FormProps,
  FormSubmit,
  findErrorMessage,
} from "@/shared/components/ui/form";
import { classNames } from "@/shared/utils/common";

import { render } from "../../../../tests/components/render";

describe("findErrorMessage", () => {
  it("returns undefined when there is no error", () => {
    expect(findErrorMessage(undefined)).toBeUndefined();
    expect(findErrorMessage(null)).toBeUndefined();
  });

  it("returns a field's own error message", () => {
    expect(findErrorMessage({ type: "required", message: "Required", ref: {} })).toBe("Required");
  });

  it("descends into a nested child-field error", () => {
    // RHF nests child-field errors under the parent path, e.g. a from-pool
    // allocation's prefix-length field.
    const error = {
      value: {
        from_pool: { prefixLength: { type: "validate", message: "Value must be at most 128" } },
      },
    };
    expect(findErrorMessage(error)).toBe("Value must be at most 128");
  });

  it("ignores the type/ref keys and an empty message", () => {
    expect(findErrorMessage({ type: "validate", ref: {}, message: "" })).toBeUndefined();
  });

  it("returns undefined when no message exists anywhere in the tree", () => {
    expect(findErrorMessage({ value: { from_pool: { id: { ref: {} } } } })).toBeUndefined();
  });
});

interface NameFormProps {
  onSubmit: FormProps<{ name: string }>["onSubmit"];
}

const NameForm = ({ onSubmit }: NameFormProps) => (
  <Form defaultValues={{ name: "Router" }} onSubmit={onSubmit}>
    <FormField name="name" render={({ field }) => <input aria-label="Name" {...field} />} />
    <FormSubmit>Save</FormSubmit>
  </Form>
);

describe("Form", () => {
  it("gives the submit handler the values the form started from", async () => {
    // GIVEN
    const onSubmit = vi.fn();
    const component = await render(<NameForm onSubmit={onSubmit} />);

    // WHEN
    await component.getByRole("textbox", { name: "Name" }).fill("Switch");
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => onSubmit.mock.calls[0])
      .toEqual([{ name: "Switch" }, { initialValues: { name: "Router" } }]);
  });

  it("starts the next submit from the values of the last successful submit", async () => {
    // GIVEN
    const onSubmit = vi.fn();
    const component = await render(<NameForm onSubmit={onSubmit} />);
    await component.getByRole("textbox", { name: "Name" }).fill("Switch");
    await component.getByRole("button", { name: "Save" }).click();
    await expect.poll(() => onSubmit.mock.calls.length).toBe(1);

    // WHEN
    await component.getByRole("textbox", { name: "Name" }).fill("Firewall");
    await component.getByRole("button", { name: "Save" }).click();

    // THEN
    await expect
      .poll(() => onSubmit.mock.calls[1])
      .toEqual([{ name: "Firewall" }, { initialValues: { name: "Switch" } }]);
  });
});

const OVERFLOWING_FIELDS_CLASS = "h-150";
const FITTING_FIELDS_CLASS = "h-12";

interface ScrollableFormProps {
  fieldsClassName: string;
  scrollAreaClassName?: string;
  belowFormClassName?: string;
  children?: React.ReactNode;
}

const ScrollableForm = ({
  fieldsClassName,
  scrollAreaClassName = "p-3",
  belowFormClassName = "h-0",
  children,
}: ScrollableFormProps) => (
  <div data-testid="scroll-area" className={classNames("h-50 overflow-auto", scrollAreaClassName)}>
    <div data-testid="above-form" className="h-0" />
    <Form>
      <div className={fieldsClassName} />
      {children}
      <FormActions data-testid="form-actions">
        <FormSubmit>Save</FormSubmit>
      </FormActions>
    </Form>
    <div className={belowFormClassName} />
  </div>
);

type RenderedForm = Awaited<ReturnType<typeof render>>;

const TRANSPARENT = "rgba(0, 0, 0, 0)";

// Scroll timelines apply from a later frame, and until then the bar shows its resting look; the frames also let a scroll that focus starts finish.
const waitForFirstFrames = () =>
  new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)));

const getVisibleBottom = (element: Element) =>
  element.getBoundingClientRect().top + element.clientTop + element.clientHeight;

const RESTING_LOOK = {
  borderTopColor: TRANSPARENT,
  backgroundColor: TRANSPARENT,
  hasShadow: false,
};

const getActionsLook = (component: RenderedForm) => {
  const { borderTopColor, backgroundColor, boxShadow } = getComputedStyle(
    component.getByTestId("form-actions").element()
  );
  // A shadow animated back to its resting value computes as a transparent shadow rather than none.
  const hasShadow = boxShadow !== "none" && !boxShadow.startsWith(TRANSPARENT);
  return { borderTopColor, backgroundColor, hasShadow };
};

// The separator, the background and the padding cover come from one keyframe, so they apply in the same frame.
const expectPinned = async (component: RenderedForm) => {
  await expect.poll(() => getActionsLook(component).borderTopColor).not.toBe(TRANSPARENT);
  const { backgroundColor, hasShadow } = getActionsLook(component);
  expect(backgroundColor).not.toBe(TRANSPARENT);
  expect(hasShadow).toBe(true);
};

// The computed shadow lists the horizontal offset, then the vertical one, as its first two lengths.
const getShadowOffsetY = (boxShadow: string) =>
  Number.parseFloat(boxShadow.match(/-?[\d.]+px/g)?.[1] ?? "0");

const scrollToEnd = (component: RenderedForm) => {
  const scrollArea = component.getByTestId("scroll-area").element();
  scrollArea.scrollTop = scrollArea.scrollHeight;
};

describe("FormActions", () => {
  it("draws the background and separator while fields are hidden beneath the buttons", async () => {
    // GIVEN
    const fieldsClassName = OVERFLOWING_FIELDS_CLASS;

    // WHEN
    const component = await render(<ScrollableForm fieldsClassName={fieldsClassName} />);

    // THEN
    await expectPinned(component);
  });

  it("covers the padding of the scroll area beneath the buttons while fields are hidden", async () => {
    // GIVEN
    const scrollAreaClassName = "p-3";

    // WHEN
    const component = await render(
      <ScrollableForm
        fieldsClassName={OVERFLOWING_FIELDS_CLASS}
        scrollAreaClassName={scrollAreaClassName}
      />
    );

    // THEN
    await expectPinned(component);
    const { boxShadow } = getComputedStyle(component.getByTestId("form-actions").element());
    const { paddingBottom } = getComputedStyle(component.getByTestId("scroll-area").element());
    expect(getShadowOffsetY(boxShadow)).toBeGreaterThanOrEqual(Number.parseFloat(paddingBottom));
  });

  it("keeps the buttons fully in view in a scroll area without padding", async () => {
    // GIVEN
    const scrollAreaClassName = "p-0";

    // WHEN
    const component = await render(
      <ScrollableForm
        fieldsClassName={OVERFLOWING_FIELDS_CLASS}
        scrollAreaClassName={scrollAreaClassName}
      />
    );

    // THEN
    const saveBottom = component
      .getByRole("button", { name: "Save" })
      .element()
      .getBoundingClientRect().bottom;
    expect(saveBottom).toBeLessThan(
      getVisibleBottom(component.getByTestId("scroll-area").element())
    );
  });

  it("drops the background and separator once the end of the form is scrolled into view", async () => {
    // GIVEN
    const component = await render(<ScrollableForm fieldsClassName={OVERFLOWING_FIELDS_CLASS} />);
    await expectPinned(component);

    // WHEN
    scrollToEnd(component);

    // THEN
    await expect.poll(() => getActionsLook(component)).toEqual(RESTING_LOOK);
  });

  it("drops the background and separator at the end of a form whose height is not a whole number of pixels", async () => {
    // GIVEN
    const component = await render(
      <ScrollableForm fieldsClassName={OVERFLOWING_FIELDS_CLASS} scrollAreaClassName="p-0">
        <p className="text-sm/snug">Line with a fractional height</p>
      </ScrollableForm>
    );
    await expectPinned(component);

    // WHEN
    scrollToEnd(component);

    // THEN
    await expect.poll(() => getActionsLook(component)).toEqual(RESTING_LOOK);
  });

  it("draws the background and separator when content above the form grows and pushes fields out of view", async () => {
    // GIVEN
    const component = await render(<ScrollableForm fieldsClassName={FITTING_FIELDS_CLASS} />);
    await waitForFirstFrames();

    // WHEN
    component
      .getByTestId("above-form")
      .element()
      .classList.replace("h-0", OVERFLOWING_FIELDS_CLASS);

    // THEN
    await expectPinned(component);
  });

  it("keeps a field scrolled into view at the bottom edge above the buttons", async () => {
    // GIVEN
    const component = await render(
      <ScrollableForm fieldsClassName={OVERFLOWING_FIELDS_CLASS}>
        <input aria-label="Last field" />
      </ScrollableForm>
    );
    const lastField = component.getByRole("textbox", { name: "Last field" }).element();

    // WHEN
    lastField.scrollIntoView({ block: "nearest" });

    // THEN
    await expect
      .poll(() => lastField.getBoundingClientRect().bottom)
      .toBeLessThanOrEqual(
        component.getByTestId("form-actions").element().getBoundingClientRect().top
      );
  });

  it("leaves the scroll position alone when focus moves to a pinned button", async () => {
    // GIVEN
    const component = await render(
      <ScrollableForm fieldsClassName={OVERFLOWING_FIELDS_CLASS}>
        <input aria-label="Middle field" />
        <div className={OVERFLOWING_FIELDS_CLASS} />
      </ScrollableForm>
    );
    component.getByRole("textbox", { name: "Middle field" }).element().focus();
    await waitForFirstFrames();
    const scrollArea = component.getByTestId("scroll-area").element();
    const scrollTopBefore = scrollArea.scrollTop;

    // WHEN
    await userEvent.tab();
    await waitForFirstFrames();

    // THEN
    expect(document.activeElement).toBe(component.getByRole("button", { name: "Save" }).element());
    expect(scrollArea.scrollTop).toBe(scrollTopBefore);
  });

  it("lets an option of a list inside the form scroll flush to the bottom of that list", async () => {
    // GIVEN
    const component = await render(
      <ScrollableForm fieldsClassName={FITTING_FIELDS_CLASS}>
        <div role="listbox" aria-label="Options" className="h-20 overflow-auto">
          <div className="h-50" />
          <div role="option" aria-selected={false} tabIndex={-1}>
            Highlighted option
          </div>
          <div className="h-50" />
        </div>
      </ScrollableForm>
    );
    const option = component.getByRole("option", { name: "Highlighted option" }).element();

    // WHEN
    option.scrollIntoView({ block: "nearest" });

    // THEN
    const list = component.getByRole("listbox", { name: "Options" }).element();
    await expect
      .poll(() => option.getBoundingClientRect().bottom)
      .toBeCloseTo(getVisibleBottom(list), 0);
  });

  it("draws no background or separator when every field fits in the scroll area", async () => {
    // GIVEN
    const fieldsClassName = FITTING_FIELDS_CLASS;

    // WHEN
    const component = await render(<ScrollableForm fieldsClassName={fieldsClassName} />);
    await waitForFirstFrames();

    // THEN
    expect(getActionsLook(component)).toEqual(RESTING_LOOK);
  });

  it("draws no background or separator when the form fits and content after it overflows", async () => {
    // GIVEN
    const fieldsClassName = FITTING_FIELDS_CLASS;

    // WHEN
    const component = await render(
      <ScrollableForm
        fieldsClassName={fieldsClassName}
        belowFormClassName={OVERFLOWING_FIELDS_CLASS}
      />
    );
    await waitForFirstFrames();

    // THEN
    expect(getActionsLook(component)).toEqual(RESTING_LOOK);
  });
});
