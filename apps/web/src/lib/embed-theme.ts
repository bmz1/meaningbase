import type { CSSProperties } from 'react'

export type EmbedSurfaceMode = 'inline' | 'drawer' | 'popup'
export type EmbedThemeMode = 'light' | 'dark' | 'system'
export type EmbedRadius = 'none' | 'sm' | 'md' | 'lg' | 'xl'

export interface EmbedAppearanceConfig {
  mode?: EmbedSurfaceMode
  theme?: EmbedThemeMode
  accent?: string
  radius?: EmbedRadius
  title?: string
  welcomeTitle?: string
  welcomeMessage?: string
  placeholder?: string
  logoUrl?: string
  hideSql?: boolean
  hideTrace?: boolean
  hideBranding?: boolean
  expanded?: boolean
  starterQuestions?: ReadonlyArray<string>
}

export interface MeaningbaseInitMessage extends EmbedAppearanceConfig {
  type: 'meaningbase:init'
  token: string
  versionId?: string
}

export interface MeaningbaseTokenMessage {
  type: 'meaningbase:token'
  token: string
}

export interface MeaningbaseConfigMessage extends EmbedAppearanceConfig {
  type: 'meaningbase:config'
  versionId?: string
}

export type MeaningbaseHostMessage =
  | MeaningbaseInitMessage
  | MeaningbaseTokenMessage
  | MeaningbaseConfigMessage

export type MeaningbaseEmbedEvent =
  | { type: 'meaningbase:ready' }
  | { type: 'meaningbase:close' }
  | { type: 'meaningbase:toggle_expand'; expanded: boolean }
  | { type: 'meaningbase:token_expired' }
  | { type: 'meaningbase:answered'; question: string }

const HEX_RE = /^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$/

const RADIUS_VALUES: Record<EmbedRadius, string> = {
  none: '0px',
  sm: '0.375rem',
  md: '0.625rem',
  lg: '0.875rem',
  xl: '1.125rem',
}

/** Validate a CSS hex color strictly to prevent CSS injection from untrusted query params. */
export function sanitizeHexColor(raw: string | undefined | null): string | null {
  if (!raw) return null
  const trimmed = raw.trim()
  const normalized = trimmed.startsWith('#') ? trimmed : `#${trimmed}`
  return HEX_RE.test(normalized) ? normalized : null
}

/** Sanitize logo URL so only http(s) or relative paths are accepted. */
export function sanitizeLogoUrl(raw: string | undefined | null): string | undefined {
  if (!raw) return undefined
  const trimmed = raw.trim()
  if (trimmed.startsWith('/')) return trimmed
  try {
    const parsed = new URL(trimmed)
    if (parsed.protocol === 'https:' || parsed.protocol === 'http:') return parsed.toString()
  } catch {
    return undefined
  }
  return undefined
}

function expandHex(hex: string): [number, number, number] {
  const bare = hex.slice(1)
  if (bare.length === 3) {
    return [
      Number.parseInt(bare[0] + bare[0], 16),
      Number.parseInt(bare[1] + bare[1], 16),
      Number.parseInt(bare[2] + bare[2], 16),
    ]
  }
  return [
    Number.parseInt(bare.slice(0, 2), 16),
    Number.parseInt(bare.slice(2, 4), 16),
    Number.parseInt(bare.slice(4, 6), 16),
  ]
}

/** Pick WCAG-friendly white or near-black foreground text for an arbitrary brand accent hex. */
export function contrastForegroundFor(hex: string): string {
  const [r, g, b] = expandHex(hex).map((channel) => {
    const s = channel / 255
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4
  })
  const luminance = 0.2126 * r + 0.7152 * g + 0.0722 * b
  return luminance > 0.42 ? '#0f172a' : '#ffffff'
}

export function resolveEmbedTheme(mode: EmbedThemeMode | undefined): 'light' | 'dark' {
  if (mode === 'dark') return 'dark'
  if (mode === 'light' || !mode) return 'light'
  if (typeof window !== 'undefined' && window.matchMedia('(prefers-color-scheme: dark)').matches) {
    return 'dark'
  }
  return 'light'
}

/** Compute inline CSS custom properties for white-labeling `/embed`. */
export function buildEmbedThemeStyle(options: {
  resolvedTheme: 'light' | 'dark'
  accent?: string
  radius?: EmbedRadius
}): CSSProperties {
  const vars: Record<string, string> = {}

  if (options.resolvedTheme === 'dark') {
    vars['--background'] = '#0b0d12'
    vars['--foreground'] = '#f4f6fb'
    vars['--card'] = '#131722'
    vars['--card-foreground'] = '#f4f6fb'
    vars['--popover'] = '#161b28'
    vars['--popover-foreground'] = '#f4f6fb'
    vars['--secondary'] = '#1c2233'
    vars['--secondary-foreground'] = '#e2e8f5'
    vars['--muted'] = '#171c29'
    vars['--muted-foreground'] = '#94a3b8'
    vars['--accent'] = '#1e2538'
    vars['--accent-foreground'] = '#f4f6fb'
    vars['--border'] = '#232a3d'
    vars['--input'] = '#2a334a'
    vars['--sidebar'] = '#0f121a'
    vars['--primary'] = '#6366f1'
    vars['--primary-foreground'] = '#ffffff'
    vars['--ring'] = '#818cf8'
    vars['--brand'] = '#6366f1'
    vars['--brand-foreground'] = '#ffffff'
    vars['--chart-1'] = '#818cf8'
    vars['--chart-2'] = '#34d399'
    vars['--chart-3'] = '#fbbf24'
    vars['--chart-4'] = '#fb7185'
    vars['--chart-5'] = '#38bdf8'
    vars['--chart-6'] = '#c084fc'
  } else {
    vars['--background'] = '#ffffff'
    vars['--card'] = '#ffffff'
    vars['--sidebar'] = '#f8fafc'
  }

  const accent = sanitizeHexColor(options.accent)
  if (accent) {
    const fg = contrastForegroundFor(accent)
    vars['--primary'] = accent
    vars['--primary-foreground'] = fg
    vars['--brand'] = accent
    vars['--brand-foreground'] = fg
    vars['--ring'] = accent
    vars['--chart-1'] = accent
  }

  if (options.radius && RADIUS_VALUES[options.radius]) {
    vars['--radius'] = RADIUS_VALUES[options.radius]
  }

  return vars as CSSProperties
}
