import type { LucideIcon } from 'lucide-react'

// One way to draw an icon (M12, D74): lucide-react glyphs at the token sizes (index.css "Icons") with one
// 1.5 px stroke at every size (absolute, so 14 px icons are not thinner than 16 px ones). Icons are decorative: the control that holds one keeps a visible or accessible text label, so
// every icon is hidden from assistive technology.

type Props = {
  icon: LucideIcon
  /** 16 px (navigation, primary actions) or 14 px (small buttons, trace rows). */
  size?: 14 | 16
  className?: string
}

export function Icon({ icon: Glyph, size = 16, className }: Props) {
  return (
    <Glyph
      size={size}
      strokeWidth={1.5}
      absoluteStrokeWidth
      aria-hidden="true"
      focusable="false"
      className={`shrink-0 ${className ?? ''}`}
    />
  )
}
