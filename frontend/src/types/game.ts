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
}

export interface PipelineStep {
    id: string;
    label: string;
    status: 'idle' | 'processing' | 'completed' | 'error';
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

export interface LogMessage {
    id: string;
    role: 'player' | 'agent' | 'system' | 'narrator';
    sender?: string;
    content: string;
    timestamp: number;
    metadata?: any;
    thought?: string; // For agent logic transparency
}

export interface WebSocketMessage {
    type: string;
    payload: any;
}

// === Replay / 结构化回放 ===

export interface GameEventEnvelope {
    id?: string;
    session_id: string;
    event_type: 'player_action' | 'npc_action' | 'world_event' | string;
    source: string;
    summary: string;
    payload: Record<string, any>;
    created_at?: string;
}

export interface ReplayTurn {
    turn_index: number;
    player_event?: GameEventEnvelope | null;
    response_event?: GameEventEnvelope | null;
    world_events: GameEventEnvelope[];
    intent?: Record<string, any> | null;
    game_mode_plan?: Record<string, any> | null;
    mode_update?: Record<string, any> | null;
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
