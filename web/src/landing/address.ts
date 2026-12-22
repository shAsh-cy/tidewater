import { HOME } from "../shell/links";

/** Where an address of the explorer leads from the time when it was the only page, or null. */
export function oldAddress({ hash, search }: Pick<Location, "hash" | "search">): string | null {
  return hash.startsWith("#/") ? `${HOME}explore/${search}${hash}` : null;
}
