"use client";

/**
 * customer-agent: the delivery pin, a dashed service circle and a dot per nearby agent, with
 * the caption "Only agents close enough to serve you". Drawn as SVG (no tiles needed), and
 * never a market or place label.
 */
export function NearbyMiniMap({ agents }: { agents: number }) {
  const dots = Array.from({ length: Math.min(agents, 8) }, (_, i) => {
    const angle = (i / Math.max(Math.min(agents, 8), 1)) * Math.PI * 2 - Math.PI / 2;
    return { x: 195 + Math.cos(angle) * 74, y: 64 + Math.sin(angle) * 44 };
  });
  return (
    <figure className="relative overflow-hidden rounded-[20px] bg-[#e6efe9]" aria-label={`${agents} agents near you`}>
      <svg viewBox="0 0 390 128" className="block h-32 w-full" aria-hidden="true">
        <rect x="0" y="34" width="390" height="10" fill="#f7faf8" transform="rotate(-4 195 39)" />
        <rect x="0" y="92" width="390" height="10" fill="#f7faf8" transform="rotate(-3 195 97)" />
        <rect x="150" y="0" width="12" height="128" fill="#f7faf8" transform="rotate(4 156 64)" />
        <ellipse cx="195" cy="64" rx="92" ry="56" fill="#d6ecdf" fillOpacity="0.7" stroke="#2e9e5b" strokeDasharray="5 5" />
        {dots.map((d, i) => (
          <circle key={i} cx={d.x} cy={d.y} r="9" fill="#fff" stroke="#075E54" strokeWidth="4" />
        ))}
        <path d="M195 78s-12-11-12-21a12 12 0 0 1 24 0c0 10-12 21-12 21z" fill="#17201B" />
        <circle cx="195" cy="57" r="4.5" fill="#fff" />
      </svg>
      <figcaption className="absolute bottom-2 left-3 rounded-full bg-card px-3 py-1 text-sm font-semibold text-ink">
        Only agents close enough to serve you
      </figcaption>
    </figure>
  );
}
