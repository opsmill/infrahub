import { QSP } from "@/shared/config/qsp";

import { useAppHref } from "@/entities/navigation/ui/routing/use-app-href";
import {
  GENERIC_REPOSITORY_KIND,
  REPOSITORY_ERROR_IMPORT_FILTER,
} from "@/entities/repository/domain/model/repository";

export function useRepositoryUrls() {
  const href = useAppHref();
  return {
    list({ onlyFailing = false } = {}) {
      return href(`/objects/${GENERIC_REPOSITORY_KIND}`, {
        at: null,
        query: {
          [QSP.FILTER]: onlyFailing ? JSON.stringify([REPOSITORY_ERROR_IMPORT_FILTER]) : null,
        },
      });
    },
  };
}
