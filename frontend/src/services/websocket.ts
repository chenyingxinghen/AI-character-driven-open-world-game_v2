import { useGameStore } from '../store/gameStore';
import { type CharacterDevelopment, type LogRole, type ScenePresence, type WebSocketMessage } from '../types/game';
import { CHARACTER_RESPONSE_TYPES, LOG_ROLES } from '../constants/messages';
import {
    HEARTBEAT_INTERVAL_MS,
    MAX_RECONNECT_ATTEMPTS,
    MAX_RECONNECT_DELAY_MS,
    RECONNECT_BASE_DELAY_MS,
} from '../constants/timing';
import { getWebSocketUrl } from './config';

const WS_URL = getWebSocketUrl();

type ConversationItem = {
    id?: string;
    role?: LogRole;
    sender?: string;
    content?: string;
    timestamp?: number;
    metadata?: Record<string, unknown>;
};
type WireRecap = {
    id: string;
    session_id: string;
    title: string;
    summary: string;
    key_events: string[];
    character_developments?: CharacterDevelopment[];
    start_time: string;
    end_time: string;
    created_at: string;
};
type WireAct = {
    id?: string;
    title: string;
    description: string;
    objectives?: string[];
    key_scenes?: string[];
    keyScenes?: string[];
};
type WireBeat = {
    id: string;
    title: string;
    description: string;
    beat_type?: 'minor' | 'major' | 'climax' | 'resolution';
    is_completed?: boolean;
    triggered_at?: string;
    completion_conditions?: string[];
};

type GameStoreSnapshot = ReturnType<typeof useGameStore.getState>;
type MessageHandler = (msg: WebSocketMessage, store: GameStoreSnapshot) => void;

class GameSocket {
    private ws: WebSocket | null = null;
    private isIntentionalClose = false;
    private isConnecting = false;
    private reconnectAttempts = 0;
    private heartbeatInterval: ReturnType<typeof setInterval> | null = null;
    private reconnectTimeout: ReturnType<typeof setTimeout> | null = null;
    private readonly messageHandlers: Record<string, MessageHandler>;

    constructor() {
        this.messageHandlers = {
            connection_status: this.handleConnectionStatus.bind(this),
            login_success: this.handleLoginSuccess.bind(this),
            user_sessions: this.handleUserSessions.bind(this),
            session_deleted: this.handleSessionDeleted.bind(this),
            session_created: this.handleSessionCreated.bind(this),
            pipeline_update: this.handlePipelineUpdate.bind(this),
            scene_update: this.handleSceneUpdate.bind(this),
            game_state_update: this.handleGameStateUpdate.bind(this),
            character_response: this.handleCharacterResponse.bind(this),
            replay_timeline: this.handleReplayTimeline.bind(this),
            replay_turns: this.handleReplayTurns.bind(this),
            character_data: this.handleCharacterData.bind(this),
            world_event: this.handleWorldEvent.bind(this),
            error: this.handleError.bind(this),
            session_load_warning: this.handleSessionLoadWarning.bind(this),
            session_recap_generated: this.handleSessionRecapGenerated.bind(this),
            session_summary_updated: this.handleSessionSummaryUpdated.bind(this),
            initial_recaps_loaded: this.handleInitialRecapsLoaded.bind(this),
            story_outline_updated: this.handleStoryOutlineUpdated.bind(this),
            tool_debug_info: this.ignoreMessage.bind(this),
            director_intervention: this.ignoreMessage.bind(this),
            pong: this.ignoreMessage.bind(this),
        };
    }

