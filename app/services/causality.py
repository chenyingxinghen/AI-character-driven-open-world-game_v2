from __future__ import annotations

import uuid
from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


CAUSAL_STATE_KEY = "causal_world_state"


@dataclass(frozen=True)
class CausalityPolicy:
    causal_state_metadata_key: str = CAUSAL_STATE_KEY
    metadata_effect_type_key: str = "type"
    metadata_effect_type: str = "update_session_metadata"
    metadata_updates_key: str = "updates"
    turn_count_key: str = "turn_count"
    facts_key: str = "facts"
    claims_key: str = "claims"
    beliefs_key: str = "beliefs"
    incidents_key: str = "incidents"
    help_debts_key: str = "help_debts"
    agendas_key: str = "agendas"
    active_agenda_key: str = "npc_agenda"
    mainline_ignore_streak_key: str = "mainline_ignore_streak"
    agenda_ignore_streak_key: str = "mainline_ignore_streak"
    agenda_last_action_turn_key: str = "last_action_turn"
    fact_content_key: str = "content"
    fact_source_key: str = "source"
    fact_turn_index_key: str = "turn_index"
    fact_tick_index_key: str = "tick_index"
    fact_location_id_key: str = "location_id"
    fact_metadata_key: str = "metadata"
    claim_id_key: str = "id"
    claim_speaker_id_key: str = "speaker_id"
    claim_listener_id_key: str = "listener_id"
    claim_listener_name_key: str = "listener_name"
    claim_subject_character_id_key: str = "subject_character_id"
    claim_subject_name_key: str = "subject_name"
    claim_content_key: str = "content"
    claim_normalized_content_key: str = "normalized_content"
    claim_type_key: str = "claim_type"
    claim_status_key: str = "status"
    claim_created_turn_key: str = "created_turn"
    claim_location_id_key: str = "location_id"
    claim_contradicted_by_key: str = "contradicted_by"
    claim_contradicted_turn_key: str = "contradicted_turn"
    claim_contradiction_response_key: str = "contradiction_response"
    belief_id_key: str = "id"
    belief_character_id_key: str = "character_id"
    belief_content_key: str = "content"
    belief_confidence_key: str = "confidence"
    belief_source_claim_id_key: str = "source_claim_id"
    belief_status_key: str = "status"
    belief_metadata_key: str = "metadata"
    incident_id_key: str = "id"
    incident_title_key: str = "title"
    incident_description_key: str = "description"
    incident_status_key: str = "status"
    incident_involved_character_ids_key: str = "involved_character_ids"
    incident_location_id_key: str = "location_id"
    incident_metadata_key: str = "metadata"
    help_debt_id_key: str = "id"
    help_debt_character_id_key: str = "character_id"
    help_debt_character_name_key: str = "character_name"
    help_debt_created_turn_key: str = "created_turn"
    help_debt_trigger_turn_key: str = "trigger_turn"
    help_debt_status_key: str = "status"
    help_debt_reason_key: str = "reason"
    help_debt_location_id_key: str = "location_id"
    help_debt_recalled_turn_key: str = "recalled_turn"
    default_turn_count: int = 0
    mainline_agenda_id: str = "mainline"
    default_mainline_ignore_streak: int = 0
    default_last_action_turn: int = 0
    min_mainline_ignore_streak: int = 0
    default_fact_source: str = "world"
    default_claim_type: str = "statement"
    default_claim_status: str = "active"
    default_help_debt_status: str = "pending"
    default_belief_status: str = "active"
    default_belief_confidence: float = 0.5
    default_incident_status: str = "active"
    belief_confidence_floor: float = 0.0
    belief_confidence_ceiling: float = 1.0
    claim_retention_limit: int = 25
    help_debt_retention_limit: int = 20
    fact_retention_limit: int = 50
    incident_retention_limit: int = 25
    belief_retention_limit: int = 40


