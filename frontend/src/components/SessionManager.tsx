import { useState } from "react"
import { gameSocket } from "../services/websocket"
import { useGameStore } from "../store/gameStore"
import { Play, Sparkles, Map, Globe, Cpu, User, History, Plus, Trash2, Loader2 } from "lucide-react"

export function SessionManager() {
    const { user, userSessions, isConnected, sessionRequestInFlight, setSessionRequestInFlight } = useGameStore()
    const [view, setView] = useState<'login' | 'dashboard' | 'create'>(user ? 'dashboard' : 'login')
    const [username, setUsername] = useState(user?.username || "")
    const [pendingSessionId, setPendingSessionId] = useState<string | null>(null)
    const [settings, setSettings] = useState({
        sessionName: "幽光密林之行",
        worldDescription: "",
        inspiration: "",
        setting: "fantasy",
        gameMode: "guided_free",
        complexity: "moderate",
        locale: "zh"
    })

    const handleLogin = () => {
        if (!username.trim() || !isConnected) return
        if (gameSocket.send('login', { username })) {
            setView('dashboard')
        }
    }

    const handleStart = () => {
        if (!settings.sessionName.trim() || sessionRequestInFlight) return
        setPendingSessionId(null)
        if (gameSocket.send('create_session', { ...settings, userId: user?.id || 'guest_id' })) {
            setSessionRequestInFlight(true)
        }
    }


    const loadSession = (id: string) => {
        if (sessionRequestInFlight) return
        setPendingSessionId(id)
        if (gameSocket.send('load_session', { sessionId: id })) {
            setSessionRequestInFlight(true)
        }
    }

    const deleteSession = (id: string, sessionName: string) => {
        if (sessionRequestInFlight) return
        if (confirm(`确定要删除会话 "${sessionName}" 吗？此操作不可撤销。`)) {
            setPendingSessionId(id)
            if (gameSocket.send('delete_session', { 
                sessionId: id, 
                userId: user?.id || 'guest_id' 
            })) {
                setSessionRequestInFlight(true)
            }
        }
    }

    if (!user || view === 'login') {
        return (
            <div className="h-full w-full flex items-center justify-center p-6 bg-[radial-gradient(circle_at_50%_50%,rgba(120,50,255,0.05),transparent_70%)]">
                <div className="w-full max-w-md p-10 rounded-3xl bg-black/40 backdrop-blur-2xl border border-white/10 space-y-8 shadow-2xl relative">
                    <div className="text-center space-y-3">
                        <h1 className="text-4xl font-black tracking-tight bg-gradient-to-br from-white via-purple-300 to-blue-500 bg-clip-text text-transparent uppercase">
                            Aether Nexus
                        </h1>
                        <p className="text-white/40 text-xs font-bold uppercase tracking-[0.2em]">Identify Thyself</p>
                    </div>

                    <div className="space-y-6">
                        <div className="space-y-2">
                            <label className="text-[10px] uppercase tracking-widest text-white/30 font-bold ml-1">Adventurer ID</label>
                            <div className="relative">
                                <User className="absolute left-4 top-1/2 -translate-y-1/2 text-white/20" size={18} />
                                <input
                                    type="text"
                                    value={username}
                                    onChange={(e) => setUsername(e.target.value)}
                                    className="w-full bg-white/5 border border-white/10 rounded-xl pl-12 pr-4 py-4 focus:outline-none focus:ring-2 focus:ring-purple-500/30 transition-all text-white placeholder:text-white/10"
                                    placeholder="Enter your name..."
                                />
                            </div>
                        </div>

                        <button
                            onClick={handleLogin}
                            disabled={!username.trim() || !isConnected}
                            className="w-full py-4 bg-gradient-to-r from-purple-600 to-blue-600 hover:from-purple-500 hover:to-blue-500 disabled:opacity-30 text-white rounded-xl font-bold transition-all flex items-center justify-center gap-3 group shadow-xl shadow-purple-500/20"
                        >
                            <span className="tracking-widest">CONNECT TO CORE</span>
                            <Play size={18} className="fill-current group-hover:translate-x-1 transition-transform" />
                        </button>
                    </div>
                </div>
            </div>
        )
    }

    if (view === 'dashboard') {
        return (
            <div className="h-full w-full flex items-center justify-center p-6 bg-[radial-gradient(circle_at_50%_50%,rgba(120,50,255,0.05),transparent_70%)]">
                <div className="w-full max-w-2xl p-10 rounded-3xl bg-black/40 backdrop-blur-2xl border border-white/10 space-y-10 shadow-2xl relative">
                    <div className="flex justify-between items-end">
                        <div className="space-y-1">
                            <h2 className="text-2xl font-black text-white uppercase tracking-tight">Welcome, {user.username}</h2>
                            <p className="text-white/30 text-[10px] uppercase font-bold tracking-widest">Select your destination or forge a new path</p>
                        </div>
                        <button
                            onClick={() => setView('create')}
                            disabled={sessionRequestInFlight}
                            className="bg-white/10 hover:bg-white/20 p-3 rounded-xl transition-all border border-white/10 flex items-center gap-2 group disabled:opacity-40 disabled:cursor-not-allowed"
                        >
                            <Plus size={18} className="text-purple-400 group-hover:scale-110 transition-transform" />
                            <span className="text-[10px] font-bold uppercase tracking-widest">New Journey</span>
                        </button>
                    </div>

                    <div className="grid grid-cols-1 gap-4 max-h-[400px] overflow-y-auto pr-2 custom-scrollbar">
                        {userSessions.length === 0 ? (
                            <div className="p-12 text-center border-2 border-dashed border-white/5 rounded-2xl space-y-4">
                                <History size={40} className="mx-auto text-white/5" />
                                <p className="text-white/20 text-xs italic">在以太中未找到现有记录。</p>
                            </div>
                        ) : (
                            userSessions.map((session) => (
                                <div 
                                    key={session.id}
                                    className="w-full p-5 rounded-2xl bg-white/5 border border-white/5 hover:border-purple-500/30 hover:bg-white/10 transition-all flex justify-between items-center group"
                                >
                                    <button
                                        onClick={() => loadSession(session.id)}
                                        disabled={sessionRequestInFlight}
                                        className="flex-1 text-left flex justify-between items-center disabled:cursor-wait"
                                    >
                                        <div>
                                            <div className="font-bold text-white group-hover:text-purple-300 transition-colors uppercase tracking-tight">{session.session_name}</div>
                                            <div className="text-[10px] text-white/30 mt-1 uppercase font-bold tracking-widest">{formatSessionDate(session.last_activity)} • {session.game_mode}</div>
                                        </div>
                                        <div className="p-3 rounded-lg bg-black/40 opacity-0 group-hover:opacity-100 transition-all translate-x-4 group-hover:translate-x-0 mr-2">
                                            {sessionRequestInFlight && pendingSessionId === session.id ? (
                                                <Loader2 size={14} className="text-purple-300 animate-spin" />
                                            ) : (
                                                <Play size={14} className="text-purple-400" />
                                            )}
                                        </div>
                                    </button>
                                    <button
                                        onClick={(e) => {
                                            e.stopPropagation();
                                            deleteSession(session.id, session.session_name || "未命名会话");
                                        }}
                                        disabled={sessionRequestInFlight}
                                        className="p-3 rounded-lg bg-red-500/10 border border-red-500/20 hover:bg-red-500/20 hover:border-red-500/40 transition-all opacity-0 group-hover:opacity-100 translate-x-4 group-hover:translate-x-0 flex items-center gap-2 disabled:cursor-not-allowed disabled:opacity-30"
                                        title="删除会话"
                                    >
                                        <Trash2 size={14} className="text-red-400" />
                                    </button>
                                </div>
                            ))
                        )}
                    </div>
                </div>
            </div>
        )
    }

    return (
        <div className="h-full w-full flex items-center justify-center p-6 bg-[radial-gradient(circle_at_50%_50%,rgba(120,50,255,0.05),transparent_70%)]">
            <div className="w-full max-w-2xl p-10 rounded-3xl bg-black/40 backdrop-blur-2xl border border-white/10 space-y-8 shadow-2xl relative overflow-hidden">
                <div className="absolute top-0 right-0 p-4 opacity-10">
                    <Sparkles size={120} className="text-purple-500" />
                </div>

                <div className="flex items-center gap-4 mb-2">
                    <button
                        onClick={() => setView('dashboard')}
                        disabled={sessionRequestInFlight}
                        className="text-white/40 hover:text-white transition-colors uppercase text-[10px] font-black tracking-[0.2em] border border-white/10 px-3 py-1.5 rounded-lg flex items-center gap-2 disabled:opacity-40 disabled:cursor-not-allowed"
                    >
                        <History size={12} /> 返回记录
                    </button>
                    <div className="h-px flex-1 bg-white/10" />
                </div>

                <div className="text-center space-y-3 relative">
                    <h1 className="text-4xl font-black tracking-tight bg-gradient-to-br from-white via-purple-300 to-blue-500 bg-clip-text text-transparent uppercase">
                        Forge New Reality
                    </h1>
                    <p className="text-white/40 text-[10px] font-medium uppercase tracking-[0.3em]">Configure Manifestation Parameters</p>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-8 relative">
                    {/* Left Column: Basic Info */}
                    <div className="space-y-5">
                        <div className="space-y-2">
                            <label className="text-[10px] uppercase tracking-widest text-white/30 font-bold flex items-center gap-2">
                                <Map size={14} className="text-purple-400" /> World Identity
                            </label>
                            <input
                                type="text"
                                value={settings.sessionName}
                                onChange={(e) => setSettings({ ...settings, sessionName: e.target.value })}
                                disabled={sessionRequestInFlight}
                                className="w-full bg-white/5 border border-white/10 rounded-xl px-4 py-3 focus:outline-none focus:ring-2 focus:ring-purple-500/30 transition-all text-white placeholder:text-white/10"
                                placeholder="e.g. The Lost City"
                            />
                        </div>

                        <div className="space-y-2">
                            <label className="text-[10px] uppercase tracking-widest text-white/30 font-bold flex items-center gap-2">
                                <Sparkles size={14} className="text-blue-400" /> Intent & Inspiration
                            </label>
                            <textarea
                                value={settings.inspiration}
                                onChange={(e) => setSettings({ ...settings, inspiration: e.target.value })}
                                disabled={sessionRequestInFlight}
                                className="w-full h-24 bg-white/5 border border-white/10 rounded-xl px-4 py-3 focus:outline-none focus:ring-2 focus:ring-blue-500/30 transition-all text-white resize-none text-xs placeholder:text-white/10 leading-relaxed"
                                placeholder="Key themes, mood, or specific elements..."
                            />
                        </div>

                        <div className="space-y-2">
                            <label className="text-[10px] uppercase tracking-widest text-white/30 font-bold flex items-center gap-2">
                                <Globe size={14} className="text-green-400" /> Translation Core
                            </label>
                            <select
                                value={settings.locale}
                                onChange={(e) => setSettings({ ...settings, locale: e.target.value })}
                                disabled={sessionRequestInFlight}
                                className="w-full bg-white/5 border border-white/10 rounded-xl px-4 py-3 focus:outline-none focus:ring-2 focus:ring-green-500/30 transition-all text-white appearance-none cursor-pointer text-xs"
                            >
                                <option value="zh" className="bg-slate-900">Chinese (Simplified)</option>
                                <option value="en" className="bg-slate-900">English</option>
                            </select>
                        </div>
                    </div>

                    {/* Right Column: Game Parameters */}
                    <div className="space-y-5">
                        <div className="space-y-2">
                            <label className="text-[10px] uppercase tracking-widest text-white/30 font-bold flex items-center gap-2">
                                <Cpu size={14} className="text-pink-400" /> Reality Template
                            </label>
                            <select
                                value={settings.setting}
                                onChange={(e) => setSettings({ ...settings, setting: e.target.value })}
                                disabled={sessionRequestInFlight}
                                className="w-full bg-white/5 border border-white/10 rounded-xl px-4 py-3 focus:outline-none focus:ring-2 focus:ring-pink-500/30 transition-all text-white appearance-none cursor-pointer text-xs"
                            >
                                <option value="fantasy" className="bg-slate-900">High Fantasy</option>
                                <option value="sci-fi" className="bg-slate-900">Cyberpunk / Sci-Fi</option>
                                <option value="modern" className="bg-slate-900">Modern Urban</option>
                                <option value="medieval" className="bg-slate-900">Low Medieval</option>
                            </select>
                        </div>

                        <div className="space-y-2">
                            <label className="text-[10px] uppercase tracking-widest text-white/30 font-bold">Execution Mode</label>
                            <div className="grid grid-cols-1 gap-2">
                                {[
                                    { id: 'free', label: 'Sandbox', desc: 'Total freedom, player driven' },
                                    { id: 'guided_free', label: 'Hybrid', desc: 'Story hooks with freedom' },
                                    { id: 'script', label: 'Cinematic', desc: 'Directed narrative flow' }
                                ].map((mode) => (
                                    <button
                                        key={mode.id}
                                        onClick={() => setSettings({ ...settings, gameMode: mode.id })}
                                        disabled={sessionRequestInFlight}
                                        className={`text-left p-3 rounded-xl border transition-all disabled:cursor-not-allowed ${settings.gameMode === mode.id
                                            ? 'bg-purple-500/20 border-purple-500/50 text-white'
                                            : 'bg-white/5 border-white/5 text-white/40 hover:bg-white/10'
                                            }`}
                                    >
                                        <div className="text-[11px] font-bold uppercase tracking-tight">{mode.label}</div>
                                        <div className="text-[9px] opacity-40 uppercase tracking-widest font-bold font-mono">{mode.desc}</div>
                                    </button>
                                ))}
                            </div>
                        </div>
                    </div>
                </div>

                <div className="pt-4">
                    <button
                        onClick={handleStart}
                        disabled={!settings.sessionName.trim() || sessionRequestInFlight}
                        aria-busy={sessionRequestInFlight}
                        className="w-full py-5 bg-gradient-to-r from-purple-600 to-blue-600 hover:from-purple-500 hover:to-blue-500 disabled:opacity-30 disabled:cursor-not-allowed text-white rounded-xl font-black tracking-[0.2em] transition-all flex items-center justify-center gap-3 group shadow-xl shadow-purple-500/20 uppercase"
                    >
                        <span>{sessionRequestInFlight ? "正在构建入口" : "Initiate Manifestation"}</span>
                        {sessionRequestInFlight ? (
                            <Loader2 size={20} className="animate-spin" />
                        ) : (
                            <Play size={20} className="fill-current group-hover:translate-x-1 transition-transform" />
                        )}
                    </button>
                </div>
            </div>
        </div>
    )
}

function formatSessionDate(value?: string | null) {
    if (!value) return "未记录"
    return new Date(value).toLocaleDateString()
}
