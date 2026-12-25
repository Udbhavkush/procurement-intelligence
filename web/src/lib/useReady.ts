import { useSyncExternalStore } from "react";

const never = () => () => {};

/** False until the page's scripts run. Submitting a form before then would reload the page. */
export const useReady = () =>
  useSyncExternalStore(
    never,
    () => true,
    () => false,
  );