    connect() {
        if (this.isConnecting || (this.ws && (this.ws.readyState === WebSocket.CONNECTING || this.ws.readyState === WebSocket.OPEN))) {
            console.log('WebSocket already connecting or open, skipping...');
            return;
        }

        this.isConnecting = true;
        this.isIntentionalClose = false;
        this.ws = new WebSocket(WS_URL);

        this.ws.onopen = () => {
            console.log('Connected to Game Server');
            this.isConnecting = false;
            const store = useGameStore.getState();
            store.setIsConnected(true);
            this.reconnectAttempts = 0; // Reset attempts on successful connection
            this.startHeartbeat();

            if (store.sessionId) {
                this.send('load_session', { sessionId: store.sessionId });
            } else if (store.user?.id) {
                this.send('get_user_sessions', { userId: store.user.id });
            }
        };

        this.ws.onclose = (event) => {
            console.log('Disconnected from Game Server', event.code, event.reason);
            this.isConnecting = false;
            const store = useGameStore.getState();
            store.setIsConnected(false);
            store.setSessionRequestInFlight(false);
            store.setTurnInFlight(false);
            this.stopHeartbeat();

            if (this.isIntentionalClose) {
                console.log('Connection closed intentionally. Not reconnecting.');
                return;
            }

            // Exponential backoff reconnect logic
            if (this.reconnectAttempts < MAX_RECONNECT_ATTEMPTS) {
                this.reconnectAttempts++;
                const delay = Math.min(
                    RECONNECT_BASE_DELAY_MS * Math.pow(2, this.reconnectAttempts - 1),
                    MAX_RECONNECT_DELAY_MS,
                );

                console.log(`Attempting to reconnect... (${this.reconnectAttempts}/${MAX_RECONNECT_ATTEMPTS}) in ${delay}ms`);

                this.reconnectTimeout = setTimeout(() => {
                    this.connect();
                }, delay);
            } else {
                console.error('Max reconnection attempts reached. Please refresh the page.');
            }
        };

        this.ws.onerror = (err) => {
            // Don't log error if this was an intentional close (e.g., React StrictMode unmount)
            if (!this.isIntentionalClose) {
                console.error('WebSocket Error:', err);
            }
            this.isConnecting = false;
            const store = useGameStore.getState();
            store.setIsConnected(false);
            store.setSessionRequestInFlight(false);
            store.setTurnInFlight(false);
        };

        this.ws.onmessage = (event) => {
            try {
                const data: WebSocketMessage = JSON.parse(event.data);
                this.handleMessage(data);
            } catch {
                console.error('Failed to parse WS message:', event.data);
            }
        };
    }

