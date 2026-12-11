/**
 * Which admin roles see and act on what. The API enforces the same rules (403); these only
 * decide which links and buttons are shown.
 */
export type AdminRoleName = "owner" | "ops" | "finance" | "support" | "marketing";

const FINANCE_VIEW: AdminRoleName[] = ["owner", "finance", "ops"];
const FINANCE_ACT: AdminRoleName[] = ["owner", "finance"];
const PLACES_EDIT: AdminRoleName[] = ["owner", "ops"];

const is = (allowed: AdminRoleName[]) => (role: string | null | undefined) => allowed.includes(role as AdminRoleName);

/** Finance pages: owner, finance and ops. */
export const canViewFinance = is(FINANCE_VIEW);
/** Approve payouts and refunds, retry, resolve issues: owner and finance. */
export const canActOnFinance = is(FINANCE_ACT);
/** Add, edit and hide places: owner and ops (every role can view). */
export const canEditPlaces = is(PLACES_EDIT);

const AGENTS_ACT: AdminRoleName[] = ["owner", "ops"];
/** Approve, reject, suspend and re-tier agents; unlock a delivery PIN: owner and ops. */
export const canActOnAgents = is(AGENTS_ACT);

const SETTINGS_EDIT: AdminRoleName[] = ["owner"];
/** Change a business setting or flag: owners only (every role can view). */
export const canEditSettings = is(SETTINGS_EDIT);

const DISPUTES_ACT: AdminRoleName[] = ["owner", "ops"];
/** Decide and escalate disputes: owner and ops (an escalated one: owner only). */
export const canActOnDisputes = is(DISPUTES_ACT);
/** Record money recovered from a guarantor: owner and finance. */
export const canRecoverDisputes = is(FINANCE_ACT);
