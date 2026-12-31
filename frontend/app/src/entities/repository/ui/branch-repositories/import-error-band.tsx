import { useObjectUrls } from "@/entities/nodes/object/ui/routing/object-urls";
import type {
  BranchRepository,
  RepositoryImportError,
} from "@/entities/repository/domain/model/branch-repository";
import { RepositoryErrorBand } from "@/entities/repository/ui/branch-repositories/repository-error-band";
import { useGetRepositoryImportError } from "@/entities/repository/ui/queries/get-repository-import-error.query";
import { useTaskUrls } from "@/entities/tasks/ui/routing/task-urls";

interface ImportErrorBandProps {
  repository: BranchRepository;
  branchName: string;
  isSyncing: boolean;
}

export function ImportErrorBand({ repository, branchName, isSyncing }: ImportErrorBandProps) {
  const importError = useGetRepositoryImportError({
    branchName,
    repositoryId: repository.id,
    isSyncing,
  });

  return (
    <RepositoryErrorBand
      tone="danger"
      repositoryName={repository.name}
      problem="import failed"
      action={useImportErrorAction(importError, repository, branchName)}
    >
      <ImportErrorDetails importError={importError} />
    </RepositoryErrorBand>
  );
}

function useImportErrorAction(
  importError: RepositoryImportError | undefined,
  repository: BranchRepository,
  branchName: string
) {
  const taskUrls = useTaskUrls();
  const objectUrls = useObjectUrls();

  if (!importError) return;
  if (importError.taskId) {
    return { to: taskUrls.details(importError.taskId), label: "View task log →" };
  }
  return {
    to: objectUrls.details(repository.kind, repository.id, { branch: branchName }),
    label: "Open repository",
  };
}

function ImportErrorDetails({ importError }: { importError: RepositoryImportError | undefined }) {
  if (!importError) {
    return <p className="text-xs text-foreground-muted">Loading the import log…</p>;
  }

  if (importError.status === "not-found") {
    return (
      <p className="text-xs text-danger-strong">
        The error details couldn't be found for this import.
      </p>
    );
  }

  return (
    <p className="font-mono text-xs leading-relaxed break-words whitespace-pre-wrap text-danger-strong">
      {importError.message}
    </p>
  );
}
