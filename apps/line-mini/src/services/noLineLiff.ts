import type { Liff } from "./liffTypes";

/** No synthetic LINE identity: email login and browser fallbacks remain real. */
export function noLineLiff(): Liff {
  return {
    lineLogin: false,
    init: () => Promise.resolve(),
    isLoggedIn: () => false,
    isInClient: () => false,
    login: () => {},
    logout: () => {},
    getIDToken: () => null,
    isApiAvailable: () => false,
    shareTargetPicker: () => Promise.reject(new Error("LINE is switched off in this build")),
    openWindow: ({ url }) => {
      window.open(url, "_blank", "noopener");
    },
  };
}
