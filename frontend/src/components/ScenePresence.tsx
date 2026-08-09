import { useEffect, useMemo, useRef, useState } from "react"
import { useGameStore } from "../store/gameStore"
import { gameSocket } from "../services/websocket"
import { Users, MessageCircle } from "lucide-react"

const EMOTION_LABELS: Record<string, { label: string; className: string }> = {
    happiness: { label: "愉悦", className: "text-amber-300 bg-amber-400/10 border-amber-400/20" },
    sadness: { label: "低落", className: "text-sky-300 bg-sky-400/10 border-sky-400/20" },
    anger: { label: "愤怒", className: "text-rose-300 bg-rose-400/10 border-rose-400/20" },
    fear: { label: "不安", className: "text-violet-300 bg-violet-400/10 border-violet-400/20" },
    surprise: { label: "惊讶", className: "text-emerald-300 bg-emerald-400/10 border-emerald-400/20" },
    neutral: { label: "平静", className: "text-white/50 bg-white/5 border-white/10" },
}

function currentTimestamp() {
    return Date.now()
}

function emotionBadge(emotion?: string | null) {
    if (!emotion) return EMOTION_LABELS.neutral
    return EMOTION_LABELS[emotion] || { label: emotion, className: "text-white/50 bg-white/5 border-white/10" }
}

export function ScenePresence() {
    const { worldState, sessionId, isConnected, turnInFlight, setTurnInFlight, resetPipelineSteps, updatePipelineStep, addMessage } = useGameStore()
    const characters = useMemo(() => worldState?.characters || [], [worldState?.characters])
    const canAct = Boolean(sessionId) && isConnected && !turnInFlight

    // Track which ids are newly present so we can flash them briefly.
    const knownIds = useRef<Set<string>>(new Set())
    const [freshIds, setFreshIds] = useState<Set<string>>(new Set())

    useEffect(() => {
        const currentIds = characters.map((c) => c.id)
        const incoming = currentIds.filter((id) => !knownIds.current.has(id))
        knownIds.current = new Set(currentIds)

        if (incoming.length === 0) return
        setFreshIds(new Set(incoming))
        const timer = setTimeout(() => setFreshIds(new Set()), 2600)
        return () => clearTimeout(timer)
    }, [characters])

    const talkTo = (name: string) => {
        if (!canAct || !sessionId) return
        const input = `和 ${name} 交谈`
        setTurnInFlight(true)
        resetPipelineSteps()
        updatePipelineStep("intent", "processing", "Sending dialogue action")
        addMessage({
            id: crypto.randomUUID(),
            role: "player",
            content: input,
            timestamp: currentTimestamp(),
        })
        gameSocket.send("player_input", { sessionId, input })
    }

    return (
        <div className="bg-white/5 rounded-xl p-4 border border-white/10 space-y-3">
            <h3 className="text-[10px] uppercase tracking-[0.2em] text-white/40 font-bold flex justify-between items-center">
                <span>在场角色</span>
                <span className="flex items-center gap-1.5 text-white/30">
                    <Users size={10} />
                    {characters.length}
                </span>
            </h3>

            {characters.length === 0 ? (
                <div className="text-[11px] text-white/25 italic py-3 text-center">
                    此处暂无其他人
                </div>
            ) : (
                <ul className="space-y-2">
                    {characters.map((character) => {
                        const badge = emotionBadge(character.dominant_emotion)
                        const isFresh = freshIds.has(character.id)
                        return (
                            <li
                                key={character.id}
                                className={`rounded-lg border p-2.5 transition-all duration-700 ${isFresh
                                    ? "border-purple-400/40 bg-purple-400/10 shadow-[0_0_16px_rgba(168,85,247,0.18)]"
                                    : "border-white/5 bg-black/30"
                                    }`}
                            >
                                <div className="flex items-center justify-between gap-2">
                                    <div className="min-w-0">
                                        <div className="flex items-center gap-2">
                                            <span className="text-[13px] font-semibold text-white/90 truncate">
                                                {character.name}
                                            </span>
                                            {isFresh && (
                                                <span className="text-[8px] uppercase tracking-wider text-purple-200 shrink-0">
                                                    刚到
                                                </span>
                                            )}
                                        </div>
                                        <span
                                            className={`inline-block mt-1 px-1.5 py-0.5 rounded border text-[9px] ${badge.className}`}
                                        >
                                            {badge.label}
                                        </span>
                                    </div>
                                    <button
                                        type="button"
                                        onClick={() => talkTo(character.name)}
                                        disabled={!canAct}
                                        title={`和 ${character.name} 交谈`}
                                        className="shrink-0 p-1.5 rounded-md border border-white/10 text-white/40 hover:text-blue-200 hover:border-blue-300/30 hover:bg-blue-400/10 disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
                                    >
                                        <MessageCircle size={12} />
                                    </button>
                                </div>
                                {character.last_action && (
                                    <div className="mt-1.5 text-[10px] text-white/35 leading-snug line-clamp-2">
                                        {character.last_action}
                                    </div>
                                )}
                            </li>
                        )
                    })}
                </ul>
            )}
        </div>
    )
}
