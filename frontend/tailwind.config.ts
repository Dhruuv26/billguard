import type { Config } from 'tailwindcss'

// Every value here points at a CSS variable in src/tokens.css, the single design-token file.
const v = (name: string) => `var(--${name})`

export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    colors: {
      transparent: 'transparent',
      current: 'currentColor',
      paper: v('paper'), surface: v('surface'), ink: v('ink'), ink2: v('ink-2'), ink3: v('ink-3'),
      rule: v('rule'), strong: v('rule-strong'),
      accent: v('accent'), onaccent: v('on-accent'), accentsoft: v('accent-soft'),
      high: v('high'), highsoft: v('high-soft'), med: v('med'), medsoft: v('med-soft'),
      low: v('low'), lowsoft: v('low-soft'), mark: v('mark'),
    },
    fontFamily: { display: v('font-display'), ui: v('font-ui'), mono: v('font-mono') },
    fontSize: {
      xs: [v('text-xs'), v('lead-xs')], sm: [v('text-sm'), v('lead-sm')], base: [v('text-base'), v('lead-base')],
      lg: [v('text-lg'), v('lead-lg')], xl: [v('text-xl'), v('lead-xl')], '2xl': [v('text-2xl'), v('lead-2xl')],
      hero: [v('text-hero'), '1'],
    },
    borderRadius: { none: '0', DEFAULT: v('radius'), full: '9999px' },
    extend: {
      maxWidth: { page: v('page') },
      spacing: { s1: v('s-1'), s2: v('s-2'), s3: v('s-3'), s4: v('s-4'), s5: v('s-5'), s6: v('s-6'), s8: v('s-8'), s10: v('s-10') },
    },
  },
  plugins: [],
} satisfies Config
