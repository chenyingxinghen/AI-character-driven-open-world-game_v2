import type { FollowupAction } from "../types/game"
import { Activity, Compass, HelpCircle, MapPin, MessageCircle } from "lucide-react"

export const FOLLOWUP_ACTION_TYPES = {
    continueSubAction: "continue_sub_action",
    observation: "suggest_observation",
    dialogue: "suggest_dialogue",
    movement: "suggest_movement",
    guidance: "suggest_guidance",
    status: "suggest_status",
    relationship: "suggest_relationship"
} as const

export const DEFAULT_FOLLOWUP_ACTIONS: FollowupAction[] = [
    { type: FOLLOWUP_ACTION_TYPES.observation, text: "观察周围" },
    { type: FOLLOWUP_ACTION_TYPES.dialogue, text: "尝试沟通" },
    { type: FOLLOWUP_ACTION_TYPES.guidance, text: "查看剧情指引" },
    { type: FOLLOWUP_ACTION_TYPES.movement, text: "准备离开" }
]

export const FOLLOWUP_ACTION_STYLES: Record<string, string> = {
    [FOLLOWUP_ACTION_TYPES.dialogue]: "border-purple-500/30 text-purple-300 hover:bg-purple-500/10",
    [FOLLOWUP_ACTION_TYPES.movement]: "border-blue-500/30 text-blue-300 hover:bg-blue-500/10",
    [FOLLOWUP_ACTION_TYPES.guidance]: "border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/10",
    default: "border-amber-500/30 text-amber-300 hover:bg-amber-500/10"
}

export function getFollowupText(action: FollowupAction) {
    if (action.text) return action.text
    if (action.type === FOLLOWUP_ACTION_TYPES.dialogue) {
        const target = action.target_character_name || action.target_character_id || "附近角色"
        return `与${target}交谈`
    }
    if (action.type === FOLLOWUP_ACTION_TYPES.movement) {
        const target = action.target_location_name || action.target_location_id || "可用出口"
        return `前往${target}`
    }
    if (action.type === FOLLOWUP_ACTION_TYPES.guidance) return "查看剧情指引"
    if (action.type === FOLLOWUP_ACTION_TYPES.status) {
        const target = action.target_character_name || action.target_character_id || "角色"
        return `查看${target}状态`
    }
    if (action.type === FOLLOWUP_ACTION_TYPES.relationship) {
        const target = action.target_character_name || action.target_character_id || "角色"
        return `查看${target}关系`
    }
    return "观察周围"
}

export function getFollowupIcon(action: FollowupAction) {
    if (action.type === FOLLOWUP_ACTION_TYPES.dialogue) return MessageCircle
    if (action.type === FOLLOWUP_ACTION_TYPES.movement) return MapPin
    if (action.type === FOLLOWUP_ACTION_TYPES.guidance) return HelpCircle
    if (action.type === FOLLOWUP_ACTION_TYPES.status || action.type === FOLLOWUP_ACTION_TYPES.relationship) return Activity
    return Compass
}

export function getFollowupStyle(action: FollowupAction) {
    return FOLLOWUP_ACTION_STYLES[action.type || "default"] || FOLLOWUP_ACTION_STYLES.default
}
