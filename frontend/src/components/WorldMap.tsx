import { useEffect, useRef } from "react"
import { useGameStore } from "../store/gameStore"
import { Map as MapIcon, Compass } from "lucide-react"
import { gameSocket } from "../services/websocket"

export function WorldMap() {
    const { worldState, sessionId, isConnected, pipelineSteps, turnInFlight, setTurnInFlight, resetPipelineSteps, updatePipelineStep, addMessage } = useGameStore()
    const localTravelPending = useRef(false)
    const connections = worldState?.connections || []
    const isProcessingTurn = pipelineSteps.some((step) => step.status === "processing")
    const canTravel = Boolean(sessionId) && isConnected && !turnInFlight && !isProcessingTurn

    useEffect(() => {
        if (!turnInFlight) {
            localTravelPending.current = false
        }
    }, [turnInFlight])

    const travelTo = (connection: string) => {
        if (!canTravel || !sessionId || localTravelPending.current) return

        const input = `前往 ${connection}`
        localTravelPending.current = true
        setTurnInFlight(true)
        resetPipelineSteps()
        updatePipelineStep("intent", "processing", "Sending movement action")
        addMessage({
            id: crypto.randomUUID(),
            role: "player",
            content: input,
            timestamp: currentTimestamp(),
        })
        gameSocket.send("player_input", {
            sessionId,
            input,
        })
    }

    return (
        <div className="bg-white/5 rounded-xl p-4 border border-white/10 space-y-4">
            <h3 className="text-[10px] uppercase tracking-[0.2em] text-white/40 font-bold flex justify-between items-center">
                <span>Aether Mapping</span>
                <Compass size={10} className="text-purple-400" />
            </h3>

            <div className="aspect-square w-full bg-black/40 rounded-lg border border-white/5 relative overflow-hidden group">
                <div className="absolute inset-0 opacity-20 bg-[radial-gradient(circle_at_20%_20%,rgba(255,255,255,0.18)_0_1px,transparent_1px),radial-gradient(circle_at_70%_60%,rgba(168,85,247,0.24)_0_1px,transparent_1px)] bg-[length:28px_28px,42px_42px]" />

                <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2">
                    <div className="w-4 h-4 bg-purple-500 rounded-full shadow-[0_0_15px_rgba(168,85,247,0.5)] animate-pulse" />
                    <div className="absolute top-6 left-1/2 -translate-x-1/2 whitespace-nowrap text-[8px] font-bold text-purple-200">
                        {worldState?.location_name || "Current"}
                    </div>
                </div>

                {connections.slice(0, 4).map((connection, index) => {
                    const positions = [
                        "top-1/4 left-1/4",
                        "bottom-1/3 right-1/4",
                        "top-2/3 left-1/3",
                        "top-1/4 right-1/4"
                    ]

                    return (
                        <button
                            key={connection}
                            type="button"
                            onClick={() => travelTo(connection)}
                            disabled={!canTravel}
                            className={`absolute ${positions[index] || positions[0]} text-left disabled:cursor-not-allowed group/exit`}
                            title={`前往 ${connection}`}
                        >
                            <div className="w-2.5 h-2.5 bg-white/30 rounded-full border border-white/20 group-hover/exit:bg-blue-300 group-hover/exit:shadow-[0_0_12px_rgba(147,197,253,0.6)] transition-all" />
                            <div className="mt-1 max-w-20 whitespace-normal break-words text-[8px] leading-tight text-white/40 group-hover/exit:text-blue-200 transition-colors">
                                {connection}
                            </div>
                        </button>
                    )
                })}

                <div className="absolute bottom-2 right-2 opacity-50">
                    <MapIcon size={12} className="text-white/20" />
                </div>
            </div>

            <div className="space-y-1">
                <div className="text-[10px] text-white/20 italic text-center">
                    {worldState?.region || "本地区域"}的拓扑渲染
                </div>
                <div className="text-[10px] text-white/40 text-center">
                    {connections.length > 0 ? "点击出口可直接移动" : "暂无可用路径数据"}
                </div>
            </div>
        </div>
    )
}

function currentTimestamp() {
    return Date.now()
}
