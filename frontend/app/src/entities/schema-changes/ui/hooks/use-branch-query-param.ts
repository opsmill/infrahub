import { useDefaultBranch } from "@/entities/branches/ui/hooks/use-default-branch";

export function useBranchQueryParam(branchName: string): string | null;
export function useBranchQueryParam(branchName?: string): string | null | undefined;
export function useBranchQueryParam(branchName?: string) {
  const defaultBranch = useDefaultBranch();
  return branchName === defaultBranch?.name && branchName !== undefined ? null : branchName;
}
