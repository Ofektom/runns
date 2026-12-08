/**
 * Paystack Checkout (InlineJS v2), opened with the access code our API created. The popup's
 * own success callback never marks an order paid: it only moves the page to "Confirming your
 * payment…", and the order is paid when Paystack's webhook (or the server's check with
 * Paystack) says so.
 */

export const PAYSTACK_INLINE_URL = "https://js.paystack.co/v2/inline.js";

type Callbacks = {
  onSuccess?: (tx: { reference?: string }) => void;
  onCancel?: () => void;
  onError?: (error: { message?: string }) => void;
};

type PaystackPopInstance = { resumeTransaction: (accessCode: string, callbacks?: Callbacks) => unknown };

declare global {
  interface Window {
    PaystackPop?: new () => PaystackPopInstance;
  }
}

let loading: Promise<void> | null = null;

export function loadPaystack(src = PAYSTACK_INLINE_URL): Promise<void> {
  if (typeof window === "undefined") return Promise.reject(new Error("Paystack needs a browser"));
  if (window.PaystackPop) return Promise.resolve();
  loading ??= new Promise<void>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = src;
    script.async = true;
    script.onload = () => (window.PaystackPop ? resolve() : reject(new Error("Paystack didn't load")));
    script.onerror = () => {
      loading = null;
      reject(new Error("Paystack didn't load"));
    };
    document.head.appendChild(script);
  });
  return loading;
}

export type CheckoutOutcome = "closed_after_paying" | "cancelled";

/** Open the popup for an access code. Resolves when it closes. */
export async function openCheckout(accessCode: string): Promise<CheckoutOutcome> {
  await loadPaystack();
  const Pop = window.PaystackPop;
  if (!Pop) throw new Error("Paystack didn't load");
  return new Promise<CheckoutOutcome>((resolve, reject) => {
    new Pop().resumeTransaction(accessCode, {
      onSuccess: () => resolve("closed_after_paying"),
      onCancel: () => resolve("cancelled"),
      onError: (e) => reject(new Error(e?.message || "Paystack couldn't open")),
    });
  });
}
