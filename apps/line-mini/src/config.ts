/** "" = same origin; Caddy (deployment) or the Vite proxy (development) routes /api. */
export const apiBaseUrl: string = import.meta.env.VITE_API_BASE_URL ?? "";

/** The LIFF app ID (public, set at build time from the GitHub variable LIFF_ID). */
export const liffId: string = import.meta.env.VITE_LIFF_ID ?? "";

/** Missing or unrecognized build settings must not disable LINE. */
export function lineLoginAllowed(flag: string | undefined): boolean {
  return flag !== "off";
}

export const lineLoginEnabled: boolean = lineLoginAllowed(import.meta.env.VITE_LINE_LOGIN as string | undefined);

/** What decides the restricted local dev login (NFR-DEV-002). */
export interface DevLoginEnv {
  /** import.meta.env.DEV: a Vite development server, never a production build. */
  dev: boolean;
  /** VITE_DEV_LOGIN: the explicit local switch, exactly "1". */
  flag: string | undefined;
  /** location.hostname of the page. */
  hostname: string;
  /** The API base: only "" (same-origin /api through the Vite proxy) qualifies. */
  apiBase: string;
}

const LOOPBACK_HOSTNAMES = new Set(["localhost", "127.0.0.1"]);

/** All four must hold; anything else is the normal LINE login (AC-NFR-DEV-001-01). */
export function devLoginAllowed(env: DevLoginEnv): boolean {
  return env.dev && env.flag === "1" && LOOPBACK_HOSTNAMES.has(env.hostname) && env.apiBase === "";
}

/** The local dev login switch for this page. Production builds replace
 * import.meta.env.DEV with false, so the dev branch is dropped from the bundle. */
export function devLoginEnabled(): boolean {
  if (!import.meta.env.DEV) return false;
  return devLoginAllowed({
    dev: import.meta.env.DEV,
    flag: import.meta.env.VITE_DEV_LOGIN as string | undefined,
    hostname: window.location.hostname,
    apiBase: apiBaseUrl,
  });
}
