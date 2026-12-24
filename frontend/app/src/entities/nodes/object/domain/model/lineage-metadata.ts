import {
  READONLY_REPOSITORY_KIND,
  REPOSITORY_KIND,
} from "@/entities/repository/domain/model/repository";

export const KINDS_REFUSED_AS_OWNERS = [REPOSITORY_KIND, READONLY_REPOSITORY_KIND];
