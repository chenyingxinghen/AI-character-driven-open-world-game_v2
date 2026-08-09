import { useState } from "react"
import { Activity, Bot, Globe2, History, ListTree, MessageSquare, RefreshCw, UserRound } from "lucide-react"
import { useGameStore } from "../store/gameStore"
import { gameSocket } from "../services/websocket"
import { type GameEventEnvelope, type ReplayTurn } from "../types/game"
import { cn } from "../lib/utils"

type ReplayView = "turns" | "timeline"

export function ReplayLedger({ embedded = false }: { embedded?: boolean }) {
    const {
        sessionId,
        replayTimeline,
        replayTurns,
        replayLoading,
        replayLoadedAt,
        isConnected,
        setReplayLoading,
    } = useGameStore()
    const [view, setView] = useState<ReplayView>("turns")

    const refreshReplay = () => {
        if (!sessionId || !isConnected) return
        setReplayLoading(true)
        const turnsSent = gameSocket.send("request_replay_turns", { sessionId, limit: 80 })
        const timelineSent = gameSocket.send("request_replay_timeline", { sessionId, limit: 120 })
        if (!turnsSent && !timelineSent) {
            setReplayLoading(false)
        }
    }

    const hasReplay = replayTurns.length > 0 || replayTimeline.length > 0

    return (
        <div className={embedded ? "space-y-3" : "bg-white/5 rounded-xl p-4 border border-white/10 space-y-4"}>
            <div className="flex items-center justify-between gap-3">
                {!embedded && (
                    <h3 className="text-[10px] uppercase tracking-[0.2em] text-white/40 font-bold flex items-center gap-2">
                        <History size={14} className="text-cyan-400" />
                        回放记录
                    </h3>
                )}
                {embedded && <span className="text-[10px] text-white/30">共 {replayTurns.length} 回合</span>}
                <button
                    onClick={refreshReplay}
                    disabled={!sessionId || !isConnected || replayLoading}
                    className="h-8 w-8 rounded-lg bg-black/30 border border-white/10 hover:bg-white/10 disabled:opacity-30 transition-all flex items-center justify-center"
                    title="刷新回放"
                >
                    <RefreshCw size={14} className={cn("text-white/60", replayLoading && "animate-spin")} />
                </button>
            </div>

            <div className="grid grid-cols-2 gap-1 bg-black/20 p-1 rounded-lg">
                <ReplayTab
                    active={view === "turns"}
                    icon={<ListTree size={13} />}
                    label={`Turns ${replayTurns.length}`}
                    onClick={() => setView("turns")}
                />
                <ReplayTab
                    active={view === "timeline"}
                    icon={<Activity size={13} />}
                    label={`Events ${replayTimeline.length}`}
                    onClick={() => setView("timeline")}
                />
            </div>

            {!hasReplay ? (
                <div className="p-6 text-center border-2 border-dashed border-white/5 rounded-xl">
                    <History size={30} className="mx-auto text-white/10 mb-3" />
                    <div className="text-white/30 text-xs">暂无回放事件</div>
                </div>
            ) : view === "turns" ? (
                <TurnList turns={replayTurns} />
            ) : (
                <TimelineList events={replayTimeline} />
            )}

            <div className="flex items-center justify-between pt-2 border-t border-white/5 text-[10px] text-white/25 font-mono">
                <span>persisted-events</span>
                <span>{replayLoadedAt ? new Date(replayLoadedAt).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" }) : "--:--"}</span>
            </div>
        </div>
    )
}

function ReplayTab({
    active,
    icon,
    label,
    onClick,
}: {
    active: boolean
    icon: React.ReactNode
    label: string
    onClick: () => void
}) {
    return (
        <button
            onClick={onClick}
            className={cn(
                "h-9 rounded-md text-[10px] font-bold uppercase tracking-wider transition-all flex items-center justify-center gap-2",
                active ? "bg-cyan-500/15 text-cyan-200 border border-cyan-500/30" : "text-white/35 hover:text-white/70"
            )}
        >
            {icon}
            <span>{label}</span>
        </button>
    )
}

function TurnList({ turns }: { turns: ReplayTurn[] }) {
    if (turns.length === 0) {
        return <EmptyLine label="No grouped turns" />
    }

    return (
        <div className="space-y-3 max-h-96 overflow-y-auto pr-1 custom-scrollbar">
            {turns.slice().reverse().map((turn) => (
                <div key={turn.turn_index} className="rounded-lg bg-black/20 border border-white/5 p-3 space-y-3">
                    <div className="flex items-center justify-between">
                        <div className="flex items-center gap-2">
                            <div className="h-6 w-6 rounded-md bg-cyan-500/10 border border-cyan-500/20 text-cyan-200 flex items-center justify-center text-[10px] font-bold">
                                {turn.turn_index}
                            </div>
                            <div className="text-[10px] uppercase tracking-wider text-white/40 font-bold">
                                {turn.game_action_result?.action || turn.intent?.intent || "unknown"}
                            </div>
                        </div>
                        <div className="text-[9px] text-white/25 font-mono">
                            {formatTime(turn.completed_at || turn.started_at)}
                        </div>
                    </div>

                    {turn.player_event && <EventLine event={turn.player_event} compact />}
                    {turn.response_event && <EventLine event={turn.response_event} compact />}
                    {turn.world_events.slice(0, 2).map((event) => (
                        <EventLine key={event.id || `${event.event_type}-${event.summary}`} event={event} compact />
                    ))}

                    {(turn.game_mode_plan?.mode || turn.mode_update?.mode) && (
                        <div className="flex items-center gap-2 text-[10px] text-white/35 pt-1 border-t border-white/5">
                            <span className="uppercase tracking-wider">mode</span>
                            <span className="px-1.5 py-0.5 rounded bg-white/5 text-white/55">
                                {turn.mode_update?.mode || turn.game_mode_plan?.mode}
                            </span>
                        </div>
                    )}
                </div>
            ))}
        </div>
    )
}

function TimelineList({ events }: { events: GameEventEnvelope[] }) {
    if (events.length === 0) {
        return <EmptyLine label="No timeline events" />
    }

    return (
        <div className="space-y-2 max-h-96 overflow-y-auto pr-1 custom-scrollbar">
            {events.slice().reverse().map((event) => (
                <EventLine key={event.id || `${event.event_type}-${event.summary}`} event={event} />
            ))}
        </div>
    )
}

function EventLine({ event, compact = false }: { event: GameEventEnvelope; compact?: boolean }) {
    const icon = eventIcon(event.event_type)
    return (
        <div className={cn("rounded-lg border border-white/5 bg-white/[0.03]", compact ? "p-2" : "p-3")}>
            <div className="flex items-start gap-2">
                <div className="mt-0.5 shrink-0 text-white/35">{icon}</div>
                <div className="min-w-0 flex-1">
                    <div className="flex items-center justify-between gap-2">
                        <div className="text-[9px] uppercase tracking-wider text-white/30 font-bold">
                            {eventLabel(event.event_type)} · {event.source}
                        </div>
                        {!compact && (
                            <div className="text-[9px] text-white/20 font-mono shrink-0">
                                {formatTime(event.created_at)}
                            </div>
                        )}
                    </div>
                    <div className={cn("text-white/70 leading-snug break-words", compact ? "text-[11px]" : "text-xs mt-1")}>
                        {event.summary}
                    </div>
                </div>
            </div>
        </div>
    )
}

function EmptyLine({ label }: { label: string }) {
    return (
        <div className="p-4 text-center border border-dashed border-white/5 rounded-lg text-white/25 text-xs">
            {label}
        </div>
    )
}

function eventIcon(eventType: string) {
    if (eventType === "player_action") return <UserRound size={13} className="text-blue-300" />
    if (eventType === "npc_action") return <Bot size={13} className="text-purple-300" />
    if (eventType === "world_event") return <Globe2 size={13} className="text-emerald-300" />
    return <MessageSquare size={13} className="text-white/40" />
}

function eventLabel(eventType: string) {
    if (eventType === "player_action") return "player"
    if (eventType === "npc_action") return "agent"
    if (eventType === "world_event") return "world"
    return eventType
}

function formatTime(value?: string | null) {
    if (!value) return "--:--"
    const date = new Date(value)
    if (Number.isNaN(date.getTime())) return "--:--"
    return date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })
}
