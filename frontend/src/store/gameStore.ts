import { create } from 'zustand';
import { persist } from 'zustand/middleware';
import { type WorldState, type LogMessage, type CharacterState, type Character, type PipelineStep, type SessionRecap, type SessionSummary, type StoryOutline, type GameEventEnvelope, type ReplayTurn } from '../types/game';

interface GameStore {
    // Connection
    isConnected: boolean;
    setIsConnected: (status: boolean) => void;

    // User & Session Management
    user: { id: string; username: string } | null;
    setUser: (user: { id: string; username: string } | null) => void;
    userSessions: any[];
    setUserSessions: (sessions: any[]) => void;
    deleteUserSession: (sessionId: string) => void;

    // Session
    sessionId: string | null;
    setSessionId: (id: string) => void;


    // Game State
    worldState: WorldState | null;
    setWorldState: (state: WorldState | null) => void;

    // Pipeline
    pipelineSteps: PipelineStep[];
    setPipelineSteps: (steps: PipelineStep[]) => void;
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
    { id: 'intent', label: 'Intent Classification', status: 'idle' },
    { id: 'director', label: 'Director Evaluation', status: 'idle' },
    { id: 'domain', label: 'Domain Execution', status: 'idle' },
    { id: 'narrative', label: 'Narrative Rendering', status: 'idle' },
];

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
                userSessions: state.userSessions.filter((session: any) => session.id !== sessionId)
            })),

            sessionId: null,
            setSessionId: (id) => set({ sessionId: id }),


            worldState: null,
            setWorldState: (state) => set({ worldState: state }),

            pipelineSteps: DEFAULT_STEPS,
            setPipelineSteps: (steps) => set({ pipelineSteps: steps }),
            updatePipelineStep: (id, status, message) => set((state) => ({
                pipelineSteps: state.pipelineSteps.map(step =>
                    step.id === id ? { ...step, status, message } : step
                )
            })),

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
            }),
        }
    )
);
