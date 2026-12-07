import { cn } from '~/lib/utils'

export function LogoMark({ className }: { className?: string }) {
  return (
    <svg
      viewBox="0 0 32 32"
      className={cn('h-8 w-8 shrink-0', className)}
      aria-hidden="true"
      focusable="false"
    >
      <rect width="32" height="32" rx="8" fill="var(--brand)" />
      <path
        d="M8 25.5H24"
        stroke="white"
        strokeOpacity="0.35"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <path
        d="M8 21L13 11L19 18L24 9.5"
        fill="none"
        stroke="white"
        strokeWidth="1.8"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <circle cx="8" cy="21" r="2.4" fill="white" />
      <circle cx="13" cy="11" r="2.4" fill="white" />
      <circle cx="19" cy="18" r="2.4" fill="var(--highlight)" />
      <circle cx="24" cy="9.5" r="2.4" fill="white" />
    </svg>
  )
}
