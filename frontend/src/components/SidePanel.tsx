import { type ReactNode } from "react"
import { ChevronDown } from "lucide-react"
import { cn } from "../lib/utils"
import { useGameStore } from "../store/gameStore"

interface SidePanelProps {
    /** Stable key used to remember the open/closed state across reloads. */
    id: string
    title: string
    icon?: ReactNode
    /** Short status shown on the collapsed header, e.g. a count. */
    badge?: ReactNode
    /** Panels default to closed; scene-critical ones opt into open. */
    defaultOpen?: boolean
    children: ReactNode
}

export function SidePanel({ id, title, icon, badge, defaultOpen = false, children }: SidePanelProps) {
    const collapsedPanels = useGameStore((state) => state.collapsedPanels)
    const togglePanel = useGameStore((state) => state.togglePanel)

    const stored = collapsedPanels[id]
    const isOpen = stored === undefined ? defaultOpen : !stored

    return (
        <section className="bg-white/5 rounded-xl border border-white/10 overflow-hidden">
            <button
                type="button"
                onClick={() => togglePanel(id, defaultOpen)}
                aria-expanded={isOpen}
                className="w-full flex items-center gap-2 px-4 py-3 text-left hover:bg-white/5 transition-colors"
            >
                {icon && <span className="shrink-0 text-white/40">{icon}</span>}
                <span className="text-[11px] uppercase tracking-[0.16em] text-white/50 font-bold flex-1 min-w-0 truncate">
                    {title}
                </span>
                {badge !== undefined && badge !== null && (
                    <span className="text-[10px] text-white/30 shrink-0 tabular-nums">{badge}</span>
                )}
                <ChevronDown
                    size={14}
                    className={cn(
                        "shrink-0 text-white/30 transition-transform duration-200",
                        isOpen ? "rotate-0" : "-rotate-90"
                    )}
                />
            </button>

            {isOpen && <div className="px-4 pb-4">{children}</div>}
        </section>
    )
}
