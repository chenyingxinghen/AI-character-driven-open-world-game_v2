import { PolarAngleAxis, PolarGrid, PolarRadiusAxis, Radar, RadarChart, ResponsiveContainer } from "recharts"
import { type EmotionalState } from "../types/game"

interface EmotionRadarProps {
    emotions: EmotionalState
}

export function EmotionRadar({ emotions }: EmotionRadarProps) {
    const data = [
        { subject: 'Joy', A: emotions.happiness, fullMark: 1 },
        { subject: 'Trust', A: emotions.trust, fullMark: 1 },
        { subject: 'Fear', A: emotions.fear, fullMark: 1 },
        { subject: 'Surprise', A: emotions.surprise, fullMark: 1 },
        { subject: 'Sadness', A: emotions.sadness, fullMark: 1 },
        { subject: 'Disgust', A: emotions.disgust, fullMark: 1 },
        { subject: 'Anger', A: emotions.anger, fullMark: 1 },
        { subject: 'Anticp', A: emotions.anticipation, fullMark: 1 },
    ]

    return (
        <div className="h-[300px] w-full bg-black/20 rounded-xl p-4 backdrop-blur-sm border border-white/10">
            <h3 className="text-center text-sm font-semibold text-white/70 mb-2 tracking-wider uppercase">Emotional Spectrum</h3>
            <ResponsiveContainer width="100%" height="100%">
                <RadarChart cx="50%" cy="50%" outerRadius="80%" data={data}>
                    <PolarGrid stroke="#ffffff20" />
                    <PolarAngleAxis dataKey="subject" tick={{ fill: '#ffffff80', fontSize: 12 }} />
                    <PolarRadiusAxis angle={30} domain={[0, 1]} tick={false} axisLine={false} />
                    <Radar
                        name="Emotions"
                        dataKey="A"
                        stroke="#8b5cf6"
                        strokeWidth={3}
                        fill="#8b5cf6"
                        fillOpacity={0.3}
                    />
                </RadarChart>
            </ResponsiveContainer>
        </div>
    )
}
