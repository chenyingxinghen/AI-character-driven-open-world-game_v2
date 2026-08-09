import { useRef, useEffect, useState } from "react"
import { useGameStore } from "../store/gameStore"
import { gameSocket } from "../services/websocket"
import { cn } from "../lib/utils"
import { Send, User, Bot, Sparkles, BookOpen, MapPin } from "lucide-react"
import type { FollowupAction } from "../types/game"
import { DEFAULT_FOLLOWUP_ACTIONS, getFollowupIcon, getFollowupStyle, getFollowupText } from "../constants/followupActions"

export function ChatInterface() {
    const { messages, sessionId, isConnected, sessionRecaps, pipelineSteps, turnInFlight, setTurnInFlight, resetPipelineSteps, updatePipelineStep } = useGameStore()
    const [input, setInput] = useState("")
    const [showRecapPreview, setShowRecapPreview] = useState(false)
    const scrollRef = useRef<HTMLDivElement>(null)
    const isProcessingTurn = pipelineSteps.some((step) => step.status === "processing")
    const canSendInput = Boolean(sessionId) && isConnected && !turnInFlight && !isProcessingTurn
    const latestFollowups = [...messages]
        .reverse()
        .find((msg) => msg.role !== "player" && msg.metadata?.followupActions?.length)
        ?.metadata?.followupActions as FollowupAction[] | undefined
    const actionChips = (latestFollowups?.length ? latestFollowups : DEFAULT_FOLLOWUP_ACTIONS).slice(0, 4)

    useEffect(() => {
        if (scrollRef.current) {
            scrollRef.current.scrollTop = scrollRef.current.scrollHeight
        }
    }, [messages])

    const sendPlayerInput = (text: string) => {
        const trimmed = text.trim()
        const currentState = useGameStore.getState()
        const activeSessionId = currentState.sessionId
        const hasProcessingTurn = currentState.pipelineSteps.some((step) => step.status === "processing")
        if (
            !trimmed ||
            !activeSessionId ||
            !currentState.isConnected ||
            currentState.turnInFlight ||
            hasProcessingTurn
        ) return

        setTurnInFlight(true)

        resetPipelineSteps()
        updatePipelineStep('intent', 'processing', 'Sending player action')

        // Optimistic UI update
        useGameStore.getState().addMessage({
            id: crypto.randomUUID(),
            role: 'player',
            content: trimmed,
            timestamp: currentTimestamp()
        })

        gameSocket.send('player_input', {
            sessionId: activeSessionId,
            input: trimmed
        })

        setInput("")
    }

    const handleSend = () => {
        sendPlayerInput(input)
    }

    const handleKeyDown = (e: React.KeyboardEvent) => {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault()
            handleSend()
        }
    }

    return (
        <div className="flex flex-col h-full bg-black/20 backdrop-blur-sm rounded-xl border border-white/10 overflow-hidden">
            {/* Recap Preview - 显示最新的前情提要 */}
            {sessionRecaps.length > 0 && (
                <div className="px-4 pt-3 border-b border-white/10 bg-gradient-to-r from-purple-900/10 to-blue-900/10">
                    <button
                        onClick={() => setShowRecapPreview(!showRecapPreview)}
                        className="flex items-center gap-2 w-full text-left p-2 rounded-lg hover:bg-white/5 transition-colors"
                    >
                        <BookOpen className="w-4 h-4 text-purple-400" />
                        <span className="text-xs font-bold uppercase tracking-wider text-purple-300">前情提要</span>
                        <span className="text-xs text-white/50 ml-auto">
                            {sessionRecaps[0].title}
                        </span>
                    </button>

                    {showRecapPreview && (
                        <div className="pb-3 pl-2 pr-4 -mt-1">
                            <div className="text-xs text-white/70 leading-relaxed bg-black/30 p-3 rounded-lg border border-white/10">
                                <div className="font-medium text-white/90 mb-1">{sessionRecaps[0].title}</div>
                                <div className="text-white/80">{sessionRecaps[0].summary}</div>
                                <div className="flex items-center gap-2 mt-2 text-white/40 text-xs">
                                    <span>{sessionRecaps[0].keyEvents.length}个关键事件</span>
                                    <span>•</span>
                                    <span>{new Date(sessionRecaps[0].createdAt).toLocaleDateString('zh-CN')}</span>
                                </div>
                            </div>
                        </div>
                    )}
                </div>
            )}

            {/* Messages Area */}
            <div
                ref={scrollRef}
                className="flex-1 overflow-y-auto p-4 space-y-4 scroll-smooth"
            >
                {messages.length === 0 && (
                    <div className="h-full flex flex-col items-center justify-center text-white/20 space-y-2">
                        <Sparkles className="w-8 h-8 opacity-50" />
                        <p className="text-sm font-light">故事从低语开始...</p>
                    </div>
                )}

                {messages.map((msg) => {
                    const systemKind = msg.role === 'system' ? String(msg.metadata?.kind || '') : ''
                    const isPresence = systemKind === 'presence_arrived' || systemKind === 'presence_left'

                    if (systemKind === 'scene_change') {
                        return (
                            <div key={msg.id} className="flex items-center gap-3 py-2">
                                <div className="h-px flex-1 bg-gradient-to-r from-transparent to-purple-400/25" />
                                <div className="flex items-center gap-2 text-[11px] text-purple-200/70 shrink-0">
                                    <MapPin size={11} />
                                    <span className="font-medium">{msg.content}</span>
                                    {msg.metadata?.gameTime && (
                                        <span className="text-white/25 font-mono">{msg.metadata.gameTime}</span>
                                    )}
                                </div>
                                <div className="h-px flex-1 bg-gradient-to-l from-transparent to-purple-400/25" />
                            </div>
                        )
                    }

                    return (
                    <div
                        key={msg.id}
                        className={cn(
                            "flex gap-3",
                            isPresence ? "max-w-full" : "max-w-[80%]",
                            msg.role === 'player' ? "ml-auto flex-row-reverse" : "mr-auto"
                        )}
                    >
                        {isPresence ? null : (
                        <div className={cn(
                            "w-8 h-8 rounded-full flex items-center justify-center shrink-0 border border-white/10",
                            msg.role === 'player' ? "bg-purple-900/50 text-purple-200" :
                                msg.role === 'system' ? "bg-gray-800/50 text-gray-400" :
                                    "bg-blue-900/50 text-blue-200"
                        )}>
                            {msg.role === 'player' ? <User size={14} /> :
                                msg.role === 'system' ? <Sparkles size={14} /> :
                                    <Bot size={14} />}
                        </div>
                        )}

                        <div className={cn(
                            "text-sm leading-relaxed",
                            isPresence
                                ? "w-full text-center text-[11px] text-white/30 py-0.5 tracking-wide"
                                : "p-3 rounded-2xl",
                            !isPresence && (
                                msg.role === 'player' ? "bg-purple-600/20 border border-purple-500/30 text-purple-100 rounded-tr-sm" :
                                    msg.role === 'system' ? "bg-white/5 border-l-2 border-purple-400/30 text-gray-300 italic" :
                                        "bg-blue-600/20 border border-blue-500/30 text-blue-100 rounded-tl-sm"
                            )
                        )}>
                            {msg.sender && msg.role !== 'player' && (
                                <div className="text-xs font-bold mb-1 opacity-50 uppercase tracking-wider">{msg.sender}</div>
                            )}
                            {isPresence ? `— ${msg.content} —` : msg.content}
                        </div>
                    </div>
                    )
                })}

                {/* Inline thinking indicator, so waiting is visible without the sidebar */}
                {(turnInFlight || isProcessingTurn) && (
                    <div className="flex gap-3 mr-auto max-w-[80%]">
                        <div className="w-8 h-8 rounded-full flex items-center justify-center shrink-0 border border-white/10 bg-blue-900/50 text-blue-200">
                            <Bot size={14} />
                        </div>
                        <div className="p-3 rounded-2xl rounded-tl-sm bg-blue-600/10 border border-blue-500/20 flex items-center gap-1.5">
                            <span className="w-1.5 h-1.5 rounded-full bg-blue-300/70 animate-bounce [animation-delay:-0.3s]" />
                            <span className="w-1.5 h-1.5 rounded-full bg-blue-300/70 animate-bounce [animation-delay:-0.15s]" />
                            <span className="w-1.5 h-1.5 rounded-full bg-blue-300/70 animate-bounce" />
                        </div>
                    </div>
                )}
            </div>

            {/* Action Chips */}
            <div className="px-4 py-2 flex gap-2 overflow-x-auto no-scrollbar">
                {actionChips.map((action, i) => {
                    const label = getFollowupText(action)
                    const Icon = getFollowupIcon(action)
                    return (
                        <button
                            key={i}
                            onClick={() => sendPlayerInput(label)}
                            disabled={!canSendInput}
                            className={cn(
                                "h-8 whitespace-nowrap px-3 rounded-full text-[10px] font-bold uppercase tracking-wider border transition-all inline-flex items-center gap-1.5 shrink-0 disabled:cursor-not-allowed disabled:opacity-40",
                                getFollowupStyle(action)
                            )}
                            title={label}
                        >
                            <Icon size={12} />
                            {label}
                        </button>
                    )
                })}
            </div>

            {/* Input Area */}
            <div className="p-4 bg-black/40 border-t border-white/10">
                <div className="relative">
                    <input
                        type="text"
                        value={input}
                        onChange={(e) => setInput(e.target.value)}
                        onKeyDown={handleKeyDown}
                        placeholder={!isConnected ? "连接中..." : sessionId ? "说出你的想法..." : "先创建或加载一个会话"}
                        aria-label={sessionId ? "输入玩家行动" : "请先创建或加载会话"}
                        disabled={!canSendInput}
                        className="w-full bg-white/5 border border-white/10 rounded-xl pl-4 pr-12 py-3 text-sm focus:outline-none focus:ring-1 focus:ring-purple-500/50 focus:border-purple-500/50 transition-all placeholder:text-white/20"
                    />
                    <button
                        onClick={handleSend}
                        disabled={!input.trim() || !canSendInput}
                        className="absolute right-2 top-1/2 -translate-y-1/2 p-1.5 text-purple-400 hover:text-purple-300 disabled:opacity-30 transition-colors"
                    >
                        <Send size={18} />
                    </button>
                </div>
            </div>

        </div>
    )
}

function currentTimestamp() {
    return Date.now()
}
