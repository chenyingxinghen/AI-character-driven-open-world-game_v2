from dataclasses import dataclass


@dataclass(frozen=True)
class CharacterMatchPolicy:
    id_space_replacement: str = "_"
    exact_match_score: int = 100
    base_name_match_score: int = 90
    input_contains_score_base: int = 70
    character_contains_score_base: int = 60
    parenthetical_exact_score: int = 85
    parenthetical_contains_score: int = 65
    confident_match_threshold: int = 75
    low_confidence_match_threshold: int = 60
    parenthetical_start: str = "("
    parenthetical_end: str = ")"

    def normalize_lookup_id(self, character_name: str) -> str:
        return character_name.lower().replace(" ", self.id_space_replacement)

    def normalize_name(self, character_name: str) -> str:
        return character_name.strip().lower()

    def score(self, normalized_input: str, normalized_character_name: str) -> int:
        if normalized_input == normalized_character_name:
            return self.exact_match_score

        base_name = normalized_character_name.split(self.parenthetical_start)[0].strip()
        if normalized_input == base_name:
            return self.base_name_match_score

        if normalized_input in normalized_character_name:
            return self.input_contains_score_base + len(normalized_input)

        if normalized_character_name in normalized_input:
            return self.character_contains_score_base + len(normalized_character_name)

        parenthetical = self._parenthetical_content(normalized_character_name)
        if parenthetical:
            if normalized_input == parenthetical.strip():
                return self.parenthetical_exact_score
            if normalized_input in parenthetical:
                return self.parenthetical_contains_score

        return 0

    def is_match(self, score: int) -> bool:
        return score >= self.low_confidence_match_threshold

    def _parenthetical_content(self, normalized_character_name: str) -> str:
        if self.parenthetical_start not in normalized_character_name:
            return ""
        if self.parenthetical_end not in normalized_character_name:
            return ""
        start = normalized_character_name.find(self.parenthetical_start) + len(self.parenthetical_start)
        end = normalized_character_name.find(self.parenthetical_end)
        return normalized_character_name[start:end]
