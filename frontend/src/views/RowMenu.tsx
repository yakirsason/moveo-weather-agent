// The "⋯" action menu of a hub row (M12e, D77): a menu button (aria-haspopup="menu") and a menu of actions.
// - Opens on click; focus moves to the first enabled item; ArrowUp/ArrowDown/Home/End move between items.
// - Escape, Tab, an outside click, scrolling or resizing close it; Escape and choosing an item return focus
//   to the button.
// - Rendered in a portal with fixed coordinates, so the table panel's rounded clip never cuts it, and kept
//   inside the viewport: aligned to the button's right edge, opened upwards when there is no room below.
import { useEffect, useId, useLayoutEffect, useRef, useState, type KeyboardEvent } from 'react'
import { createPortal } from 'react-dom'
import { Ellipsis, type LucideIcon } from 'lucide-react'
import { Icon } from '../components/Icon'
import { ICON_BUTTON } from './hubUi'

export type RowMenuItem = {
  label: string
  icon: LucideIcon
  onSelect: () => void
  disabled?: boolean
  danger?: boolean
  /** Why the item is disabled, shown under it. */
  note?: string
}

const MARGIN = 8

export function RowMenu({
  label,
  items,
  disabled,
}: {
  label: string
  items: RowMenuItem[]
  disabled?: boolean
}) {
  const [open, setOpen] = useState(false)
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const menuId = useId()

  const close = (focusTrigger: boolean) => {
    setOpen(false)
    setPos(null)
    if (focusTrigger) trigger.current?.focus()
  }

  const enabledItems = () =>
    [...(menu.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? [])].filter(
      (el) => el.getAttribute('aria-disabled') !== 'true',
    )

  // Place the menu once it has a size: under the button, right-aligned, flipped up if needed.
  useLayoutEffect(() => {
    if (!open || !trigger.current || !menu.current) return
    const t = trigger.current.getBoundingClientRect()
    const m = menu.current.getBoundingClientRect()
    const vw = document.documentElement.clientWidth
    const vh = window.innerHeight
    const left = Math.min(Math.max(MARGIN, t.right - m.width), vw - m.width - MARGIN)
    const below = t.bottom + 4
    const top = below + m.height > vh - MARGIN ? Math.max(MARGIN, t.top - m.height - 4) : below
    setPos({ top, left })
  }, [open])

  useEffect(() => {
    if (!open || !pos) return
    enabledItems()[0]?.focus()
  }, [open, pos])

  useEffect(() => {
    if (!open) return
    const onPointer = (e: PointerEvent) => {
      const target = e.target as Node
      if (menu.current?.contains(target) || trigger.current?.contains(target)) return
      close(false)
    }
    const onMove = () => close(false)
    document.addEventListener('pointerdown', onPointer, true)
    window.addEventListener('resize', onMove)
    window.addEventListener('scroll', onMove, true)
    return () => {
      document.removeEventListener('pointerdown', onPointer, true)
      window.removeEventListener('resize', onMove)
      window.removeEventListener('scroll', onMove, true)
    }
  }, [open])

  function onMenuKey(e: KeyboardEvent<HTMLDivElement>) {
    const list = enabledItems()
    const at = list.indexOf(document.activeElement as HTMLButtonElement)
    const go = (i: number) => list[(i + list.length) % list.length]?.focus()
    if (e.key === 'ArrowDown') go(at + 1)
    else if (e.key === 'ArrowUp') go(at - 1)
    else if (e.key === 'Home') go(0)
    else if (e.key === 'End') go(list.length - 1)
    else if (e.key === 'Escape') close(true)
    else if (e.key === 'Tab') close(true)
    else return
    e.preventDefault()
    e.stopPropagation()
  }

  return (
    <>
      <button
        ref={trigger}
        type="button"
        className={ICON_BUTTON}
        aria-label={label}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        disabled={disabled}
        onClick={() => (open ? close(false) : setOpen(true))}
        onKeyDown={(e) => {
          if ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && !open) {
            e.preventDefault()
            setOpen(true)
          }
        }}
      >
        <Icon icon={Ellipsis} />
      </button>
      {open &&
        createPortal(
          <div
            ref={menu}
            id={menuId}
            role="menu"
            aria-label={label}
            onKeyDown={onMenuKey}
            style={
              pos ? { top: pos.top, left: pos.left } : { top: 0, left: 0, visibility: 'hidden' }
            }
            className="fixed z-50 w-52 rounded-control bg-surface p-1 text-left shadow-pop"
          >
            {items.map((item) => (
              <button
                key={item.label}
                type="button"
                role="menuitem"
                aria-disabled={item.disabled || undefined}
                tabIndex={-1}
                onClick={() => {
                  if (item.disabled) return
                  close(true)
                  item.onSelect()
                }}
                className={`flex w-full items-start gap-2 rounded-[0.5rem] px-2.5 py-1.5 text-left text-body outline-none pointer-coarse:py-2.5 ${
                  item.disabled
                    ? 'cursor-not-allowed text-faint'
                    : item.danger
                      ? 'text-danger hover:bg-danger-soft focus:bg-danger-soft'
                      : 'text-ink hover:bg-subtle focus:bg-subtle'
                }`}
              >
                <Icon icon={item.icon} className="mt-[3px]" />
                <span className="min-w-0">
                  {item.label}
                  {item.note && <span className="block text-caption text-muted">{item.note}</span>}
                </span>
              </button>
            ))}
          </div>,
          document.body,
        )}
    </>
  )
}
