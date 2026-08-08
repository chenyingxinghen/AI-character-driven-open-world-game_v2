import { type ReactNode } from "react"
import { useGameStore } from "../store/gameStore"
import { cn } from "../lib/utils"

interface GameLayoutProps {
    children: ReactNode
    sidebar: ReactNode
}

export function GameLayout({ children, sidebar }: GameLayoutProps) {
    const { isConnected } = useGameStore()

    return (
        <div className="relative flex flex-1 min-h-0 w-full bg-slate-950 text-slate-100 overflow-hidden font-sans selection:bg-purple-500/30">

            {/* Background Gradient Mesh (Visual Aesthetic) */}
            <div className="absolute inset-0 pointer-events-none opacity-20 bg-[radial-gradient(circle_at_50%_50%,rgba(120,50,255,0.1),transparent_70%)]" />

            {/* Main Content Area (Chat/World) */}
            <main className="flex-1 min-w-0 flex flex-col relative z-10 transition-all duration-300">
                <header className="h-14 shrink-0 border-b border-white/10 flex items-center px-6 justify-between bg-black/20 backdrop-blur-md">
                    <div className="flex items-center gap-2">
                        <span className="font-bold text-lg tracking-tight bg-gradient-to-r from-purple-400 to-blue-400 bg-clip-text text-transparent">
                            AETHER CORE
                        </span>
                        <span className="text-xs px-2 py-0.5 rounded-full bg-white/5 text-white/40 border border-white/5">V2.0</span>
                    </div>
                    <div className="flex items-center gap-4 text-xs">
                        <div className={cn("flex items-center gap-1.5", isConnected ? "text-green-400" : "text-red-400")}>
                            <div className={cn("w-2 h-2 rounded-full", isConnected ? "bg-green-400 animate-pulse" : "bg-red-400")} />
                            {isConnected ? "SYSTEM ONLINE" : "DISCONNECTED"}
                        </div>
                    </div>
                </header>

                <div className="flex-1 overflow-hidden p-6 relative">
                    {children}
                </div>
            </main>

            {/* Right Sidebar (Stats/Info) */}
            <aside className="w-96 shrink-0 border-l border-white/10 bg-black/40 backdrop-blur-xl flex flex-col z-20 shadow-2xl">
                <div className="p-4 flex-1 overflow-y-auto space-y-6">
                    {sidebar}
                </div>
            </aside>
        </div>
    )
}
