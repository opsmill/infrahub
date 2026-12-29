from __future__ import annotations

from infrahub import lock


class DiffLocker:
    lock_namespace = "diff-update"

    def __init__(self) -> None:
        self.lock_registry = lock.registry

    def get_lock_name(self, base_branch_name: str, diff_branch_name: str, is_incremental: bool) -> str:
        lock_name = f"{base_branch_name}__{diff_branch_name}"
        if is_incremental:
            lock_name += "__incremental"
        return lock_name

    def get_cache_keys(self, *, base_branch_name: str, diff_branch_name: str) -> list[str]:
        """Return the cache key of each of the two locks that an update of the diff of a branch holds."""
        return [
            lock.get_lock_cache_key(
                name=self.get_lock_name(
                    base_branch_name=base_branch_name, diff_branch_name=diff_branch_name, is_incremental=is_incremental
                ),
                namespace=self.lock_namespace,
            )
            for is_incremental in (False, True)
        ]

    def get_existing_lock(
        self, target_branch_name: str, source_branch_name: str, is_incremental: bool = False
    ) -> lock.InfrahubLock:
        """Return the lock to check for a diff update in progress, in this process or, through Redis, in another one."""
        name = self.get_lock_name(target_branch_name, source_branch_name, is_incremental)
        return self.lock_registry.get(name=name, namespace=self.lock_namespace)

    def acquire_lock(
        self, target_branch_name: str, source_branch_name: str, is_incremental: bool = False
    ) -> lock.InfrahubLock:
        name = self.get_lock_name(target_branch_name, source_branch_name, is_incremental)
        return self.lock_registry.get(name=name, namespace=self.lock_namespace)
