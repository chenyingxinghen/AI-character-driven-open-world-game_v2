import { useRef, useEffect, useState } from "react"
import { useGameStore } from "../store/gameStore"
import { gameSocket } from "../services/websocket"
import { cn } from "../lib/utils"
import { Send, User, Bot, Sparkles, BookOpen } from "lucide-react"

export function ChatInterface() {
    const { messages, sessionId, isConnected, sessionRecaps } = useGameStore()
    const [input, setInput] = useState("")
    const [showRecapPreview, setShowRecapPreview] = useState(false)
    const scrollRef = useRef<HTMLDivElement>(null)

    useEffect(() => {
        if (scrollRef.current) {
            scrollRef.current.scrollTop = scrollRef.current.scrollHeight
        }
    }, [messages])

    const handleSend = () => {
        if (!input.trim() || !isConnected) return

        // Optimistic UI update
        useGameStore.getState().addMessage({
            id: crypto.randomUUID(),
            role: 'player',
            content: input,
            timestamp: Date.now()
        })

        gameSocket.send('player_input', {
            sessionId: sessionId,
            input: input
        })

        setInput("")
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

                {messages.map((msg) => (
                    <div
                        key={msg.id}
                        className={cn(
                            "flex gap-3 max-w-[80%]",
                            msg.role === 'player' ? "ml-auto flex-row-reverse" : "mr-auto"
                        )}
                    >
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

                        <div className={cn(
                            "p-3 rounded-2xl text-sm leading-relaxed",
                            msg.role === 'player' ? "bg-purple-600/20 border border-purple-500/30 text-purple-100 rounded-tr-sm" :
                                msg.role === 'system' ? "bg-white/5 border border-white/5 text-gray-300 italic" :
                                    "bg-blue-600/20 border border-blue-500/30 text-blue-100 rounded-tl-sm"
                        )}>
                            {msg.sender && msg.role !== 'player' && (
                                <div className="text-xs font-bold mb-1 opacity-50 uppercase tracking-wider">{msg.sender}</div>
                            )}
                            {msg.content}
                        </div>
                    </div>
                ))}
            </div>

            {/* Action Chips */}
            <div className="px-4 py-2 flex gap-2 overflow-x-auto no-scrollbar">
                {[
                    { label: "询问周围环境", type: "interaction" },
                    { label: "尝试沟通", type: "dialogue" },
                    { label: "观察细节", type: "interaction" },
                    { label: "准备离开", type: "movement" }
                ].map((action, i) => (
                    <button
                        key={i}
                        onClick={() => {
                            setInput(action.label);
                        }}
                        className={cn(
                            "whitespace-nowrap px-3 py-1 rounded-full text-[10px] font-bold uppercase tracking-wider border transition-all",
                            action.type === 'dialogue' ? "border-purple-500/30 text-purple-300 hover:bg-purple-500/10" :
                                action.type === 'movement' ? "border-blue-500/30 text-blue-300 hover:bg-blue-500/10" :
                                    "border-amber-500/30 text-amber-300 hover:bg-amber-500/10"
                        )}
                    >
                        {action.label}
                    </button>
                ))}
            </div>

            {/* Input Area */}
            <div className="p-4 bg-black/40 border-t border-white/10">
                <div className="relative">
                    <input
                        type="text"
                        value={input}
                        onChange={(e) => setInput(e.target.value)}
                        onKeyDown={handleKeyDown}
                        placeholder={isConnected ? "说出你的想法..." : "连接中..."}
                        disabled={!isConnected}
                        className="w-full bg-white/5 border border-white/10 rounded-xl pl-4 pr-12 py-3 text-sm focus:outline-none focus:ring-1 focus:ring-purple-500/50 focus:border-purple-500/50 transition-all placeholder:text-white/20"
                    />
                    <button
                        onClick={handleSend}
                        disabled={!input.trim() || !isConnected}
                        className="absolute right-2 top-1/2 -translate-y-1/2 p-1.5 text-purple-400 hover:text-purple-300 disabled:opacity-30 transition-colors"
                    >
                        <Send size={18} />
                    </button>
                </div>
            </div>

        </div>
    )
}
