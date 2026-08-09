import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { type WorldState, type LogMessage, type CharacterState, type Character, type PipelineStep, type SessionRecap, type SessionSummary, type StoryOutline, type GameEventEnvelope, type ReplayTurn } from '../types/game';

interface UserSession {
    id: string;
    session_name?: string;
    game_mode?: string;
    last_activity?: string | null;
}

interface GameStore {
    // Connection
    isConnected: boolean;
    setIsConnected: (status: boolean) => void;

    // User & Session Management
    user: { id: string; username: string } | null;
    setUser: (user: { id: string; username: string } | null) => void;
    userSessions: UserSession[];
    setUserSessions: (sessions: UserSession[]) => void;
    deleteUserSession: (sessionId: string) => void;

    // Session
    sessionId: string | null;
    sessionRequestInFlight: boolean;
    setSessionId: (id: string | null) => void;
    setSessionRequestInFlight: (inFlight: boolean) => void;
    clearActiveSession: () => void;


    // Game State
    worldState: WorldState | null;
    setWorldState: (state: WorldState | null) => void;

    // UI: collapsed sidebar panels, keyed by panel id (true = collapsed)
    collapsedPanels: Record<string, boolean>;
    togglePanel: (id: string, defaultOpen: boolean) => void;

    // Pipeline
    pipelineSteps: PipelineStep[];
    turnInFlight: boolean;
    setPipelineSteps: (steps: PipelineStep[]) => void;
    setTurnInFlight: (inFlight: boolean) => void;
    resetPipelineSteps: () => void;
    updatePipelineStep: (id: string, status: PipelineStep['status'], message?: string) => void;

    // Characters
    targetCharacter: CharacterState | null;
    activeCharacters: Character[];
    setTargetCharacter: (char: CharacterState | null) => void;
    setActiveCharacters: (chars: Character[]) => void;

    // Chat / Logs
    messages: LogMessage[];
    setMessages: (messages: LogMessage[]) => void;
    addMessage: (msg: LogMessage) => void;
    clearMessages: () => void;

    // Player
    player: Character | null;
    setPlayer: (p: Character) => void;

    // Recap / 前情提要
    sessionRecaps: SessionRecap[];
    sessionSummary: SessionSummary | null;
    addSessionRecap: (recap: SessionRecap) => void;
    setSessionRecaps: (recaps: SessionRecap[]) => void;
    setSessionSummary: (summary: SessionSummary | null) => void;
    clearRecaps: () => void;

    // Story Outline / 故事大纲
    storyOutline: StoryOutline | null;
    setStoryOutline: (outline: StoryOutline | null) => void;

    // Replay / 结构化回放
    replayTimeline: GameEventEnvelope[];
    replayTurns: ReplayTurn[];
    replayLoading: boolean;
    replayLoadedAt: number | null;
    setReplayTimeline: (events: GameEventEnvelope[]) => void;
    setReplayTurns: (turns: ReplayTurn[]) => void;
    setReplayLoading: (loading: boolean) => void;
    clearReplay: () => void;
}

const DEFAULT_STEPS: PipelineStep[] = [
    { id: 'turn', label: 'Turn Queue', status: 'idle' },
    { id: 'intent', label: 'Intent Classification', status: 'idle' },
    { id: 'director', label: 'Director Evaluation', status: 'idle' },
    { id: 'domain', label: 'Domain Execution', status: 'idle' },
    { id: 'narrative', label: 'Narrative Rendering', status: 'idle' },
];

const PIPELINE_LABELS: Record<string, string> = {
    turn: 'Turn Queue',
    intent: 'Intent Classification',
    director: 'Director Evaluation',
    domain: 'Domain Execution',
    narrative: 'Narrative Rendering',
};

