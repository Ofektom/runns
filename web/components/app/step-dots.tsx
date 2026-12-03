/** Steps 1–4 of the order (list, location, agent, confirm). The current one is a long dot. */
export function StepDots({ step, total = 4 }: { step: number; total?: number }) {
  return (
    <span className="flex items-center gap-1.5" role="img" aria-label={`Step ${step} of ${total}`}>
      {Array.from({ length: total }, (_, i) => (
        <span
          key={i}
          aria-hidden="true"
          className={i + 1 === step ? "h-1.5 w-[22px] rounded-full bg-primary" : "size-1.5 rounded-full bg-line-strong"}
        />
      ))}
    </span>
  );
}
