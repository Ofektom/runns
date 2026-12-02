"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { RunnsLoader } from "@/components/brand/runns-loader";
import { Notice, OptionCard, SampleTag, Section, StepHeader, StickyFooter, selectedOption } from "@/components/order/parts";
import { useCurrentOrder } from "@/components/order/use-current-order";
import { Button } from "@/components/ui/button";
import { formatKm, formatNaira } from "@/lib/money";
import { ApiError, getAgents, updateOrder } from "@/lib/order/api";
import { cn } from "@/lib/utils";

export function ChooseScreen() {
  const router = useRouter();
  const order = useCurrentOrder();
  const pick = useMutation({ mutationFn: updateOrder, onSuccess: (o) => order.set(o) });
  const data = order.data;
  const options = data?.quote?.options ?? [];
  const chosen = data ? (selectedOption(data) ?? options.find((o) => o.best)) : undefined;
  const agents = useQuery({
    queryKey: ["agents", chosen?.vehicle],
    queryFn: () => getAgents(chosen?.vehicle),
    enabled: Boolean(chosen),
  });

  if (!data) return <RunnsLoader size={28} />;
  const blockers = data.quote?.blockers ?? [];
  const market = data.market?.replace(/ Market$/, "") ?? "the market";
  const preference = data.agent_preference as { kind: string; ref?: string };

  if (blockers.length > 0) {
    return (
      <>
        <StepHeader step={3} title="Almost there" />
        <Notice tone="warning">
          {blockers.includes("unpriced_items")
            ? "Some items need a spend limit before we can price the run."
            : blockers.includes("min_basket")
              ? "Your food budget is below the minimum."
              : "Your list needs a change before we can price the run."}{" "}
          <Link href="/order/list" className="font-medium underline">
            Back to your list
          </Link>
        </Notice>
      </>
    );
  }

  return (
    <>
      <StepHeader step={3} title="Who should run it?" />
      <Section title="How it gets to you">
        <p className="mb-3 text-sm text-muted">
          Fees include shopping, delivery and service. {market} to you is {formatKm(data.quote?.distance_m)}.
        </p>
        <div className="space-y-2" role="radiogroup" aria-label="How it gets to you">
          {options.map((option) => (
            <OptionCard
              key={option.vehicle}
              option={option}
              selected={chosen?.vehicle === option.vehicle}
              onSelect={() => pick.mutate({ vehicle: option.vehicle })}
            />
          ))}
        </div>
        {(data.quote?.notes ?? []).map((note) => (
          <p key={note} className="mt-2 text-xs text-muted">
            {note} Options depend on distance and how heavy the list is.
          </p>
        ))}
      </Section>

      <Section title="Your agent">
        <div className="space-y-2" role="radiogroup" aria-label="Your agent">
          <AgentChoice
            selected={preference.kind !== "agent"}
            onSelect={() => pick.mutate({ vehicle: chosen?.vehicle, agent: "best_match" })}
            title="Best match"
            badge="Recommended"
            detail="We pick the nearest top-rated agent who's free. Fastest start."
          />
          {agents.data?.length ? (
            <p className="pt-2 text-sm text-muted">Or choose someone available on a {chosen?.label.toLowerCase()}:</p>
          ) : null}
          {(agents.data ?? []).map((agent) => (
            <AgentChoice
              key={agent.ref}
              selected={preference.kind === "agent" && preference.ref === agent.ref}
              onSelect={() => pick.mutate({ vehicle: chosen?.vehicle, agent: agent.ref })}
              initials={agent.initials}
              title={agent.first_name}
              badge={agent.badge ?? undefined}
              sample={agent.is_sample}
              detail={`★ ${(agent.rating_tenths / 10).toFixed(1)} · ${agent.completed_runs} runs · ${formatKm(agent.distance_m)}`}
            />
          ))}
        </div>
        <p className="mt-3 text-xs text-muted">
          If your pick can&apos;t take it within 90 seconds, we give it to the best match. Agents are verified with ID and a
          selfie. Their phone numbers stay private: you message your agent here on Runns.
        </p>
      </Section>

      {pick.isError ? <Notice tone="critical">{pick.error instanceof ApiError ? pick.error.message : "Please try again."}</Notice> : null}

      <StickyFooter
        amount={chosen?.total_kobo}
        caption={chosen ? `${formatNaira(data.basket_kobo)} food + ${formatNaira(chosen.fees_kobo)} fees` : undefined}
      >
        <Button
          className="h-11 px-6"
          disabled={!chosen || pick.isPending}
          onClick={async () => {
            if (chosen && data.vehicle !== chosen.vehicle) await pick.mutateAsync({ vehicle: chosen.vehicle });
            router.push("/order/review");
          }}
        >
          Next
        </Button>
      </StickyFooter>
    </>
  );
}

function AgentChoice({
  selected,
  onSelect,
  title,
  detail,
  badge,
  initials,
  sample,
}: {
  selected: boolean;
  onSelect: () => void;
  title: string;
  detail: string;
  badge?: string;
  initials?: string;
  sample?: boolean;
}) {
  return (
    <label
      className={cn(
        "flex min-h-11 cursor-pointer items-center gap-3 rounded-card border bg-card p-3",
        selected ? "border-primary ring-2 ring-primary" : "border-line",
      )}
    >
      <input type="radio" name="agent" checked={selected} onChange={onSelect} className="size-4 accent-[#075e54]" />
      {initials ? (
        <span aria-hidden="true" className="flex size-9 items-center justify-center rounded-full bg-tint text-sm font-semibold text-primary">
          {initials}
        </span>
      ) : null}
      <span className="flex-1">
        <span className="flex items-center gap-2 font-medium text-ink">
          {title}
          {badge ? <span className="rounded bg-tint px-1.5 py-0.5 text-[11px] font-medium text-primary">{badge}</span> : null}
          {sample ? <SampleTag /> : null}
        </span>
        <span className="block text-sm text-muted">{detail}</span>
      </span>
    </label>
  );
}
