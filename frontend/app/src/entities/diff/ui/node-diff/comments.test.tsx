import { QueryClientProvider } from "@tanstack/react-query";
import type React from "react";
import { afterEach, describe, expect, test, vi } from "vitest";

import { queryClient } from "@/shared/api/rest/client";

import { AuthContext } from "@/entities/authentication/ui/auth-provider";
import {
  type DiffThread,
  getDiffComments,
} from "@/entities/diff/domain/use-cases/get-diff-comments";
import { getDiffThread } from "@/entities/diff/domain/use-cases/get-diff-thread";
import { DiffComments } from "@/entities/diff/ui/node-diff/comments";
import { useGetDiffThread } from "@/entities/diff/ui/queries/get-diff-thread.query";
import { createObject } from "@/entities/nodes/object/domain/use-cases/create-object";

import {
  passTime,
  useMovableClock,
} from "../../../../../tests/components/application-query-client";
import { render } from "../../../../../tests/components/render";

vi.mock("react-router", async (importOriginal) => ({
  ...(await importOriginal<typeof import("react-router")>()),
  useParams: () => ({ proposedChangeId: "pc-1" }),
}));
vi.mock("@/entities/diff/domain/use-cases/get-diff-comments");
vi.mock("@/entities/diff/domain/use-cases/get-diff-thread");
vi.mock("@/entities/nodes/object/domain/use-cases/create-object");

const emptyThread: DiffThread = { id: "thread-1", comments: { count: 0, edges: [] } };

const createdObject = (id: string) => ({ id }) as Awaited<ReturnType<typeof createObject>>;

function ThreadOfOtherNode() {
  const { isSuccess } = useGetDiffThread({
    proposedChangeId: "pc-1",
    objectPath: "data/device-2",
  });
  return <p>{isSuccess ? "Other thread loaded" : "Loading other thread"}</p>;
}

const renderComments = () =>
  render(
    <QueryClientProvider client={queryClient}>
      <AuthContext value={{ isAuthenticated: true } as React.ContextType<typeof AuthContext>}>
        <DiffComments path="data/device-1" />
        <ThreadOfOtherNode />
      </AuthContext>
    </QueryClientProvider>
  );

afterEach(() => {
  vi.resetAllMocks();
  queryClient.clear();
});

describe("DiffComments", () => {
  test("keeps the form and its text until the first comment is saved", async () => {
    // GIVEN
    vi.mocked(getDiffComments).mockResolvedValueOnce({ thread: null });
    const component = await renderComments();
    await component.getByRole("textbox").fill("Is this VLAN still in use?");
    vi.mocked(getDiffComments).mockResolvedValue({ thread: emptyThread });
    vi.mocked(createObject)
      .mockResolvedValueOnce(createdObject("thread-1"))
      .mockReturnValueOnce(new Promise(() => {}));

    // WHEN
    await component.getByRole("button", { name: "Comment", exact: true }).click();

    // THEN
    await expect.poll(() => vi.mocked(createObject).mock.calls.length).toBe(2);
    expect(getDiffComments).toHaveBeenCalledTimes(1);
    await expect
      .element(component.getByRole("textbox"))
      .toHaveTextContent("Is this VLAN still in use?");
  });

  test("does not load the threads of the other nodes again after a comment", async () => {
    // GIVEN
    vi.mocked(getDiffThread).mockResolvedValue({ thread: null } as Awaited<
      ReturnType<typeof getDiffThread>
    >);
    vi.mocked(getDiffComments).mockResolvedValue({ thread: null });
    vi.mocked(createObject).mockResolvedValue(createdObject("thread-1"));
    const component = await renderComments();
    await expect.element(component.getByText("Other thread loaded")).toBeVisible();
    await component.getByRole("textbox").fill("Is this VLAN still in use?");

    // WHEN
    await component.getByRole("button", { name: "Comment", exact: true }).click();

    // THEN
    await expect.poll(() => vi.mocked(createObject).mock.calls.length).toBe(2);
    await expect.poll(() => vi.mocked(getDiffComments).mock.calls.length).toBe(2);
    expect(getDiffThread).toHaveBeenCalledTimes(1);
  });

  test("shows the thread that another user has started, instead of the form for a new one, when the comments are opened again", async () => {
    // GIVEN
    useMovableClock();
    vi.mocked(getDiffThread).mockResolvedValue({ thread: null } as Awaited<
      ReturnType<typeof getDiffThread>
    >);
    vi.mocked(getDiffComments).mockResolvedValueOnce({ thread: null });
    const firstVisit = await renderComments();
    await expect.element(firstVisit.getByRole("textbox")).toBeVisible();
    await firstVisit.unmount();
    vi.mocked(getDiffComments).mockResolvedValue({ thread: emptyThread });
    passTime(5);

    // WHEN
    const secondVisit = await renderComments();

    // THEN
    await expect
      .element(secondVisit.getByRole("button", { name: "Comment", exact: true }))
      .not.toBeInTheDocument();
    vi.useRealTimers();
  });
});
