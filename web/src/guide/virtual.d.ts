declare module "virtual:guide" {
  import type { Block } from "../../scripts/markdown";
  const guide: readonly Block[] | null;
  export default guide;
}
