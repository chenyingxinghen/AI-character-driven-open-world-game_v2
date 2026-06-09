import { useGameStore } from "../store/gameStore"
import { Map as MapIcon, Compass } from "lucide-react"

export function WorldMap() {
    const { worldState } = useGameStore()
    const connections = worldState?.connections || []

    return (
        <div className="bg-white/5 rounded-xl p-4 border border-white/10 space-y-4">
            <h3 className="text-[10px] uppercase tracking-[0.2em] text-white/40 font-bold flex justify-between items-center">
                <span>Aether Mapping</span>
                <Compass size={10} className="text-purple-400" />
            </h3>

            <div className="aspect-square w-full bg-black/40 rounded-lg border border-white/5 relative overflow-hidden group">
                <div className="absolute inset-0 opacity-20 bg-[url('https://www.transparenttextures.com/patterns/stardust.png')]" />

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
                        <div key={connection} className={`absolute ${positions[index] || positions[0]}`}>
                            <div className="w-2 h-2 bg-white/30 rounded-full" />
                            <div className="mt-1 whitespace-nowrap text-[8px] text-white/40">{connection}</div>
                        </div>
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
                    {connections.length > 0 ? `可到达: ${connections.join(" / ")}` : "暂无可用路径数据"}
                </div>
            </div>
        </div>
    )
}
