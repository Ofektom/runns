import { Suspense } from "react";

import { FeeBands, FeeExample } from "@/components/site/fee-tables";
import { FeesLive } from "@/components/site/fees-live";
import { serverFees } from "@/lib/fees-server";
import { formatNaira } from "@/lib/money";

async function ServerFees({ part }: { part: "example" | "bands" | "band" }) {
  const fees = await serverFees();
  if (part === "band") {
    if (!fees) return null;
    const bike = fees.delivery.bicycle ?? [];
    const moto = fees.delivery.motorbike ?? [];
    return (
      <section aria-labelledby="fees-band" className="hidden rounded-3xl bg-[#f3eedf] p-10 md:block">
        <h2 id="fees-band" className="font-heading text-4xl font-semibold text-primary">
          Simple fees, shown before you pay
        </h2>
        <div className="mt-6 grid grid-cols-3 gap-4">
          <div className="rounded-2xl bg-card p-5">
            <h3 className="font-semibold">Shopping fee</h3>
            <ul className="mt-2 text-sm text-muted">
              {fees.shopping.map((b) => (
                <li key={b.label}>
                  {formatNaira(b.amount_kobo)} for {b.label}
                </li>
              ))}
            </ul>
          </div>
          <div className="rounded-2xl bg-card p-5">
            <h3 className="font-semibold">Delivery</h3>
            <p className="mt-2 text-sm text-muted">
              Bicycle: {formatNaira(bike[0]?.amount_kobo)}–{formatNaira(bike[bike.length - 1]?.amount_kobo)}
              <br />
              Motorbike: {formatNaira(moto[0]?.amount_kobo)}–{formatNaira(moto[moto.length - 1]?.amount_kobo)}
            </p>
          </div>
          <div className="rounded-2xl bg-card p-5">
            <h3 className="font-semibold">Service fee</h3>
            <p className="mt-2 text-sm text-muted">Shown in your total before you pay. It covers payment and transfer charges.</p>
          </div>
        </div>
      </section>
    );
  }
  if (!fees) return <FeesLive part={part} />;
  return part === "example" ? <FeeExample fees={fees} /> : <FeeBands fees={fees} />;
}

export function FeeExampleSection() {
  return (
    <Suspense fallback={<div className="skeleton h-40 rounded-[24px]" aria-hidden="true" />}>
      <ServerFees part="example" />
    </Suspense>
  );
}

export function FeeBandsSection() {
  return (
    <Suspense fallback={<div className="skeleton h-60 rounded-[24px]" aria-hidden="true" />}>
      <ServerFees part="bands" />
    </Suspense>
  );
}

/** The home page's desktop fees band (landing.png); hidden when the fees can't be read. */
export function FeeBand() {
  return (
    <Suspense fallback={null}>
      <ServerFees part="band" />
    </Suspense>
  );
}
