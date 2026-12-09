/**
 * The PetirPulse mark: a power trace with a strike cutting through it.
 *
 * Drawn as inline SVG so it needs no asset, scales cleanly, and inherits the
 * theme colours. The bolt is the only place `--flash` is used outside the hero.
 */
export default function BrandMark({ size = 28 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      aria-hidden="true"
      className="shrink-0"
    >
      <defs>
        <linearGradient id="pp-mark-bg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#7c8cff" />
          <stop offset="1" stopColor="#38bdf8" />
        </linearGradient>
      </defs>
      <rect width="32" height="32" rx="9" fill="url(#pp-mark-bg)" />
      <path
        d="M4 18h6l2-5 3 9 2-6h11"
        fill="none"
        stroke="#05070d"
        strokeOpacity="0.55"
        strokeWidth="2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path d="M18 4l-6 13h5l-3 11 8-15h-5l3-9z" fill="#eef1ff" />
    </svg>
  );
}
