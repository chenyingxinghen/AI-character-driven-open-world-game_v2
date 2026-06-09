import { useGameStore } from "../store/gameStore"
import { CheckCircle2, Circle, Loader2, AlertCircle } from "lucide-react"

export function PipelineStatus() {
    const { pipelineSteps } = useGameStore()

    return (
        <div className="bg-white/5 rounded-xl p-4 border border-white/10 space-y-4">
            <h3 className="text-[10px] uppercase tracking-[0.2em] text-white/40 font-bold mb-2">Aether Pipeline</h3>
            <div className="space-y-3">
                {pipelineSteps.map((step) => (
                    <div key={step.id} className="flex items-center gap-3">
                        <div className="shrink-0">
                            {step.status === 'completed' && <CheckCircle2 size={16} className="text-green-400" />}
                            {step.status === 'processing' && <Loader2 size={16} className="text-purple-400 animate-spin" />}
                            {step.status === 'error' && <AlertCircle size={16} className="text-red-400" />}
                            {step.status === 'idle' && <Circle size={16} className="text-white/10" />}
                        </div>
                        <div className="flex-1 min-w-0">
                            <div className={`text-xs font-medium transition-colors ${step.status === 'idle' ? 'text-white/20' : 'text-white/80'
                                }`}>
                                {step.label}
                            </div>
                            {step.status === 'processing' && step.message && (
                                <div className="text-[10px] text-white/40 truncate animate-pulse mt-0.5">
                                    {step.message}
                                </div>
                            )}
                        </div>
                    </div>
                ))}
            </div>
        </div>
    )
}
