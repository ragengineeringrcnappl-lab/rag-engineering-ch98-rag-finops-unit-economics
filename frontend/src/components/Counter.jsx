import React, { useEffect, useRef, useState } from "react";

// Animates a number from 0 to value. Decimal strings are parsed; format is applied on each frame.
export default function Counter({ value, decimals = 0, prefix = "", suffix = "", duration = 900 }) {
  const target = Number(value) || 0;
  const [shown, setShown] = useState(0);
  const frame = useRef(0);
  useEffect(() => {
    const start = performance.now();
    const from = 0;
    const tick = (now) => {
      const t = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - t, 3);
      setShown(from + (target - from) * eased);
      if (t < 1) frame.current = requestAnimationFrame(tick);
    };
    frame.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame.current);
  }, [target, duration]);
  return <span>{prefix}{shown.toLocaleString(undefined, { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}{suffix}</span>;
}
