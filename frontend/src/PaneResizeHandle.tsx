import { useRef } from "react";

const MIN = 30;
const MAX = 69;

export function PaneResizeHandle({ value, onChange }: { value: number; onChange: (value: number) => void }) {
  const drag = useRef<{ x: number; width: number; value: number } | null>(null);
  function resize(next: number) { onChange(Math.min(MAX, Math.max(MIN, next))); }

  return (
    <div role="separator" tabIndex={0} aria-label="Resize source and preview" aria-orientation="vertical"
      aria-valuemin={MIN} aria-valuemax={MAX} aria-valuenow={Math.round(value)} className="pane-resize-handle"
      onPointerDown={(event) => {
        if (event.button !== 0) return;
        const { previousElementSibling, nextElementSibling } = event.currentTarget;
        if (!previousElementSibling || !nextElementSibling) return;
        const width = previousElementSibling.getBoundingClientRect().width + nextElementSibling.getBoundingClientRect().width;
        if (width <= 0) return;
        drag.current = { x: event.clientX, value, width };
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {
        if (drag.current) resize(drag.current.value + (event.clientX - drag.current.x) * 100 / drag.current.width);
      }}
      onLostPointerCapture={() => { drag.current = null; }}
      onKeyDown={(event) => {
        const delta = { ArrowLeft: -4, ArrowRight: 4, Home: MIN - value, End: MAX - value }[event.key];
        if (delta === undefined) return;
        event.preventDefault();
        resize(value + delta);
      }}
    />
  );
}
