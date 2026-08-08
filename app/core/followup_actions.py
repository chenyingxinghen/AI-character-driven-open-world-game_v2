CONTINUE_SUB_ACTION = "continue_sub_action"
SUGGEST_OBSERVATION = "suggest_observation"
SUGGEST_DIALOGUE = "suggest_dialogue"
SUGGEST_MOVEMENT = "suggest_movement"
SUGGEST_GUIDANCE = "suggest_guidance"
SUGGEST_STATUS = "suggest_status"
SUGGEST_RELATIONSHIP = "suggest_relationship"

INTENT_BY_FOLLOWUP_ACTION = {
    SUGGEST_OBSERVATION: ("question", "observation"),
    SUGGEST_DIALOGUE: ("speech", "dialogue"),
    SUGGEST_MOVEMENT: ("action", "movement"),
    SUGGEST_GUIDANCE: ("question", "guidance_request"),
    SUGGEST_STATUS: ("question", "character_status"),
    SUGGEST_RELATIONSHIP: ("question", "relationship_query"),
}
