import { useState } from 'react';
import { useGameStore } from '../store/gameStore';
import { BookOpen, Clock, Users, MapPin, ChevronDown, ChevronUp, Sparkles } from 'lucide-react';
import { cn } from '../lib/utils';
import { type CharacterDevelopment, type SessionRecap as SessionRecapData, type SessionSummary } from '../types/game';

export function SessionRecap({ embedded = false }: { embedded?: boolean }) {
    const { sessionRecaps, sessionSummary } = useGameStore();
    const [expandedRecapId, setExpandedRecapId] = useState<string | null>(null);
    const [activeTab, setActiveTab] = useState<'recaps' | 'summary'>('recaps');

    if (sessionRecaps.length === 0 && !sessionSummary) {
        return (
            <div className={cn("text-center", embedded ? "py-4" : "bg-white/5 rounded-xl p-6 border border-white/10")}>
                <p className="text-white/30 text-[11px] italic">暂无前情提要</p>
                <p className="text-white/20 text-[10px] mt-1">游戏进行一段时间后将自动生成</p>
            </div>
        );
    }

    return (
        <div className={cn(
            "overflow-hidden",
            embedded
                ? "rounded-lg border border-white/5"
                : "bg-gradient-to-b from-slate-900/50 to-slate-950/50 rounded-xl border border-white/10"
        )}>
            {/* Header Tabs */}
            <div className="flex border-b border-white/10">
                <button
                    onClick={() => setActiveTab('recaps')}
                    className={cn(
                        "flex-1 px-4 py-3 text-sm font-bold uppercase tracking-wider transition-all",
                        activeTab === 'recaps'
                            ? "text-purple-300 bg-purple-900/20 border-b-2 border-purple-500"
                            : "text-white/40 hover:text-white/60 hover:bg-white/5"
                    )}
                >
                    <div className="flex items-center justify-center gap-2">
                        <BookOpen size={16} />
                        <span>前情提要</span>
                        {sessionRecaps.length > 0 && (
                            <span className="bg-purple-500/20 text-purple-300 text-xs px-2 py-0.5 rounded-full">
                                {sessionRecaps.length}
                            </span>
                        )}
                    </div>
                </button>
                <button
                    onClick={() => setActiveTab('summary')}
                    className={cn(
                        "flex-1 px-4 py-3 text-sm font-bold uppercase tracking-wider transition-all",
                        activeTab === 'summary'
                            ? "text-blue-300 bg-blue-900/20 border-b-2 border-blue-500"
                            : "text-white/40 hover:text-white/60 hover:bg-white/5"
                    )}
                >
                    <div className="flex items-center justify-center gap-2">
                        <Sparkles size={16} />
                        <span>会话概览</span>
                    </div>
                </button>
            </div>

            {/* Content */}
            <div className="p-4 max-h-96 overflow-y-auto">
                {activeTab === 'recaps' ? (
                    <RecapList 
                        recaps={sessionRecaps} 
                        expandedId={expandedRecapId}
                        onToggleExpand={setExpandedRecapId}
                    />
                ) : (
                    <SummaryView summary={sessionSummary} />
                )}
            </div>
        </div>
    );
}

function RecapList({ 
    recaps, 
    expandedId, 
    onToggleExpand 
}: { 
    recaps: SessionRecapData[];
    expandedId: string | null; 
    onToggleExpand: (id: string | null) => void; 
}) {
    if (recaps.length === 0) {
        return (
            <div className="text-center py-8">
                <BookOpen className="w-12 h-12 text-white/20 mx-auto mb-3" />
                <p className="text-white/40">暂无前情提要记录</p>
                <p className="text-white/20 text-sm mt-1">继续游戏以生成更多内容</p>
            </div>
        );
    }

    return (
        <div className="space-y-4">
            {recaps.map((recap) => (
                <RecapCard 
                    key={recap.id}
                    recap={recap}
                    isExpanded={expandedId === recap.id}
                    onToggle={() => onToggleExpand(expandedId === recap.id ? null : recap.id)}
                />
            ))}
        </div>
    );
}

