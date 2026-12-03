import type { Fees } from "@/lib/api/types";
import { formatNaira } from "@/lib/money";

const VEHICLE = { bicycle: "Bicycle", motorbike: "Motorbike", walker: "Walker" } as const;

export function FeeExample({ fees }: { fees: Fees }) {
  const e = fees.example;
  const rows: Array<[string, number]> = [
    ["Shopping budget", e.basket_kobo],
    [`Shopping fee (${e.items} items)`, e.shopping_fee_kobo],
    [`Delivery (${e.vehicle}, ${(e.distance_m / 1000).toFixed(1)} km)`, e.delivery_fee_kobo],
    ["Service fee", e.service_fee_kobo],
  ];
  return (
    <section aria-labelledby="example" className="rounded-[24px] border border-line-strong bg-card p-6">
      <h2 id="example" className="text-lg font-semibold text-ink">
        Example: {e.items} items, delivered {(e.distance_m / 1000).toFixed(1)} km
      </h2>
      <dl className="mt-3 flex flex-col gap-2">
        {rows.map(([label, value]) => (
          <div key={label} className="flex justify-between text-base">
            <dt className="text-ink">{label}</dt>
            <dd className="text-ink tabular-nums">{formatNaira(value)}</dd>
          </div>
        ))}
        <div className="mt-2 flex justify-between border-t border-line pt-3 text-xl font-semibold">
          <dt>Total</dt>
          <dd className="tabular-nums">{formatNaira(e.total_kobo)}</dd>
        </div>
      </dl>
    </section>
  );
}

export function FeeBands({ fees }: { fees: Fees }) {
  return (
    <div className="flex flex-col gap-3">
      <section aria-labelledby="shopping-fee" className="rounded-[24px] border border-line-strong bg-card p-6">
        <h3 id="shopping-fee" className="text-lg font-semibold text-ink">
          Shopping fee
        </h3>
        <dl data-testid="shopping-bands" className="mt-3 flex flex-col gap-2">
          {fees.shopping.map((b) => (
            <div key={b.label} className="flex justify-between text-base">
              <dt>{b.label}</dt>
              <dd className="tabular-nums">{formatNaira(b.amount_kobo)}</dd>
            </div>
          ))}
        </dl>
      </section>
      <section aria-labelledby="delivery-fee" className="rounded-[24px] border border-line-strong bg-card p-6">
        <h3 id="delivery-fee" className="text-lg font-semibold text-ink">
          Delivery
        </h3>
        <dl data-testid="delivery-bands" className="mt-3 flex flex-col gap-2">
          {(["bicycle", "motorbike"] as const).flatMap((v) =>
            (fees.delivery[v] ?? []).map((b) => (
              <div key={`${v}-${b.label}`} className="flex justify-between text-base">
                <dt>
                  {VEHICLE[v]}, {b.label}
                </dt>
                <dd className="tabular-nums">{formatNaira(b.amount_kobo)}</dd>
              </div>
            )),
          )}
        </dl>
      </section>
      <p className="text-[15px] text-muted">
        The service fee covers payment and transfer costs and is shown with your total.
        {fees.prelaunch_notice ? " Fees may change before launch." : ""}
      </p>
    </div>
  );
}

export function NoFees() {
  return <p className="rounded-2xl bg-card p-5 text-base text-ink">See the exact fees in the app before you pay.</p>;
}