export const useGameStore = create<GameStore>()(
    persist(
        (set) => ({
            isConnected: false,
            setIsConnected: (status) => set({ isConnected: status }),

            user: null,
            setUser: (user) => set({ user }),
            userSessions: [],
            setUserSessions: (sessions) => set({ userSessions: sessions }),
            deleteUserSession: (sessionId) => set((state) => ({
                userSessions: state.userSessions.filter((session) => session.id !== sessionId)
            })),

            sessionId: null,
            sessionRequestInFlight: false,
            setSessionId: (id) => set({ sessionId: id }),
            setSessionRequestInFlight: (inFlight) => set({ sessionRequestInFlight: inFlight }),
            clearActiveSession: () => set({
                sessionId: null,
                sessionRequestInFlight: false,
                worldState: null,
                targetCharacter: null,
                activeCharacters: [],
                messages: [],
                sessionRecaps: [],
                sessionSummary: null,
                storyOutline: null,
                replayTimeline: [],
                replayTurns: [],
                replayLoading: false,
                replayLoadedAt: null,
                turnInFlight: false,
                pipelineSteps: DEFAULT_STEPS.map((step) => ({ ...step, message: undefined })),
            }),


            worldState: null,
            setWorldState: (state) => set({ worldState: state }),

            collapsedPanels: {},
            togglePanel: (id, defaultOpen) => set((state) => {
                const stored = state.collapsedPanels[id];
                const isOpen = stored === undefined ? defaultOpen : !stored;
                return { collapsedPanels: { ...state.collapsedPanels, [id]: isOpen } };
            }),

            pipelineSteps: DEFAULT_STEPS,
            turnInFlight: false,
            setPipelineSteps: (steps) => set({ pipelineSteps: steps }),
            setTurnInFlight: (inFlight) => set({ turnInFlight: inFlight }),
            resetPipelineSteps: () => set({
                pipelineSteps: DEFAULT_STEPS.map((step) => ({ ...step, message: undefined }))
            }),
            updatePipelineStep: (id, status, message) => set((state) => {
                const hasStep = state.pipelineSteps.some((step) => step.id === id);
                if (!hasStep) {
                    return {
                        pipelineSteps: [
                            ...state.pipelineSteps,
                            {
                                id,
                                label: PIPELINE_LABELS[id] || id.replace(/_/g, ' '),
                                status,
                                message,
                            },
                        ],
                    };
                }

                return {
                    pipelineSteps: state.pipelineSteps.map(step =>
                        step.id === id ? { ...step, status, message } : step
                    )
                };
            }),

            targetCharacter: null,
            activeCharacters: [],
            setTargetCharacter: (char) => set({ targetCharacter: char }),
            setActiveCharacters: (chars) => set({ activeCharacters: chars }),

            messages: [],
            setMessages: (messages) => set({ messages }),
            addMessage: (msg) => set((state) => ({ messages: [...state.messages, msg] })),
            clearMessages: () => set({ messages: [] }),

            player: null,
            setPlayer: (p) => set({ player: p }),

            // Recap
            sessionRecaps: [],
            sessionSummary: null,
            addSessionRecap: (recap) => set((state) => ({ 
                sessionRecaps: [recap, ...state.sessionRecaps].slice(0, 10) // Keep last 10
            })),
            setSessionRecaps: (recaps) => set({ sessionRecaps: recaps }),
            setSessionSummary: (summary) => set({ sessionSummary: summary }),
            clearRecaps: () => set({ sessionRecaps: [], sessionSummary: null }),

            // Story Outline
            storyOutline: null,
            setStoryOutline: (outline) => set({ storyOutline: outline }),

            // Replay
            replayTimeline: [],
            replayTurns: [],
            replayLoading: false,
            replayLoadedAt: null,
            setReplayTimeline: (events) => set({ replayTimeline: events, replayLoadedAt: Date.now() }),
            setReplayTurns: (turns) => set({ replayTurns: turns, replayLoading: false, replayLoadedAt: Date.now() }),
            setReplayLoading: (loading) => set({ replayLoading: loading }),
            clearReplay: () => set({ replayTimeline: [], replayTurns: [], replayLoading: false, replayLoadedAt: null }),
        }),
        {
            name: 'aether-nexus-game-state',
            partialize: (state) => ({
                user: state.user,
                userSessions: state.userSessions,
                sessionId: state.sessionId,
                worldState: state.worldState,
                messages: state.messages,
                player: state.player,
                sessionRecaps: state.sessionRecaps,
                sessionSummary: state.sessionSummary,
                storyOutline: state.storyOutline,
                collapsedPanels: state.collapsedPanels,
            }),
        }
    )
);
