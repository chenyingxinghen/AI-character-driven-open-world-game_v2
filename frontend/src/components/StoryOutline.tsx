import { useState } from "react"
import { useGameStore } from "../store/gameStore"
import { BookOpen, ChevronDown, ChevronRight, CheckCircle, Circle, Target, Users, MapPin } from "lucide-react"
import { cn } from "../lib/utils"

// 提取可复用的卡片组件
const Card = ({ children, className = "" }: { children: React.ReactNode; className?: string }) => (
  <div className={cn("bg-black/20 rounded-lg p-3 border border-white/5", className)}>
    {children}
  </div>
)

// 提取标签组件
const Tag = ({ children }: { children: React.ReactNode }) => (
  <span className="text-xs px-2 py-1 bg-white/10 rounded-full text-white/70">
    {children}
  </span>
)

// 提取列表项组件
const ListItem = ({ children }: { children: React.ReactNode }) => (
  <li className="flex items-start gap-2">
    <div className="w-1.5 h-1.5 rounded-full bg-purple-500 mt-1.5 flex-shrink-0" />
    <span className="text-xs text-white/70">{children}</span>
  </li>
)

export function StoryOutline({ embedded = false }: { embedded?: boolean }) {
  const { storyOutline } = useGameStore()
  const [expandedAct, setExpandedAct] = useState<string | null>(null)
  const [activeTab, setActiveTab] = useState<'overview' | 'acts' | 'beats'>('overview')

  if (!storyOutline) {
    return (
      <div className={embedded ? "" : "bg-white/5 rounded-xl p-4 border border-white/10"}>
        {!embedded && (
          <h3 className="text-[10px] uppercase tracking-[0.2em] text-white/40 font-bold mb-4 flex items-center gap-2">
            <BookOpen size={14} className="text-purple-400" /> 故事主线
          </h3>
        )}
        <div className="py-4 text-center text-white/25 text-[11px] italic">
          故事主线尚未生成
        </div>
      </div>
    )
  }

  const toggleAct = (actId: string) => {
    setExpandedAct(expandedAct === actId ? null : actId)
  }

  const getBeatIcon = (beatType: string) => {
    switch (beatType) {
      case 'major': return <Target size={14} className="text-yellow-400" />
      case 'climax': return <Target size={14} className="text-red-400" />
      case 'resolution': return <CheckCircle size={14} className="text-green-400" />
      default: return <Circle size={14} className="text-blue-400" />
    }
  }

  const getBeatColor = (beatType: string) => {
    const colors = {
      major: 'border-yellow-500/30 bg-yellow-500/10',
      climax: 'border-red-500/30 bg-red-500/10',
      resolution: 'border-green-500/30 bg-green-500/10',
      minor: 'border-blue-500/30 bg-blue-500/10'
    }
    return colors[beatType as keyof typeof colors] || colors.minor
  }

  const tabClassNames = {
    overview: "text-purple-300 bg-purple-900/30 border-b-2 border-purple-500",
    acts: "text-blue-300 bg-blue-900/30 border-b-2 border-blue-500",
    beats: "text-green-300 bg-green-900/30 border-b-2 border-green-500",
  }

  // 渲染概览标签页
  const renderOverview = () => (
    <div className="space-y-3">
      <Card>
        <h4 className="text-xs font-bold text-white/60 mb-2 uppercase tracking-wider">主题</h4>
        <p className="text-sm text-white/80">{storyOutline.theme}</p>
      </Card>
      
      <Card>
        <h4 className="text-xs font-bold text-white/60 mb-2 uppercase tracking-wider">设定</h4>
        <p className="text-sm text-white/80">{storyOutline.setting}</p>
      </Card>
      
      <Card>
        <h4 className="text-xs font-bold text-white/60 mb-2 uppercase tracking-wider">主要冲突</h4>
        <p className="text-sm text-white/80">{storyOutline.mainConflict}</p>
      </Card>
      
      <Card>
        <h4 className="text-xs font-bold text-white/60 mb-2 uppercase tracking-wider flex items-center gap-2">
          <Users size={12} /> 关键角色
        </h4>
        <div className="flex flex-wrap gap-2">
          {storyOutline.keyCharacters.map((char, idx) => (
            <Tag key={idx}>{char}</Tag>
          ))}
        </div>
      </Card>
    </div>
  )

  // 渲染幕次标签页
  const renderActs = () => (
    <div className="space-y-2">
      {storyOutline.acts.map((act, index) => (
        <div 
          key={act.id}
          className={cn(
            "rounded-lg border transition-all",
            expandedAct === act.id 
              ? "bg-white/10 border-white/20" 
              : "bg-black/20 border-white/5 hover:bg-white/5"
          )}
        >
          <button
            onClick={() => toggleAct(act.id)}
            className="w-full p-3 text-left flex items-center justify-between"
          >
            <div className="flex items-center gap-3">
              <div className={cn(
                "w-6 h-6 rounded-full flex items-center justify-center text-[10px] font-bold",
                index + 1 === storyOutline.currentAct
                  ? "bg-purple-500 text-white"
                  : "bg-white/10 text-white/40"
              )}>
                {index + 1}
              </div>
              <div>
                <div className="font-bold text-white text-sm">{act.title}</div>
                <div className="text-xs text-white/50">{act.description}</div>
              </div>
            </div>
            {expandedAct === act.id ? (
              <ChevronDown size={16} className="text-white/40" />
            ) : (
              <ChevronRight size={16} className="text-white/40" />
            )}
          </button>
          
          {expandedAct === act.id && (
            <div className="px-3 pb-3 border-t border-white/5 bg-black/10">
              <div className="mt-3 space-y-3">
                <div>
                  <h5 className="text-xs font-bold text-white/60 mb-2 uppercase tracking-wider">目标</h5>
                  <ul className="space-y-1">
                    {act.objectives.map((obj, idx) => (
                      <ListItem key={idx}>{obj}</ListItem>
                    ))}
                  </ul>
                </div>
                
                <div>
                  <h5 className="text-xs font-bold text-white/60 mb-2 uppercase tracking-wider flex items-center gap-1">
                    <MapPin size={12} /> 关键场景
                  </h5>
                  <div className="flex flex-wrap gap-1">
                    {act.keyScenes.map((scene, idx) => (
                      <span 
                        key={idx}
                        className="text-xs px-2 py-1 bg-white/10 rounded text-white/60"
                      >
                        {scene}
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      ))}
    </div>
  )

  // 渲染节拍标签页
  const renderBeats = () => (
    <div className="space-y-2">
      {storyOutline.storyBeats.length > 0 ? (
        storyOutline.storyBeats.map((beat) => (
          <div 
            key={beat.id}
            className={cn(
              "p-3 rounded-lg border transition-all",
              getBeatColor(beat.beatType),
              beat.isCompleted ? "opacity-60" : ""
            )}
          >
            <div className="flex items-start gap-3">
              {getBeatIcon(beat.beatType)}
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2 mb-1">
                  <span className={cn(
                    "text-xs font-bold uppercase tracking-wider",
                    beat.isCompleted ? "text-white/40" : "text-white/70"
                  )}>
                    {beat.beatType}
                  </span>
                  {beat.isCompleted && <CheckCircle size={12} className="text-green-400" />}
                </div>
                <h4 className={cn(
                  "font-bold text-white mb-1",
                  beat.isCompleted ? "line-through text-white/50" : ""
                )}>
                  {beat.title}
                </h4>
                <p className={cn(
                  "text-xs text-white/70",
                  beat.isCompleted ? "line-through" : ""
                )}>
                  {beat.description}
                </p>
                {beat.triggeredAt && (
                  <div className="text-[10px] text-white/40 mt-2">
                    触发于: {new Date(beat.triggeredAt).toLocaleString('zh-CN')}
                  </div>
                )}
              </div>
            </div>
            
            {beat.completionConditions.length > 0 && (
              <div className="mt-3 pt-3 border-t border-white/10">
                <h5 className="text-xs font-bold text-white/60 mb-2">完成条件</h5>
                <ul className="space-y-1">
                  {beat.completionConditions.map((condition, idx) => (
                    <li key={idx} className="flex items-start gap-2">
                      <div className="w-1.5 h-1.5 rounded-full bg-white/30 mt-1.5 flex-shrink-0" />
                      <span className="text-xs text-white/60">{condition}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        ))
      ) : (
        <div className="p-6 text-center border-2 border-dashed border-white/5 rounded-xl">
          <Target size={32} className="mx-auto text-white/10 mb-3" />
          <p className="text-white/30 text-xs">暂无剧情节拍</p>
        </div>
      )}
    </div>
  )

  const tabContent = {
    overview: renderOverview(),
    acts: renderActs(),
    beats: renderBeats()
  }

  return (
    <div className={embedded ? "" : "bg-white/5 rounded-xl p-4 border border-white/10"}>
      <div className="flex items-center justify-between mb-4">
        {!embedded && (
          <h3 className="text-[10px] uppercase tracking-[0.2em] text-white/40 font-bold flex items-center gap-2">
            <BookOpen size={14} className="text-purple-400" /> 故事主线
          </h3>
        )}
        <div className="text-[9px] px-2 py-1 rounded-full bg-purple-500/20 text-purple-300 font-bold tracking-wider">
          第 {storyOutline.currentAct} 幕
        </div>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 mb-4 bg-black/20 p-1 rounded-lg">
        {(['overview', 'acts', 'beats'] as const).map((tab) => (
          <button
            key={tab}
            onClick={() => setActiveTab(tab)}
            className={cn(
              "flex-1 py-2 text-[10px] font-bold uppercase tracking-wider transition-all border-b-2 border-transparent",
              activeTab === tab
                ? tabClassNames[tab]
                : "text-white/40 hover:text-white/60"
            )}
          >
            {tab === 'overview' ? '概览' : tab === 'acts' ? '幕次' : '节拍'}
          </button>
        ))}
      </div>

      {/* Tab Content */}
      <div className="min-h-[200px]">
        {tabContent[activeTab]}
      </div>
    </div>
  )
}
