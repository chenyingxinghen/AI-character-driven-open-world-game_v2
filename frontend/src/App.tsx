import { useEffect } from 'react'
import { gameSocket } from './services/websocket'
import { useGameStore } from './store/gameStore'
import { GameLayout } from './components/GameLayout'
import { ChatInterface } from './components/ChatInterface'
import { EmotionRadar } from './components/EmotionRadar'
import { SessionManager } from './components/SessionManager'
import { PipelineStatus } from './components/PipelineStatus'
import { WorldMap } from './components/WorldMap'
import { SessionRecap } from './components/SessionRecap'
import { StoryOutline } from './components/StoryOutline'
import { ReplayLedger } from './components/ReplayLedger'
import { CloudRain, Sun, Moon, MapPin, Clock, Shield, Wifi, User as UserIcon } from 'lucide-react'


function App() {
  const { sessionId, isConnected, worldState, targetCharacter } = useGameStore()



  useEffect(() => {
    gameSocket.connect()
    return () => {
      gameSocket.disconnect()
    }
  }, [])

  if (!isConnected) {
    return (
      <div className="h-screen w-full bg-slate-950 flex flex-col items-center justify-center text-white/50 space-y-4">
        <div className="w-16 h-16 border-4 border-purple-500/30 border-t-purple-500 rounded-full animate-spin" />
        <div className="animate-pulse tracking-[0.3em] font-light text-sm uppercase">正在连接以太核心...</div>
      </div>
    )
  }

  if (!sessionId) {
    return (
      <div className="h-screen w-full bg-slate-950 text-slate-100 overflow-hidden relative">
        <div className="absolute inset-0 pointer-events-none opacity-20 bg-[radial-gradient(circle_at_50%_50%,rgba(120,50,255,0.1),transparent_70%)]" />
        <SessionManager />
      </div>
    )
  }


  return (
    <div className="h-screen min-h-0 flex flex-col bg-slate-950 text-slate-100">
      <GameLayout
        sidebar={
          <div className="space-y-6">
            {/* World Info */}
            <div className="bg-white/5 rounded-xl p-4 border border-white/10 space-y-3">
              <h3 className="text-[10px] uppercase tracking-[0.2em] text-white/40 font-bold mb-4">Location Synchronizer</h3>

              <div className="flex items-start gap-4">
                <div className="w-12 h-12 rounded-lg bg-gradient-to-br from-purple-500/20 to-blue-500/20 border border-white/10 flex items-center justify-center shrink-0">
                  <MapPin className="w-6 h-6 text-purple-400" />
                </div>
                <div>
                  <div className="font-bold text-white text-lg leading-tight mb-1">
                    {worldState?.location_name || "Unknown Location"}
                  </div>
                  <div className="text-[11px] text-white/40 leading-relaxed italic">
                    {worldState?.location_description || "A mysterious place..."}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2 pt-4 border-t border-white/5">
                <div className="flex items-center gap-2 p-2 bg-black/40 rounded-lg border border-white/5">
                  <Clock className="w-3.5 h-3.5 text-blue-400" />
                  <div className="text-[10px]">
                    <div className="text-white/20 uppercase font-bold">Time</div>
                    <div className="font-mono text-blue-100">{worldState?.game_time.formatted || "Day 1, 12:00"}</div>
                  </div>
                </div>
                <div className="flex items-center gap-2 p-2 bg-black/40 rounded-lg border border-white/5">
                  {worldState?.weather === 'rain' ? <CloudRain className="w-3.5 h-3.5 text-cyan-400" /> :
                    worldState?.game_time.hour && (worldState.game_time.hour > 18 || worldState.game_time.hour < 6) ? <Moon className="w-3.5 h-3.5 text-indigo-400" /> :
                      <Sun className="w-3.5 h-3.5 text-orange-400" />}
                  <div className="text-[10px]">
                    <div className="text-white/20 uppercase font-bold">Weather</div>
                    <div className="font-mono text-white/90 capitalize">{worldState?.weather || "晴朗"}</div>
                  </div>
                </div>
              </div>
            </div>

            {/* Pipeline Status */}
            <PipelineStatus />
            <SessionRecap />
            <StoryOutline />
            <ReplayLedger />

            {/* World Map */}
            <WorldMap />

            {/* Character Info */}

            {targetCharacter ? (
              <div className="space-y-4 animate-in slide-in-from-right-4 fade-in duration-500">
                <h3 className="text-[10px] uppercase tracking-[0.2em] text-white/40 font-bold">Current Focus</h3>

                <div className="bg-gradient-to-br from-purple-900/10 to-blue-900/10 rounded-xl p-5 border border-white/10 space-y-5">
                  <div className="flex items-center gap-4">
                    <div className="w-14 h-14 rounded-full bg-slate-800 border-2 border-purple-500/30 overflow-hidden shrink-0">
                      <div className="w-full h-full flex items-center justify-center text-purple-400/50">
                        <UserIcon size={24} />
                      </div>
                    </div>
                    <div>
                      <div className="text-xl font-black bg-clip-text text-transparent bg-gradient-to-r from-white to-white/60">
                        {targetCharacter.name || "目标实体"}
                      </div>
                      <div className="flex items-center gap-2 mt-1">
                        <Shield size={10} className="text-blue-400" />
                        <span className="text-[10px] text-white/30 uppercase tracking-widest font-bold">Trust Index: {targetCharacter.affinity || 0}%</span>
                      </div>
                    </div>
                  </div>

                  <div className="space-y-2">
                    <div className="flex justify-between text-[10px] font-bold uppercase tracking-wider text-white/40">
                      <span>Affinity</span>
                      <span>{targetCharacter.affinity || 0}%</span>
                    </div>
                    <div className="h-1.5 w-full bg-black/40 rounded-full overflow-hidden border border-white/5">
                      <div
                        className="h-full bg-gradient-to-r from-purple-600 to-blue-500 transition-all duration-1000 ease-out"
                        style={{ width: `${targetCharacter.affinity || 0}%` }}
                      />
                    </div>
                  </div>

                  <EmotionRadar emotions={targetCharacter.emotional_state} />
                </div>
              </div>
            ) : (
              <div className="p-10 text-center border-2 border-dashed border-white/5 rounded-2xl text-white/20 text-xs italic">
                正在扫描附近的意识...
              </div>
            )}
          </div>
        }
      >
        <ChatInterface />
      </GameLayout>

      {/* Footer Status Bar */}
      <div className="h-8 shrink-0 bg-black/60 border-t border-white/10 px-4 flex items-center justify-between text-[10px] text-white/30 font-medium">
        <div className="flex items-center gap-4">
          <div className="flex items-center gap-1.5">
            <div className={cn("w-1.5 h-1.5 rounded-full shadow-[0_0_8px]", isConnected ? "bg-green-500 shadow-green-500/50" : "bg-red-500 shadow-red-500/50")} />
            <span className="uppercase tracking-widest">{isConnected ? "系统核心在线" : "已断开连接"}</span>
          </div>
          <div className="w-px h-3 bg-white/10" />
          <div className="flex items-center gap-1.5">
            <Wifi size={10} />
            <span className="opacity-60 uppercase tracking-widest">Protocol: WebSocket Core v2.1</span>
          </div>
        </div>
        <div className="flex items-center gap-4">
          <span className="uppercase tracking-widest">Session: {sessionId?.slice(0, 8) || "NO_ACTIVE_SESSION"}</span>
          <div className="w-px h-3 bg-white/10" />
          <span className="opacity-60 uppercase tracking-widest">© 2026 AETHER NEXUS LABORATORY</span>
        </div>
      </div>
    </div>
  )
}

function cn(...classes: Array<string | false | null | undefined>) {
  return classes.filter(Boolean).join(' ')
}

export default App