class Fact(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    content: str
    source: str = "world"
    turn_index: Optional[int] = None
    tick_index: Optional[int] = None
    location_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class Claim(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    speaker_id: str
    listener_id: str
    listener_name: str
    subject_character_id: str
    subject_name: str
    content: str
    normalized_content: str
    claim_type: str = "statement"
    status: str = "active"
    created_turn: int
    location_id: Optional[str] = None
    contradicted_by: Optional[str] = None
    contradicted_turn: Optional[int] = None
    contradiction_response: Optional[str] = None


class Belief(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    character_id: str
    content: str
    confidence: float = 0.5
    source_claim_id: Optional[str] = None
    status: str = "active"
    metadata: Dict[str, Any] = Field(default_factory=dict)


class Incident(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    title: str
    description: str
    status: str = "active"
    involved_character_ids: List[str] = Field(default_factory=list)
    location_id: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class Debt(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    character_id: str
    character_name: str
    created_turn: int
    trigger_turn: int
    status: str = "pending"
    reason: str
    location_id: Optional[str] = None
    recalled_turn: Optional[int] = None


class Agenda(BaseModel):
    id: str = "mainline"
    mainline_ignore_streak: int = 0
    last_action_turn: int = 0
    last_actor_id: Optional[str] = None
    last_beat_title: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class CausalWorldState(BaseModel):
    turn_count: int = 0
    facts: List[Dict[str, Any]] = Field(default_factory=list)
    claims: List[Dict[str, Any]] = Field(default_factory=list)
    beliefs: List[Dict[str, Any]] = Field(default_factory=list)
    incidents: List[Dict[str, Any]] = Field(default_factory=list)
    help_debts: List[Dict[str, Any]] = Field(default_factory=list)
    agendas: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    mainline_ignore_streak: int = 0
    npc_agenda: Dict[str, Any] = Field(default_factory=dict)


class CausalityService:
    """Structured facade for persistent causal state stored in session metadata."""

    CLAIM_LIMIT = CausalityPolicy.claim_retention_limit
    HELP_DEBT_LIMIT = CausalityPolicy.help_debt_retention_limit
    FACT_LIMIT = CausalityPolicy.fact_retention_limit
    INCIDENT_LIMIT = CausalityPolicy.incident_retention_limit
    BELIEF_LIMIT = CausalityPolicy.belief_retention_limit
    INCIDENT_DEDUPE_METADATA_KEY = "dedupe_key"

    def __init__(self, policy: Optional[CausalityPolicy] = None):
        self.policy = policy or CausalityPolicy()

    def load_state(self, db: Any, session_id: str) -> Dict[str, Any]:
        metadata = self._session_metadata(db, session_id)
        raw = metadata.get(self.policy.causal_state_metadata_key) or {}
        state = deepcopy(raw) if isinstance(raw, dict) else {}
        return self.normalize_state(state)

    def normalize_state(self, state: Dict[str, Any]) -> Dict[str, Any]:
        state.setdefault(self.policy.turn_count_key, self.policy.default_turn_count)
        state.setdefault(self.policy.facts_key, [])
        state.setdefault(self.policy.claims_key, [])
        state.setdefault(self.policy.beliefs_key, [])
        state.setdefault(self.policy.incidents_key, [])
        state.setdefault(self.policy.help_debts_key, [])
        state.setdefault(self.policy.agendas_key, {})

        agenda_id = self.policy.mainline_agenda_id
        agendas = state.setdefault(self.policy.agendas_key, {})
        mainline_agenda = dict(agendas.get(agenda_id) or {})
        legacy_agenda = dict(state.get(self.policy.active_agenda_key) or {})
        mainline_agenda = {**legacy_agenda, **mainline_agenda}
        mainline_agenda.setdefault(
            self.policy.agenda_ignore_streak_key,
            self._int_default(
                state.get(self.policy.mainline_ignore_streak_key),
                mainline_agenda.get(self.policy.agenda_ignore_streak_key),
                self.policy.default_mainline_ignore_streak,
            ),
        )
        mainline_agenda.setdefault(
            self.policy.agenda_last_action_turn_key,
            self._int_default(
                mainline_agenda.get(self.policy.agenda_last_action_turn_key),
                self.policy.default_last_action_turn,
            ),
        )

        agendas[agenda_id] = mainline_agenda
        state[self.policy.active_agenda_key] = mainline_agenda
        state[self.policy.mainline_ignore_streak_key] = self._int_default(
            mainline_agenda.get(self.policy.agenda_ignore_streak_key),
            self.policy.default_mainline_ignore_streak,
        )
        return state

    def advance_turn(self, state: Dict[str, Any]) -> int:
        turn_index = int(state.get(self.policy.turn_count_key) or 0) + 1
        state[self.policy.turn_count_key] = turn_index
        return turn_index

    def claims(self, state: Dict[str, Any]) -> List[Dict[str, Any]]:
        return state.setdefault(self.policy.claims_key, [])

    def help_debts(self, state: Dict[str, Any]) -> List[Dict[str, Any]]:
        return state.setdefault(self.policy.help_debts_key, [])

    def beliefs(self, state: Dict[str, Any]) -> List[Dict[str, Any]]:
        return state.setdefault(self.policy.beliefs_key, [])

    def incidents(self, state: Dict[str, Any]) -> List[Dict[str, Any]]:
        return state.setdefault(self.policy.incidents_key, [])

    def mainline_agenda(self, state: Dict[str, Any]) -> Dict[str, Any]:
        self.normalize_state(state)
        return state[self.policy.agendas_key][self.policy.mainline_agenda_id]

    def get_mainline_ignore_streak(self, state: Dict[str, Any]) -> int:
        return int(self.mainline_agenda(state).get(self.policy.agenda_ignore_streak_key) or 0)

    def set_mainline_ignore_streak(self, state: Dict[str, Any], value: int) -> None:
        agenda = self.mainline_agenda(state)
        agenda[self.policy.agenda_ignore_streak_key] = max(self.policy.min_mainline_ignore_streak, value)
        state[self.policy.mainline_ignore_streak_key] = agenda[self.policy.agenda_ignore_streak_key]
        state[self.policy.active_agenda_key] = agenda

    def add_fact(
        self,
        state: Dict[str, Any],
        content: str,
        source: Optional[str] = None,
        turn_index: Optional[int] = None,
        tick_index: Optional[int] = None,
        location_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        raw_fact = Fact(
            content=content,
            source=self.policy.default_fact_source if source is None else source,
            turn_index=turn_index,
            tick_index=tick_index,
            location_id=location_id,
            metadata=metadata or {},
        ).model_dump()
        fact = {
            self.policy.fact_content_key: raw_fact["content"],
            self.policy.fact_source_key: raw_fact["source"],
            self.policy.fact_turn_index_key: raw_fact["turn_index"],
            self.policy.fact_tick_index_key: raw_fact["tick_index"],
            self.policy.fact_location_id_key: raw_fact["location_id"],
            self.policy.fact_metadata_key: raw_fact["metadata"],
        }
        state.setdefault(self.policy.facts_key, []).append(fact)
        return fact

    def append_claim(
        self,
        state: Dict[str, Any],
        speaker_id: str,
        listener_id: str,
        listener_name: str,
        subject_character_id: str,
        subject_name: str,
        content: str,
        normalized_content: str,
        claim_type: Optional[str],
        created_turn: int,
        location_id: Optional[str],
    ) -> Dict[str, Any]:
        raw_claim = Claim(
            speaker_id=speaker_id,
            listener_id=listener_id,
            listener_name=listener_name,
            subject_character_id=subject_character_id,
            subject_name=subject_name,
            content=content,
            normalized_content=normalized_content,
            claim_type=self.policy.default_claim_type if claim_type is None else claim_type,
            status=self.policy.default_claim_status,
            created_turn=created_turn,
            location_id=location_id,
        ).model_dump()
        claim = {
            self.policy.claim_id_key: raw_claim["id"],
            self.policy.claim_speaker_id_key: raw_claim["speaker_id"],
            self.policy.claim_listener_id_key: raw_claim["listener_id"],
            self.policy.claim_listener_name_key: raw_claim["listener_name"],
            self.policy.claim_subject_character_id_key: raw_claim["subject_character_id"],
            self.policy.claim_subject_name_key: raw_claim["subject_name"],
            self.policy.claim_content_key: raw_claim["content"],
            self.policy.claim_normalized_content_key: raw_claim["normalized_content"],
            self.policy.claim_type_key: raw_claim["claim_type"],
            self.policy.claim_status_key: raw_claim["status"],
            self.policy.claim_created_turn_key: raw_claim["created_turn"],
            self.policy.claim_location_id_key: raw_claim["location_id"],
            self.policy.claim_contradicted_by_key: raw_claim["contradicted_by"],
            self.policy.claim_contradicted_turn_key: raw_claim["contradicted_turn"],
            self.policy.claim_contradiction_response_key: raw_claim["contradiction_response"],
        }
        self.claims(state).append(claim)
        return claim

    def append_help_debt(
        self,
        state: Dict[str, Any],
        character_id: str,
        character_name: str,
        created_turn: int,
        trigger_turn: int,
        reason: str,
        location_id: Optional[str],
    ) -> Dict[str, Any]:
        raw_debt = Debt(
            character_id=character_id,
            character_name=character_name,
            created_turn=created_turn,
            trigger_turn=trigger_turn,
            status=self.policy.default_help_debt_status,
            reason=reason,
            location_id=location_id,
        ).model_dump()
        debt = {
            self.policy.help_debt_id_key: raw_debt["id"],
            self.policy.help_debt_character_id_key: raw_debt["character_id"],
            self.policy.help_debt_character_name_key: raw_debt["character_name"],
            self.policy.help_debt_created_turn_key: raw_debt["created_turn"],
            self.policy.help_debt_trigger_turn_key: raw_debt["trigger_turn"],
            self.policy.help_debt_status_key: raw_debt["status"],
            self.policy.help_debt_reason_key: raw_debt["reason"],
            self.policy.help_debt_location_id_key: raw_debt["location_id"],
            self.policy.help_debt_recalled_turn_key: raw_debt["recalled_turn"],
        }
        self.help_debts(state).append(debt)
        return debt

    def append_belief(
        self,
        state: Dict[str, Any],
        character_id: str,
        content: str,
        confidence: Optional[float] = None,
        source_claim_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Record what a character now believes, or reinforce an identical existing belief."""
        beliefs = self.beliefs(state)
        existing = self._find_belief(beliefs, character_id, content)
        resolved_confidence = self._clamp_confidence(
            self.policy.default_belief_confidence if confidence is None else confidence
        )
        if existing is not None:
            existing[self.policy.belief_confidence_key] = self._clamp_confidence(
                max(
                    float(existing.get(self.policy.belief_confidence_key) or 0.0),
                    resolved_confidence,
                )
            )
            existing[self.policy.belief_status_key] = self.policy.default_belief_status
            if source_claim_id:
                existing[self.policy.belief_source_claim_id_key] = source_claim_id
            if metadata:
                merged = dict(existing.get(self.policy.belief_metadata_key) or {})
                merged.update(metadata)
                existing[self.policy.belief_metadata_key] = merged
            return existing

        raw_belief = Belief(
            character_id=character_id,
            content=content,
            confidence=resolved_confidence,
            source_claim_id=source_claim_id,
            status=self.policy.default_belief_status,
            metadata=metadata or {},
        ).model_dump()
        belief = {
            self.policy.belief_id_key: raw_belief["id"],
            self.policy.belief_character_id_key: raw_belief["character_id"],
            self.policy.belief_content_key: raw_belief["content"],
            self.policy.belief_confidence_key: raw_belief["confidence"],
            self.policy.belief_source_claim_id_key: raw_belief["source_claim_id"],
            self.policy.belief_status_key: raw_belief["status"],
            self.policy.belief_metadata_key: raw_belief["metadata"],
        }
        beliefs.append(belief)
        return belief

    def adjust_beliefs_for_claim(
        self,
        state: Dict[str, Any],
        source_claim_id: str,
        delta: float,
        status: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        """Shift confidence of every belief derived from a claim, e.g. once it is contradicted."""
        if not source_claim_id:
            return []
        adjusted: List[Dict[str, Any]] = []
        for belief in self.beliefs(state):
            if not isinstance(belief, dict):
                continue
            if belief.get(self.policy.belief_source_claim_id_key) != source_claim_id:
                continue
            current = float(belief.get(self.policy.belief_confidence_key) or 0.0)
            belief[self.policy.belief_confidence_key] = self._clamp_confidence(current + delta)
            if status:
                belief[self.policy.belief_status_key] = status
            adjusted.append(belief)
        return adjusted

    def append_incident(
        self,
        state: Dict[str, Any],
        title: str,
        description: str,
        involved_character_ids: Optional[List[str]] = None,
        location_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        dedupe_key: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        """Open a brewing incident. Returns None when ``dedupe_key`` matches an active incident."""
        incidents = self.incidents(state)
        if dedupe_key and self._find_active_incident(incidents, dedupe_key):
            return None

        resolved_metadata = dict(metadata or {})
        if dedupe_key:
            resolved_metadata.setdefault(self.INCIDENT_DEDUPE_METADATA_KEY, dedupe_key)

        raw_incident = Incident(
            title=title,
            description=description,
            status=self.policy.default_incident_status,
            involved_character_ids=list(involved_character_ids or []),
            location_id=location_id,
            metadata=resolved_metadata,
        ).model_dump()
        incident = {
            self.policy.incident_id_key: raw_incident["id"],
            self.policy.incident_title_key: raw_incident["title"],
            self.policy.incident_description_key: raw_incident["description"],
            self.policy.incident_status_key: raw_incident["status"],
            self.policy.incident_involved_character_ids_key: raw_incident["involved_character_ids"],
            self.policy.incident_location_id_key: raw_incident["location_id"],
            self.policy.incident_metadata_key: raw_incident["metadata"],
        }
        incidents.append(incident)
        return incident

    def _find_belief(
        self,
        beliefs: List[Dict[str, Any]],
        character_id: str,
        content: str,
    ) -> Optional[Dict[str, Any]]:
        normalized = self._normalize(content)
        for belief in beliefs:
            if not isinstance(belief, dict):
                continue
            if belief.get(self.policy.belief_character_id_key) != character_id:
                continue
            if self._normalize(belief.get(self.policy.belief_content_key) or "") == normalized:
                return belief
        return None

    def _find_active_incident(
        self,
        incidents: List[Dict[str, Any]],
        dedupe_key: str,
    ) -> Optional[Dict[str, Any]]:
        for incident in incidents:
            if not isinstance(incident, dict):
                continue
            if incident.get(self.policy.incident_status_key, self.policy.default_incident_status) != (
                self.policy.default_incident_status
            ):
                continue
            metadata = incident.get(self.policy.incident_metadata_key) or {}
            if isinstance(metadata, dict) and metadata.get(self.INCIDENT_DEDUPE_METADATA_KEY) == dedupe_key:
                return incident
        return None

    def _clamp_confidence(self, value: float) -> float:
        return max(
            self.policy.belief_confidence_floor,
            min(self.policy.belief_confidence_ceiling, float(value)),
        )

    @staticmethod
    def _normalize(text: str) -> str:
        return " ".join(str(text or "").lower().split())

    def finalize_state(self, state: Dict[str, Any]) -> Dict[str, Any]:
        self.normalize_state(state)
        state[self.policy.claims_key] = self._retain_tail(
            state.get(self.policy.claims_key),
            self.policy.claim_retention_limit,
        )
        state[self.policy.help_debts_key] = self._retain_tail(
            state.get(self.policy.help_debts_key),
            self.policy.help_debt_retention_limit,
        )
        state[self.policy.facts_key] = self._retain_tail(
            state.get(self.policy.facts_key),
            self.policy.fact_retention_limit,
        )
        state[self.policy.incidents_key] = self._retain_tail(
            state.get(self.policy.incidents_key),
            self.policy.incident_retention_limit,
        )
        state[self.policy.beliefs_key] = self._retain_tail(
            state.get(self.policy.beliefs_key),
            self.policy.belief_retention_limit,
        )
        return state

    def metadata_effect(self, state: Dict[str, Any]) -> Dict[str, Any]:
        return {
            self.policy.metadata_effect_type_key: self.policy.metadata_effect_type,
            self.policy.metadata_updates_key: {
                self.policy.causal_state_metadata_key: self.finalize_state(state),
            },
        }

    def _session_metadata(self, db: Any, session_id: str) -> Dict[str, Any]:
        if not db or not hasattr(db, "get_game_session"):
            return {}
        session = db.get_game_session(session_id)
        return dict(getattr(session, "session_metadata", None) or {}) if session else {}

    @staticmethod
    def _int_default(*values: Any) -> int:
        for value in values:
            if value is not None:
                return int(value)
        return 0

    @staticmethod
    def _retain_tail(values: Any, limit: int) -> List[Dict[str, Any]]:
        items = list(values or [])
        if limit <= 0:
            return []
        return items[-limit:]
