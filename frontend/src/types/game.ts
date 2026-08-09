export interface EmotionalState {
    happiness: number;
    sadness: number;
    anger: number;
    fear: number;
    surprise: number;
    disgust: number;
    trust: number;
    anticipation: number;
    overall_mood: number;
    emotional_stability: number;
}

export interface Character {
    id: string;
    name: string;
    description: string;
    background: string;
    current_location_id?: string;
    affinity?: number; // 0-100
    portrait_url?: string;
}

export interface CharacterState {
    character_id: string;
    name?: string;
    emotional_state: EmotionalState;
    current_goals: string[];
    last_action?: string;
    last_spoken?: string;
    affinity?: number;
}

export interface GameTime {
    day: number;
    hour: number;
    minute: number;
    season: string;
    year: number;
    formatted?: string;
}

export interface ScenePresence {
    id: string;
    name: string;
    description?: string;
    dominant_emotion?: string | null;
    last_action?: string | null;
}

export interface WorldState {
    current_location_id: string;
    game_time: GameTime;
    weather: string;
    atmosphere: string;
    initialized?: boolean;
    recovery_note?: string;
    location_name?: string;
    location_description?: string;
    region?: string;
    connections?: string[];
    characters?: ScenePresence[];
}

export interface PipelineStep {
    id: string;
    label: string;
    status: 'idle' | 'queued' | 'processing' | 'completed' | 'error';
    message?: string;
}

export interface WorldSettings {
    sessionName: string;
    worldDescription?: string;
    inspiration?: string;
    setting: string;
    gameMode: string;
    complexity: string;
    locale: string;
}

export type LogRole = 'player' | 'agent' | 'system' | 'narrator';

export interface LogMessage {
    id: string;
    role: LogRole;
    sender?: string;
    content: string;
    timestamp: number;
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    metadata?: any;
    thought?: string; // For agent logic transparency
}

export type FollowupActionType =
    | 'continue_sub_action'
    | 'suggest_observation'
    | 'suggest_dialogue'
    | 'suggest_movement'
    | 'suggest_guidance'
    | 'suggest_status'
    | 'suggest_relationship';

export interface FollowupAction {
    type?: FollowupActionType | string;
    text?: string;
    target_character_name?: string;
    target_character_id?: string;
    target_location_name?: string;
    target_location_id?: string;
}

export interface WebSocketMessage {
    type: string;
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    payload: any;
}

// === Replay / 结构化回放 ===

export interface GameEventEnvelope {
    id?: string;
    session_id: string;
    event_type: 'player_action' | 'npc_action' | 'world_event' | string;
    source: string;
    summary: string;
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    payload: Record<string, any>;
    created_at?: string;
}

export interface ReplayTurn {
    turn_index: number;
    player_event?: GameEventEnvelope | null;
    response_event?: GameEventEnvelope | null;
    world_events: GameEventEnvelope[];
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    intent?: Record<string, any> | null;
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    game_mode_plan?: Record<string, any> | null;
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    mode_update?: Record<string, any> | null;
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    game_action_result?: Record<string, any> | null;
    started_at?: string | null;
    completed_at?: string | null;
}

// === Recap / 前情提要 ===

export interface SessionRecap {
    id: string;
    sessionId: string;
    title: string;
    summary: string;
    keyEvents: string[];
    characterDevelopments: CharacterDevelopment[];
    startTime: string; // ISO string
    endTime: string;   // ISO string
    createdAt: string; // ISO string
}

export interface CharacterDevelopment {
    characterId: string;
    developmentNote: string;
    changeType: 'relationship' | 'personality' | 'knowledge' | 'engagement';
}

export interface SessionSummary {
    id: string;
    sessionId: string;
    totalEvents: number;
    totalInteractions: number;
    uniqueCharactersInvolved: string[];
    locationsVisited: string[];
    narrativeSummary: string;
    emotionalArc: string;
    keyThemes: string[];
    firstEventTime?: string; // ISO string
    lastEventTime?: string;  // ISO string
    createdAt: string;       // ISO string
    updatedAt: string;       // ISO string
}

// === Story Outline / 故事大纲 ===

export interface StoryOutline {
    id: string;
    sessionId: string;
    title: string;
    theme: string;
    setting: string;
    mainConflict: string;
    acts: StoryAct[];
    keyCharacters: string[];
    storyBeats: StoryBeat[];
    currentAct: number;
    createdAt: string; // ISO string
    updatedAt: string; // ISO string
}

export interface StoryAct {
    id: string;
    title: string;
    description: string;
    objectives: string[];
    keyScenes: string[];
}

export interface StoryBeat {
    id: string;
    title: string;
    description: string;
    beatType: 'minor' | 'major' | 'climax' | 'resolution';
    isCompleted: boolean;
    triggeredAt?: string; // ISO string
    completionConditions: string[];
}
