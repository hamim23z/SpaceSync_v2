"use client";
import { useState } from "react";
import { STYLE_COLORS } from "../lib/scene";
import { formatUsd } from "../lib/units";
import type { CatalogItem } from "../lib/types";

function ItemPhoto({ item, inLayout }: { item: CatalogItem; inLayout: boolean }) {
  const [broken, setBroken] = useState(false);
  const showPhoto = !!item.image_url && !broken;
  return (
    <div
      className="relative flex h-28 items-end overflow-hidden rounded-xl p-2"
      style={
        showPhoto
          ? { background: "#ffffff" }
          : { background: `linear-gradient(135deg, ${STYLE_COLORS[item.style]}33, ${STYLE_COLORS[item.style]}99)` }
      }
    >
      {showPhoto && (
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={item.image_url!}
          alt={item.name}
          loading="lazy"
          onError={() => setBroken(true)}
          className="absolute inset-0 h-full w-full object-contain p-1"
        />
      )}
      {inLayout && (
        <span className="relative rounded-full bg-accent px-2 py-0.5 text-[11px] font-semibold text-accent-fg">In your layout</span>
      )}
    </div>
  );
}

export default function ItemCarousel({
  items,
  placedIds,
  onToggle,
}: {
  items: CatalogItem[];
  placedIds: Set<string>;
  onToggle?: (item: CatalogItem) => void;
}) {
  if (items.length === 0) {
    return <p className="rounded-2xl border border-dashed border-border p-6 text-sm text-muted">No pieces match these filters.</p>;
  }
  return (
    <div
      className="-mx-4 flex snap-x snap-mandatory gap-3 overflow-x-auto px-4 pb-3"
      role="list"
      aria-label="Furniture pieces for this room"
    >
      {items.map((it) => {
        const inLayout = placedIds.has(it.item_id);
        return (
          <article
            key={it.item_id}
            role="listitem"
            className={`w-52 shrink-0 snap-start rounded-2xl border bg-surface p-3 ${
              inLayout ? "border-accent" : "border-border"
            }`}
          >
            <ItemPhoto item={it} inLayout={inLayout} />
            <h4 className="mt-3 text-sm font-semibold leading-snug">{it.name}</h4>
            <p className="text-xs text-muted">{it.category}</p>
            <div className="mt-2 flex items-center justify-between">
              <span className="text-sm font-semibold">{formatUsd(it.price_usd)}</span>
              <span
                className="rounded-full px-2 py-0.5 text-[11px] font-medium capitalize text-white"
                style={{ background: STYLE_COLORS[it.style] }}
              >
                {it.style}
              </span>
            </div>
            <p className="mt-1 text-[11px] text-muted">
              {it.width_cm} × {it.depth_cm} × {it.height_cm} cm
            </p>
            {onToggle && (
              <button
                type="button"
                onClick={() => onToggle(it)}
                aria-pressed={inLayout}
                className={`mt-3 w-full rounded-full px-3 py-1.5 text-xs font-semibold ${
                  inLayout ? "border border-border hover:bg-background" : "bg-accent text-accent-fg hover:opacity-90"
                }`}
              >
                {inLayout ? "Remove from room" : "Add to room"}
              </button>
            )}
          </article>
        );
      })}
    </div>
  );
}