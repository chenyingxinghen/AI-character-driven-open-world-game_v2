import { useGameStore } from '../store/gameStore';
import { type WebSocketMessage } from '../types/game';

const WS_URL = `${window.location.protocol === 'https:' ? 'wss:' : 'ws:'}//${window.location.host}/ws`;

class GameSocket {
    private ws: WebSocket | null = null;
    private isIntentionalClose = false;
    private isConnecting = false;
    private reconnectAttempts = 0;
    private maxReconnectAttempts = 10;
    private heartbeatInterval: ReturnType<typeof setInterval> | null = null;
    private reconnectTimeout: ReturnType<typeof setTimeout> | null = null;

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
            useGameStore.getState().setIsConnected(true);
            this.reconnectAttempts = 0; // Reset attempts on successful connection
            this.startHeartbeat();
        };

        this.ws.onclose = (event) => {
            console.log('Disconnected from Game Server', event.code, event.reason);
            this.isConnecting = false;
            useGameStore.getState().setIsConnected(false);
            this.stopHeartbeat();

            if (this.isIntentionalClose) {
                console.log('Connection closed intentionally. Not reconnecting.');
                return;
            }

            // Exponential backoff reconnect logic
            if (this.reconnectAttempts < this.maxReconnectAttempts) {
                this.reconnectAttempts++;
                const delay = Math.min(1000 * Math.pow(2, this.reconnectAttempts - 1), 30000); // Max 30s

                console.log(`Attempting to reconnect... (${this.reconnectAttempts}/${this.maxReconnectAttempts}) in ${delay}ms`);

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
            useGameStore.getState().setIsConnected(false);
        };

        this.ws.onmessage = (event) => {
            try {
                const data: WebSocketMessage = JSON.parse(event.data);
                this.handleMessage(data);
            } catch (e) {
                console.error('Failed to parse WS message:', event.data);
            }
        };
    }

    send(type: string, payload: any) {
        if (this.ws && this.ws.readyState === WebSocket.OPEN) {
            this.ws.send(JSON.stringify({ type, payload }));
        } else {
            console.warn('WebSocket not connected. Cannot send:', type);
        }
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
                this.send('ping', {});
            }
        }, 25000); // Send ping every 25 seconds
    }

    private stopHeartbeat() {
        if (this.heartbeatInterval) {
            clearInterval(this.heartbeatInterval);
            this.heartbeatInterval = null;
        }
    }

    private handleMessage(msg: WebSocketMessage) {
        const store = useGameStore.getState();

        switch (msg.type) {
            case 'connection_status':
                console.log('Server Connection Status:', msg.payload.connected);
                store.setIsConnected(msg.payload.connected);
                break;

            case 'login_success':
                store.setUser({ id: msg.payload.userId || 'guest_id', username: msg.payload.username });
                // Request sessions after login
                this.send('get_user_sessions', { userId: msg.payload.userId || 'guest_id' });
                break;

            case 'user_sessions':
                store.setUserSessions(msg.payload.sessions || []);
                break;

            case 'session_deleted':
                // Remove the deleted session from the store
                if (msg.payload.sessionId) {
                    store.deleteUserSession(msg.payload.sessionId);
                }
                store.addMessage({
                    id: crypto.randomUUID(),
                    role: 'system',
                    content: `Session deleted: ${msg.payload.message}`,
                    timestamp: Date.now()
                });
                break;

            case 'session_created':
                store.setSessionId(msg.payload.sessionId);
                store.clearRecaps();
                store.clearReplay();
                store.setStoryOutline(null);
                store.setWorldState(null);
                store.setMessages((msg.payload.conversations || []).map((item: any) => ({
                    id: item.id || crypto.randomUUID(),
                    role: item.role || 'system',
                    sender: item.sender,
                    content: item.content || '',
                    timestamp: item.timestamp || Date.now(),
                    metadata: item.metadata
                })));
                store.setReplayLoading(true);
                this.send('request_replay_turns', { sessionId: msg.payload.sessionId, limit: 80 });
                this.send('request_replay_timeline', { sessionId: msg.payload.sessionId, limit: 120 });
                break;

            case 'processing_start':
                // Reset all to idle, then set first to processing
                // Or try to map progress if provided
                const message = msg.payload.message || "";
                if (message.includes("background") || message.includes("Thinking")) {
                    store.updatePipelineStep('intent', 'processing', message);
                } else if (message.includes("stage") || message.includes("rendering")) {
                    store.updatePipelineStep('narrative', 'processing', message);
                }
                break;

            case 'pipeline_update':
                if (msg.payload.stage && msg.payload.status) {
                    store.updatePipelineStep(msg.payload.stage, msg.payload.status, msg.payload.message);
                }
                break;

            case 'scene_update':
                store.setWorldState({
                    current_location_id: msg.payload.id || msg.payload.title || "unknown",
                    location_name: msg.payload.title,
                    location_description: msg.payload.description,
                    game_time: msg.payload.game_time || store.worldState?.game_time || { day: 1, hour: 12, minute: 0, season: 'Spring', year: 1 },
                    weather: msg.payload.weather || 'Clear',
                    atmosphere: msg.payload.atmosphere || 'Neutral',
                    region: msg.payload.region || store.worldState?.region,
                    connections: msg.payload.connections || []
                });
                break;

            case 'game_state_update':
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
                        atmosphere: msg.payload.atmosphere || store.worldState?.atmosphere || 'Neutral'
                    });
                }
                break;

            case 'character_response':
                store.addMessage({
                    id: crypto.randomUUID(),
                    role: msg.payload.type === 'narration' ? 'narrator' : 'agent',
                    sender: msg.payload.characterName || 'Unknown',
                    content: msg.payload.content,
                    timestamp: Date.now()
                });
                // Complete pipeline
                store.updatePipelineStep('narrative', 'completed');
                if (store.sessionId) {
                    this.send('request_replay_turns', { sessionId: store.sessionId, limit: 80 });
                }
                break;

            case 'replay_timeline':
                store.setReplayTimeline(msg.payload.events || []);
                break;

            case 'replay_turns':
                store.setReplayTurns(msg.payload.turns || []);
                break;

            case 'character_data':
                // Update target character if it matches
                if (store.targetCharacter?.character_id === msg.payload.id || !store.targetCharacter) {
                    store.setTargetCharacter({
                        character_id: msg.payload.id,
                        name: msg.payload.name,
                        emotional_state: msg.payload.emotional_state,
                        current_goals: msg.payload.current_goals || [],
                        affinity: msg.payload.affinity || 0
                    });
                }
                break;

            case 'world_event':
                store.addMessage({
                    id: crypto.randomUUID(),
                    role: 'system',
                    content: `[EVENT] ${msg.payload.description}`,
                    timestamp: Date.now()
                });
                break;

            case 'tool_debug_info':
                store.addMessage({
                    id: crypto.randomUUID(),
                    role: 'system',
                    content: `Tool calls: ${msg.payload.tool_stats?.total_executions || 0}`,
                    timestamp: Date.now(),
                    metadata: msg.payload
                });
                break;

            case 'director_intervention':
                store.addMessage({
                    id: crypto.randomUUID(),
                    role: 'system',
                    content: `[DIRECTOR] ${msg.payload.intervention?.content || 'Narrative intervention applied.'}`,
                    timestamp: Date.now(),
                    metadata: msg.payload.intervention
                });
                break;

            case 'pong':
                break;

            case 'error':
                store.addMessage({
                    id: crypto.randomUUID(),
                    role: 'system',
                    content: `Error: ${msg.payload.message}`,
                    timestamp: Date.now()
                });
                // Mark error in pipeline
                store.updatePipelineStep('intent', 'error', msg.payload.message);
                break;

            case 'session_recap_generated':
                // 新增：处理前情提要生成消息
                const recapData = {
                    id: msg.payload.recap.id,
                    sessionId: msg.payload.recap.session_id,
                    title: msg.payload.recap.title,
                    summary: msg.payload.recap.summary,
                    keyEvents: msg.payload.recap.key_events,
                    characterDevelopments: msg.payload.recap.character_developments || [],
                    startTime: msg.payload.recap.start_time,
                    endTime: msg.payload.recap.end_time,
                    createdAt: msg.payload.recap.created_at
                };
                store.addSessionRecap(recapData);

                // 添加系统消息通知
                store.addMessage({
                    id: crypto.randomUUID(),
                    role: 'system',
                    content: `📖 已生成新的前情提要: "${recapData.title}"`,
                    timestamp: Date.now()
                });
                break;

            case 'session_summary_updated':
                // 新增：处理会话概览更新消息
                const summaryData = {
                    id: msg.payload.summary.id,
                    sessionId: msg.payload.summary.session_id,
                    totalEvents: msg.payload.summary.total_events,
                    totalInteractions: msg.payload.summary.total_interactions,
                    uniqueCharactersInvolved: msg.payload.summary.unique_characters_involved,
                    locationsVisited: msg.payload.summary.locations_visited,
                    narrativeSummary: msg.payload.summary.narrative_summary,
                    emotionalArc: msg.payload.summary.emotional_arc,
                    keyThemes: msg.payload.summary.key_themes,
                    firstEventTime: msg.payload.summary.first_event_time,
                    lastEventTime: msg.payload.summary.last_event_time,
                    createdAt: msg.payload.summary.created_at,
                    updatedAt: msg.payload.summary.updated_at
                };
                store.setSessionSummary(summaryData);
                break;

            case 'initial_recaps_loaded':
                // 新增：初始化时加载已有的前情提要
                const recaps = (msg.payload.recaps || []).map((r: any) => ({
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
                break;

            case 'story_outline_updated':
                // 新增：接收故事大纲更新
                const outlineData = {
                    id: msg.payload.outline.id,
                    sessionId: msg.payload.outline.session_id,
                    title: msg.payload.outline.title,
                    theme: msg.payload.outline.theme,
                    setting: msg.payload.outline.setting,
                    mainConflict: msg.payload.outline.main_conflict,
                    acts: (msg.payload.outline.acts || []).map((act: any) => ({
                        id: act.id || `act_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`,
                        title: act.title,
                        description: act.description,
                        objectives: act.objectives || [],
                        keyScenes: act.key_scenes || act.keyScenes || []
                    })),
                    keyCharacters: msg.payload.outline.key_characters || [],
                    storyBeats: (msg.payload.outline.story_beats || []).map((beat: any) => ({
                        id: beat.id,
                        title: beat.title,
                        description: beat.description,
                        beatType: beat.beat_type || 'minor',
                        isCompleted: beat.is_completed || false,
                        triggeredAt: beat.triggered_at,
                        completionConditions: beat.completion_conditions || []
                    })),
                    currentAct: msg.payload.outline.current_act || 1,
                    createdAt: msg.payload.outline.created_at,
                    updatedAt: msg.payload.outline.updated_at
                };
                store.setStoryOutline(outlineData);
                break;

            default:
                console.log('Unhandled message type:', msg.type, msg.payload);
        }
    }

}

export const gameSocket = new GameSocket();
