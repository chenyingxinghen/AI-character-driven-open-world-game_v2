import { useEffect } from 'react'
import { gameSocket } from './services/websocket'
import { useGameStore } from './store/gameStore'
import { GameLayout } from './components/GameLayout'
import { ChatInterface } from './components/ChatInterface'
import { EmotionRadar } from './components/EmotionRadar'
import { SessionManager } from './components/SessionManager'
import { PipelineStatus } from './components/PipelineStatus'
import { WorldMap } from './components/WorldMap'
import { ScenePresence } from './components/ScenePresence'
import { SessionRecap } from './components/SessionRecap'
import { StoryOutline } from './components/StoryOutline'
import { ReplayLedger } from './components/ReplayLedger'
import { SidePanel } from './components/SidePanel'
import { CloudRain, Sun, Moon, MapPin, Clock, Shield, Wifi, User as UserIcon, ScrollText, BookMarked, Activity, History } from 'lucide-react'


function App() {
  const { sessionId, isConnected, worldState, targetCharacter, sessionRecaps } = useGameStore()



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
          <div className="space-y-3">
            {/* Always-visible scene anchor: where am I, when is it */}
            <div className="bg-gradient-to-br from-purple-900/15 to-blue-900/10 rounded-xl p-4 border border-white/10 space-y-3">
              <div className="flex items-start gap-3">
                <div className="w-10 h-10 rounded-lg bg-purple-500/15 border border-white/10 flex items-center justify-center shrink-0">
                  <MapPin className="w-5 h-5 text-purple-300" />
                </div>
                <div className="min-w-0">
                  <div className="font-bold text-white text-base leading-tight truncate">
                    {worldState?.location_name || "未知之地"}
                  </div>
                  <div className="text-[11px] text-white/40 leading-snug line-clamp-2 mt-0.5">
                    {worldState?.location_description || "尚未探明的所在"}
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-3 pt-2 border-t border-white/5 text-[11px]">
                <span className="flex items-center gap-1.5 text-blue-100/80">
                  <Clock className="w-3.5 h-3.5 text-blue-400 shrink-0" />
                  <span className="font-mono">{worldState?.game_time.formatted || "第 1 天 12:00"}</span>
                </span>
                <span className="w-px h-3 bg-white/10" />
                <span className="flex items-center gap-1.5 text-white/70">
                  {worldState?.weather === 'rain' ? <CloudRain className="w-3.5 h-3.5 text-cyan-400 shrink-0" /> :
                    worldState?.game_time.hour && (worldState.game_time.hour > 18 || worldState.game_time.hour < 6) ? <Moon className="w-3.5 h-3.5 text-indigo-400 shrink-0" /> :
                      <Sun className="w-3.5 h-3.5 text-orange-400 shrink-0" />}
                  <span className="capitalize">{worldState?.weather || "晴朗"}</span>
                </span>
              </div>
            </div>

            {/* Live scene: who is here, where can I go */}
            <ScenePresence />
            <WorldMap />

            {/* Focused character, only meaningful after a conversation */}
            {targetCharacter && (
              <SidePanel
                id="focus"
                title="对话对象"
                icon={<UserIcon size={13} />}
                badge={`${targetCharacter.affinity || 0}%`}
                defaultOpen
              >
                <div className="space-y-4">
                  <div className="flex items-center gap-3">
                    <div className="w-12 h-12 rounded-full bg-slate-800 border-2 border-purple-500/30 flex items-center justify-center text-purple-400/50 shrink-0">
                      <UserIcon size={20} />
                    </div>
                    <div className="min-w-0">
                      <div className="text-lg font-bold text-white truncate">
                        {targetCharacter.name || "目标实体"}
                      </div>
                      <div className="flex items-center gap-1.5 mt-0.5">
                        <Shield size={10} className="text-blue-400 shrink-0" />
                        <span className="text-[10px] text-white/40">好感度 {targetCharacter.affinity || 0}%</span>
                      </div>
                    </div>
                  </div>

                  <div className="h-1.5 w-full bg-black/40 rounded-full overflow-hidden border border-white/5">
                    <div
                      className="h-full bg-gradient-to-r from-purple-600 to-blue-500 transition-all duration-1000 ease-out"
                      style={{ width: `${targetCharacter.affinity || 0}%` }}
                    />
                  </div>

                  <EmotionRadar emotions={targetCharacter.emotional_state} />
                </div>
              </SidePanel>
            )}

            {/* Story context: collapsed by default, opened on demand */}
            <SidePanel id="outline" title="故事主线" icon={<ScrollText size={13} />}>
              <StoryOutline embedded />
            </SidePanel>

            <SidePanel id="recap" title="前情提要" icon={<BookMarked size={13} />} badge={sessionRecaps.length || undefined}>
              <SessionRecap embedded />
            </SidePanel>

            {/* Developer diagnostics, closed by default */}
            <SidePanel id="pipeline" title="回合流水线" icon={<Activity size={13} />}>
              <PipelineStatus embedded />
            </SidePanel>

            <SidePanel id="replay" title="回放记录" icon={<History size={13} />}>
              <ReplayLedger embedded />
            </SidePanel>
          </div>
        }
      >
        <ChatInterface />
      </GameLayout>

      {/* Footer Status Bar */}
      <div className="h-8 shrink-0 bg-black/60 border-t border-white/10 px-4 flex items-center justify-between text-[10px] text-white/30 font-medium">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1.5">
            <Wifi size={10} className={isConnected ? "text-green-500/70" : "text-red-500/70"} />
            <span>{isConnected ? "已连接" : "已断开连接"}</span>
          </div>
          {worldState?.region && (
            <>
              <div className="w-px h-3 bg-white/10" />
              <span className="opacity-70">{worldState.region}</span>
            </>
          )}
        </div>
        <span className="opacity-50 font-mono">{sessionId?.slice(0, 8) || "—"}</span>
      </div>
    </div>
  )
}

export default App
