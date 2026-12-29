import { describe, expect, test } from "vitest";

import { render } from "../../../../../tests/components/render";
import { MarkdownEditor } from "./index";

describe("MarkdownEditor", () => {
  // Highlighting stops without failing the editor when two versions of `@lezer/common` are installed.
  test("shows bold Markdown text in bold while editing", async () => {
    // GIVEN
    const markdown = "Check the **uplink ports** first";

    // WHEN
    const component = await render(<MarkdownEditor defaultValue={markdown} />);

    // THEN
    await expect
      .element(component.getByRole("textbox").getByText("uplink ports"))
      .toHaveStyle("font-weight: 700");
  });
});
