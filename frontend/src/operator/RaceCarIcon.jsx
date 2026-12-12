/** Side-profile car icon for pace race tracks (light/dark, small size). */
export default function RaceCarIcon({ color }) {
  return (
    <svg className="op-race-car" viewBox="0 0 48 20" width="40" height="18" aria-hidden="true">
      <path
        fill={color}
        d="M5 11.5h2.4l1.2-2 3.2-.55 1.6-2.1h5.4l1.1 1.85h6l.95 2.1h2.35l1.15 1.5v2.25H37.5l-.75-1.35H11.6l-.7 1.35H8.7v-1.5L5 11.5z"
      />
      <path
        fill={color}
        opacity="0.92"
        d="M8.8 10.4l.9-.7h4.4l.7 1.1H9.6zm20.8-.55h4l.55 1.1h-3.3l-1.25-1.1zm-12.6.25h7.2l.55 1.1h-6.1l-1.65-1.1z"
      />
      <rect x="5" y="12.8" width="33" height="1.1" rx="0.4" fill={color} opacity="0.35" />
      <circle cx="13.2" cy="14.8" r="2.55" fill="var(--op-race-wheel, #0f172a)" />
      <circle cx="34.2" cy="14.8" r="2.55" fill="var(--op-race-wheel, #0f172a)" />
      <circle cx="13.2" cy="14.8" r="1.05" fill="color-mix(in srgb, #fff 40%, transparent)" />
      <circle cx="34.2" cy="14.8" r="1.05" fill="color-mix(in srgb, #fff 40%, transparent)" />
      <path fill={color} d="M38.5 9.2h3.2l1.8 2.1v1.2h-2.4l-.9-1.4-1.7-1.9z" opacity="0.9" />
    </svg>
  )
}