function RecapCard({ 
    recap, 
    isExpanded, 
    onToggle 
}: { 
    recap: SessionRecapData;
    isExpanded: boolean; 
    onToggle: () => void; 
}) {
    const formatDate = (dateString: string) => {
        return new Date(dateString).toLocaleDateString('zh-CN', {
            month: 'short',
            day: 'numeric',
            hour: '2-digit',
            minute: '2-digit'
        });
    };

    return (
        <div className="bg-white/5 rounded-lg border border-white/10 overflow-hidden transition-all hover:border-white/20">
            {/* Header */}
            <button
                onClick={onToggle}
                className="w-full p-4 text-left flex items-center justify-between hover:bg-white/5 transition-colors"
            >
                <div className="flex-1 min-w-0">
                    <h3 className="font-bold text-white truncate">{recap.title}</h3>
                    <div className="flex items-center gap-4 mt-1 text-xs text-white/40">
                        <div className="flex items-center gap-1">
                            <Clock size={12} />
                            <span>{formatDate(recap.startTime)}</span>
                        </div>
                        <div className="flex items-center gap-1">
                            <BookOpen size={12} />
                            <span>{recap.keyEvents.length}个关键事件</span>
                        </div>
                    </div>
                </div>
                <div className="ml-2">
                    {isExpanded ? (
                        <ChevronUp className="text-white/40" size={20} />
                    ) : (
                        <ChevronDown className="text-white/40" size={20} />
                    )}
                </div>
            </button>

            {/* Expanded Content */}
            {isExpanded && (
                <div className="px-4 pb-4 border-t border-white/10 bg-black/20">
                    {/* Summary */}
                    <div className="mb-4">
                        <h4 className="text-sm font-bold text-white/60 mb-2 uppercase tracking-wider">概述</h4>
                        <p className="text-sm text-white/80 leading-relaxed">{recap.summary}</p>
                    </div>

                    {/* Key Events */}
                    {recap.keyEvents.length > 0 && (
                        <div className="mb-4">
                            <h4 className="text-sm font-bold text-white/60 mb-2 uppercase tracking-wider">关键事件</h4>
                            <ul className="space-y-2">
                                {recap.keyEvents.map((event: string, idx: number) => (
                                    <li key={idx} className="flex items-start gap-2">
                                        <div className="w-1.5 h-1.5 rounded-full bg-purple-500 mt-2 flex-shrink-0" />
                                        <span className="text-sm text-white/70">{event}</span>
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}

                    {/* Character Developments */}
                    {recap.characterDevelopments.length > 0 && (
                        <div>
                            <h4 className="text-sm font-bold text-white/60 mb-2 uppercase tracking-wider">角色发展</h4>
                            <div className="space-y-2">
                                {recap.characterDevelopments.map((dev: CharacterDevelopment, idx: number) => (
                                    <div key={idx} className="text-sm bg-white/5 rounded p-2">
                                        <div className="font-medium text-white/90">{dev.characterId}</div>
                                        <div className="text-white/60 text-xs mt-1">{dev.developmentNote}</div>
                                    </div>
                                ))}
                            </div>
                        </div>
                    )}
                </div>
            )}
        </div>
    );
}

function SummaryView({ summary }: { summary: SessionSummary | null }) {
    if (!summary) {
        return (
            <div className="text-center py-8">
                <Sparkles className="w-12 h-12 text-white/20 mx-auto mb-3" />
                <p className="text-white/40">暂无会话概览</p>
                <p className="text-white/20 text-sm mt-1">游戏进行中将自动统计</p>
            </div>
        );
    }

    return (
        <div className="space-y-5">
            {/* Stats Grid */}
            <div className="grid grid-cols-2 gap-3">
                <StatCard 
                    icon={<BookOpen size={16} />} 
                    label="总事件" 
                    value={summary.totalEvents} 
                    color="purple" 
                />
                <StatCard 
                    icon={<Users size={16} />} 
                    label="交互次数" 
                    value={summary.totalInteractions} 
                    color="blue" 
                />
                <StatCard 
                    icon={<Users size={16} />} 
                    label="涉及角色" 
                    value={summary.uniqueCharactersInvolved.length} 
                    color="green" 
                />
                <StatCard 
                    icon={<MapPin size={16} />} 
                    label="访问地点" 
                    value={summary.locationsVisited.length} 
                    color="amber" 
                />
            </div>

            {/* Narrative Summary */}
            <div>
                <h4 className="text-sm font-bold text-white/60 mb-2 uppercase tracking-wider">叙事摘要</h4>
                <p className="text-sm text-white/80 leading-relaxed bg-white/5 p-3 rounded-lg">
                    {summary.narrativeSummary}
                </p>
            </div>

            {/* Emotional Arc */}
            <div>
                <h4 className="text-sm font-bold text-white/60 mb-2 uppercase tracking-wider">情感弧线</h4>
                <p className="text-sm text-white/70 leading-relaxed bg-white/5 p-3 rounded-lg">
                    {summary.emotionalArc}
                </p>
            </div>

            {/* Key Themes */}
            {summary.keyThemes.length > 0 && (
                <div>
                    <h4 className="text-sm font-bold text-white/60 mb-2 uppercase tracking-wider">关键主题</h4>
                    <div className="flex flex-wrap gap-2">
                        {summary.keyThemes.map((theme: string, idx: number) => (
                            <span 
                                key={idx}
                                className="px-2.5 py-1 bg-purple-900/30 text-purple-300 text-xs rounded-full border border-purple-500/30"
                            >
                                {theme}
                            </span>
                        ))}
                    </div>
                </div>
            )}

            {/* Time Range */}
            <div className="pt-3 border-t border-white/10 text-xs text-white/40">
                <div className="flex justify-between">
                    <span>开始时间:</span>
                    <span>{formatOptionalDateTime(summary.firstEventTime)}</span>
                </div>
                <div className="flex justify-between mt-1">
                    <span>最后活动:</span>
                    <span>{formatOptionalDateTime(summary.lastEventTime)}</span>
                </div>
            </div>
        </div>
    );
}

function formatOptionalDateTime(value?: string) {
    if (!value) return "未记录"
    return new Date(value).toLocaleString('zh-CN')
}

function StatCard({ 
    icon, 
    label, 
    value, 
    color 
}: { 
    icon: React.ReactNode; 
    label: string; 
    value: number; 
    color: 'purple' | 'blue' | 'green' | 'amber'; 
}) {
    const colorClasses = {
        purple: 'text-purple-400 bg-purple-900/20 border-purple-500/30',
        blue: 'text-blue-400 bg-blue-900/20 border-blue-500/30',
        green: 'text-green-400 bg-green-900/20 border-green-500/30',
        amber: 'text-amber-400 bg-amber-900/20 border-amber-500/30'
    };

    return (
        <div className={cn(
            "p-3 rounded-lg border flex items-center gap-3",
            colorClasses[color]
        )}>
            <div className="opacity-70">
                {icon}
            </div>
            <div>
                <div className="text-xs text-white/50 uppercase tracking-wider">{label}</div>
                <div className="text-lg font-bold">{value}</div>
            </div>
        </div>
    );
}