    send(type: string, payload: unknown) {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify({ type, payload }));
            return true;
        }

        console.warn('WebSocket not connected. Cannot send:', type);
        return false;
    }

    disconnect() {
        // Handle React StrictMode double-invocation gracefully
        if (this.ws && this.ws.readyState === WebSocket.CONNECTING) {
            console.log('WebSocket still connecting, marking for close...');
        }

        this.isConnecting = false;
        this.isIntentionalClose = true;

        if (this.ws) {
            this.ws.close();
            this.ws = null;
        }

        this.stopHeartbeat();

        if (this.reconnectTimeout) {
            clearTimeout(this.reconnectTimeout);
            this.reconnectTimeout = null;
        }
    }

    private startHeartbeat() {
        this.stopHeartbeat(); // Clear any existing heartbeat

        this.heartbeatInterval = setInterval(() => {
            if (this.ws && this.ws.readyState === WebSocket.OPEN) {
                this.send('ping', { sessionId: useGameStore.getState().sessionId });
            }
        }, HEARTBEAT_INTERVAL_MS);
    }

    private stopHeartbeat() {
        if (this.heartbeatInterval) {
            clearInterval(this.heartbeatInterval);
            this.heartbeatInterval = null;
        }
    }

    private handleMessage(msg: WebSocketMessage) {
        const store = useGameStore.getState();
        const handler = this.messageHandlers[msg.type];
        if (handler) {
            handler(msg, store);
            return;
        }

        console.log('Unhandled message type:', msg.type, msg.payload);
    }

    private handleConnectionStatus(msg: WebSocketMessage, store: GameStoreSnapshot) {
        console.log('Server Connection Status:', msg.payload.connected);
        store.setIsConnected(msg.payload.connected);
    }

    private handleLoginSuccess(msg: WebSocketMessage, store: GameStoreSnapshot) {
        store.setUser({ id: msg.payload.userId || 'guest_id', username: msg.payload.username });
        this.send('get_user_sessions', { userId: msg.payload.userId || 'guest_id' });
    }

    private handleUserSessions(msg: WebSocketMessage, store: GameStoreSnapshot) {
        store.setUserSessions((msg.payload.sessions || []) as Array<{ id: string; session_name?: string; game_mode?: string; last_activity?: string | null }>);
    }

    private handleSessionDeleted(msg: WebSocketMessage, store: GameStoreSnapshot) {
        store.setSessionRequestInFlight(false);
        if (msg.payload.sessionId) {
            store.deleteUserSession(msg.payload.sessionId);
            if (store.sessionId === msg.payload.sessionId) {
                store.clearActiveSession();
            }
        }
        store.addMessage({
            id: crypto.randomUUID(),
            role: 'system',
            content: `Session deleted: ${msg.payload.message}`,
            timestamp: Date.now()
        });
    }

    private handleSessionCreated(msg: WebSocketMessage, store: GameStoreSnapshot) {
        store.setSessionId(msg.payload.sessionId);
        store.setSessionRequestInFlight(false);
        store.setTurnInFlight(false);
        store.resetPipelineSteps();
        store.clearRecaps();
        store.clearReplay();
        store.setStoryOutline(null);
        store.setWorldState(null);
        store.setMessages(((msg.payload.conversations || []) as ConversationItem[]).map((item) => ({
            id: item.id || crypto.randomUUID(),
            role: item.role || LOG_ROLES.system,
            sender: item.sender,
            content: item.content || '',
            timestamp: item.timestamp || Date.now(),
            metadata: item.metadata
        })));
        store.setReplayLoading(true);
        this.send('request_replay_turns', { sessionId: msg.payload.sessionId, limit: 80 });
        this.send('request_replay_timeline', { sessionId: msg.payload.sessionId, limit: 120 });
    }

    private handlePipelineUpdate(msg: WebSocketMessage, store: GameStoreSnapshot) {
        if (msg.payload.stage && msg.payload.status) {
            if (msg.payload.stage === 'turn') {
                store.setTurnInFlight(msg.payload.status === 'processing' || msg.payload.status === 'queued');
            }
            store.updatePipelineStep(msg.payload.stage, msg.payload.status, msg.payload.message);
        }
    }

    private handleSceneUpdate(msg: WebSocketMessage, store: GameStoreSnapshot) {
        const previous = store.worldState;
        const nextLocationId = msg.payload.id || msg.payload.title || "unknown";
        const characters: ScenePresence[] = msg.payload.characters || [];

        if (previous && previous.current_location_id === nextLocationId) {
            // Same place: report who came and went.
            this.announcePresenceChanges(previous.characters || [], characters, store);
        } else if (previous && msg.payload.title) {
            // Moved: drop a scene marker so the log reads as chapters, not one stream.
            store.addMessage({
                id: crypto.randomUUID(),
                role: 'system',
                content: msg.payload.title,
                timestamp: Date.now(),
                metadata: {
                    kind: 'scene_change',
                    gameTime: msg.payload.game_time?.formatted,
                },
            });
        }

        store.setWorldState({
            current_location_id: nextLocationId,
            location_name: msg.payload.title,
            location_description: msg.payload.description,
            game_time: msg.payload.game_time || store.worldState?.game_time || { day: 1, hour: 12, minute: 0, season: 'Spring', year: 1 },
            weather: msg.payload.weather || 'Clear',
            atmosphere: msg.payload.atmosphere || 'Neutral',
            region: msg.payload.region || store.worldState?.region,
            connections: msg.payload.connections || [],
            characters,
        });
    }

    private announcePresenceChanges(
        before: ScenePresence[],
        after: ScenePresence[],
        store: GameStoreSnapshot,
    ) {
        const beforeIds = new Set(before.map((c) => c.id));
        const afterIds = new Set(after.map((c) => c.id));
        const arrived = after.filter((c) => !beforeIds.has(c.id));
        const left = before.filter((c) => !afterIds.has(c.id));

        for (const character of arrived) {
            store.addMessage({
                id: crypto.randomUUID(),
                role: 'system',
                content: `${character.name} 来到了这里。`,
                timestamp: Date.now(),
                metadata: { kind: 'presence_arrived', characterId: character.id },
            });
        }
        for (const character of left) {
            store.addMessage({
                id: crypto.randomUUID(),
                role: 'system',
                content: `${character.name} 离开了。`,
                timestamp: Date.now(),
                metadata: { kind: 'presence_left', characterId: character.id },
            });
        }
    }

    private handleGameStateUpdate(msg: WebSocketMessage, store: GameStoreSnapshot) {
        if (msg.payload.location) {
            store.setWorldState({
                ...(store.worldState || {}),
                current_location_id: msg.payload.location.id,
                location_name: msg.payload.location.name,
                location_description: msg.payload.location.description,
                region: msg.payload.location.region,
                connections: msg.payload.location.connections || [],
                game_time: msg.payload.game_time || store.worldState?.game_time,
                weather: msg.payload.weather || store.worldState?.weather || 'Clear',
                atmosphere: msg.payload.atmosphere || store.worldState?.atmosphere || 'Neutral',
                initialized: msg.payload.initialized !== false,
                recovery_note: msg.payload.initialized === false ? msg.payload.reason : undefined
            });
        }
    }

    private handleCharacterResponse(msg: WebSocketMessage, store: GameStoreSnapshot) {
        store.setTurnInFlight(false);
        store.addMessage({
            id: crypto.randomUUID(),
            role: msg.payload.type === CHARACTER_RESPONSE_TYPES.narration ? LOG_ROLES.narrator : LOG_ROLES.agent,
            sender: msg.payload.characterName || 'Unknown',
            content: msg.payload.content,
            timestamp: Date.now(),
            metadata: {
                gameActionResult: msg.payload.game_action_result || null,
                followupActions: msg.payload.followup_actions || [],
                actionPlan: msg.payload.action_plan || null,
                toolStats: msg.payload.tool_stats || {},
                directorIntervention: msg.payload.director_intervention || null
            }
        });
        store.updatePipelineStep('narrative', 'completed');
        if (store.sessionId) {
            this.send('request_replay_turns', { sessionId: store.sessionId, limit: 80 });
        }
    }

    private handleReplayTimeline(msg: WebSocketMessage, store: GameStoreSnapshot) {
        store.setReplayTimeline(msg.payload.events || []);
    }

    private handleReplayTurns(msg: WebSocketMessage, store: GameStoreSnapshot) {
        store.setReplayTurns(msg.payload.turns || []);
    }

    private handleCharacterData(msg: WebSocketMessage, store: GameStoreSnapshot) {
        if (store.targetCharacter?.character_id === msg.payload.id || !store.targetCharacter) {
            store.setTargetCharacter({
                character_id: msg.payload.id,
                name: msg.payload.name,
                emotional_state: msg.payload.emotional_state,
                current_goals: msg.payload.current_goals || [],
                affinity: msg.payload.affinity || 0
            });
        }
    }

    private handleWorldEvent(msg: WebSocketMessage, store: GameStoreSnapshot) {
        const eventPayload = msg.payload.payload || {};
        store.addMessage({
            id: crypto.randomUUID(),
            role: 'system',
            content: msg.payload.description,
            timestamp: Date.now(),
            metadata: { ...eventPayload, kind: eventPayload.kind || 'world_event' }
        });
        if (store.sessionId) {
            this.send('request_replay_turns', { sessionId: store.sessionId, limit: 80 });
            this.send('request_replay_timeline', { sessionId: store.sessionId, limit: 120 });
        }
    }

    private handleError(msg: WebSocketMessage, store: GameStoreSnapshot) {
        store.setSessionRequestInFlight(false);
        store.setTurnInFlight(false);
        if (
            msg.payload.sessionId
            && msg.payload.sessionId === store.sessionId
            && msg.payload.message === 'Session not found'
        ) {
            store.clearActiveSession();
        }
        store.addMessage({
            id: crypto.randomUUID(),
            role: 'system',
            content: `Error: ${msg.payload.message}`,
            timestamp: Date.now()
        });
        store.updatePipelineStep('intent', 'error', msg.payload.message);
    }

    private handleSessionLoadWarning(msg: WebSocketMessage, store: GameStoreSnapshot) {
        store.addMessage({
            id: crypto.randomUUID(),
            role: 'system',
            content: `[LOAD WARNING] ${msg.payload.message}`,
            timestamp: Date.now(),
            metadata: msg.payload
        });
    }

    private handleSessionRecapGenerated(msg: WebSocketMessage, store: GameStoreSnapshot) {
        const recap = msg.payload.recap as WireRecap;
        const recapData = {
            id: recap.id,
            sessionId: recap.session_id,
            title: recap.title,
            summary: recap.summary,
            keyEvents: recap.key_events,
            characterDevelopments: recap.character_developments || [],
            startTime: recap.start_time,
            endTime: recap.end_time,
            createdAt: recap.created_at
        };
        store.addSessionRecap(recapData);
        store.addMessage({
            id: crypto.randomUUID(),
            role: 'system',
            content: `📖 已生成新的前情提要: "${recapData.title}"`,
            timestamp: Date.now()
        });
    }

    private handleSessionSummaryUpdated(msg: WebSocketMessage, store: GameStoreSnapshot) {
        const summary = msg.payload.summary as Record<string, unknown>;
        const summaryData = {
            id: String(summary.id),
            sessionId: String(summary.session_id),
            totalEvents: Number(summary.total_events || 0),
            totalInteractions: Number(summary.total_interactions || 0),
            uniqueCharactersInvolved: (summary.unique_characters_involved || []) as string[],
            locationsVisited: (summary.locations_visited || []) as string[],
            narrativeSummary: String(summary.narrative_summary || ''),
            emotionalArc: String(summary.emotional_arc || ''),
            keyThemes: (summary.key_themes || []) as string[],
            firstEventTime: summary.first_event_time as string | undefined,
            lastEventTime: summary.last_event_time as string | undefined,
            createdAt: String(summary.created_at),
            updatedAt: String(summary.updated_at)
        };
        store.setSessionSummary(summaryData);
    }

    private handleInitialRecapsLoaded(msg: WebSocketMessage, store: GameStoreSnapshot) {
        const recaps = ((msg.payload.recaps || []) as WireRecap[]).map((r) => ({
            id: r.id,
            sessionId: r.session_id,
            title: r.title,
            summary: r.summary,
            keyEvents: r.key_events,
            characterDevelopments: r.character_developments || [],
            startTime: r.start_time,
            endTime: r.end_time,
            createdAt: r.created_at
        }));
        store.setSessionRecaps(recaps);
    }

    private handleStoryOutlineUpdated(msg: WebSocketMessage, store: GameStoreSnapshot) {
        const outline = msg.payload.outline as Record<string, unknown>;
        const outlineData = {
            id: String(outline.id),
            sessionId: String(outline.session_id),
            title: String(outline.title),
            theme: String(outline.theme),
            setting: String(outline.setting),
            mainConflict: String(outline.main_conflict),
            acts: ((outline.acts || []) as WireAct[]).map((act) => ({
                id: act.id || `act_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`,
                title: act.title,
                description: act.description,
                objectives: act.objectives || [],
                keyScenes: act.key_scenes || act.keyScenes || []
            })),
            keyCharacters: (outline.key_characters || []) as string[],
            storyBeats: ((outline.story_beats || []) as WireBeat[]).map((beat) => ({
                id: beat.id,
                title: beat.title,
                description: beat.description,
                beatType: beat.beat_type || 'minor',
                isCompleted: beat.is_completed || false,
                triggeredAt: beat.triggered_at,
                completionConditions: beat.completion_conditions || []
            })),
            currentAct: Number(outline.current_act || 1),
            createdAt: outline.created_at as string,
            updatedAt: outline.updated_at as string
        };
        store.setStoryOutline(outlineData);
    }

    private ignoreMessage() {
    }

}

export const gameSocket = new GameSocket();
