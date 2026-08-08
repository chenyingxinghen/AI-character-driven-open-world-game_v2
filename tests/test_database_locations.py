import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.services.database import DatabaseDefaultsPolicy, DatabaseService


class DatabaseLocationIsolationTests(unittest.TestCase):
    def setUp(self):
        fd, temp_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        self.temp_path = temp_path
        self.db_url = f"sqlite:///{Path(temp_path).as_posix()}"
        self.previous_instance = DatabaseService._instance
        DatabaseService._instance = None
        self.db = DatabaseService.get_instance(self.db_url)

    def tearDown(self):
        if DatabaseService._instance is not None:
            DatabaseService._instance.engine.dispose()
        DatabaseService._instance = self.previous_instance
        try:
            os.remove(self.temp_path)
        except FileNotFoundError:
            pass

    def test_locations_with_same_logical_id_are_scoped_by_session(self):
        first = self.db.save_location(
            session_id="s1",
            location_id="town_square",
            name="Session One Square",
            description="The first session owns this square.",
            connections=["market"],
        )
        second = self.db.save_location(
            session_id="s2",
            location_id="town_square",
            name="Session Two Square",
            description="The second session owns a different square.",
            connections=["harbor"],
        )

        first_lookup = self.db.get_location_for_session("s1", "town_square")
        second_lookup = self.db.get_location_for_session("s2", "town_square")

        self.assertEqual(first_lookup.id, first.id)
        self.assertEqual(second_lookup.id, second.id)
        self.assertNotEqual(first_lookup.id, second_lookup.id)
        self.assertEqual(first_lookup.description, "The first session owns this square.")
        self.assertEqual(second_lookup.description, "The second session owns a different square.")
        self.assertEqual(first_lookup.connections, ["market"])
        self.assertEqual(second_lookup.connections, ["harbor"])

    def test_characters_with_same_logical_id_are_scoped_by_session(self):
        first = self.db.save_character(
            session_id="s1",
            character_id="guard",
            name="First Guard",
            archetype_id="guard",
            description="The first session guard.",
            current_location_id="gate",
        )
        second = self.db.save_character(
            session_id="s2",
            character_id="guard",
            name="Second Guard",
            archetype_id="guard",
            description="The second session guard.",
            current_location_id="dock",
        )

        first_lookup = self.db.get_character_by_id_for_session("guard", "s1")
        second_lookup = self.db.get_character_by_id_for_session("guard", "s2")
        updated_second = self.db.update_character_location("guard", "s2", "harbor")

        self.assertEqual(first_lookup.id, first.id)
        self.assertEqual(second_lookup.id, second.id)
        self.assertNotEqual(first_lookup.id, second_lookup.id)
        self.assertEqual(first_lookup.description, "The first session guard.")
        self.assertEqual(second_lookup.description, "The second session guard.")
        self.assertEqual(first_lookup.current_location_id, "gate")
        self.assertEqual(updated_second.current_location_id, "harbor")

    def test_defaults_policy_controls_logical_id_metadata_keys(self):
        self.db.defaults_policy = DatabaseDefaultsPolicy(
            logical_location_id_key="policy_location_key",
            logical_character_id_key="policy_character_key",
        )

        self.db.save_location(
            session_id="s1",
            location_id="gate",
            name="First Gate",
            description="The first gate.",
        )
        scoped_location = self.db.save_location(
            session_id="s2",
            location_id="gate",
            name="Second Gate",
            description="The second gate.",
        )
        self.db.save_character(
            session_id="s1",
            character_id="guard",
            name="First Guard",
            archetype_id="guard",
            description="The first guard.",
        )
        scoped_character = self.db.save_character(
            session_id="s2",
            character_id="guard",
            name="Second Guard",
            archetype_id="guard",
            description="The second guard.",
        )

        self.assertEqual(scoped_location.location_metadata["policy_location_key"], "gate")
        self.assertNotIn("logical_location_id", scoped_location.location_metadata)
        self.assertEqual(scoped_character.char_metadata["policy_character_key"], "guard")
        self.assertNotIn("logical_character_id", scoped_character.char_metadata)
        self.assertEqual(self.db.get_location_for_session("s2", "gate").id, scoped_location.id)
        self.assertEqual(
            self.db.get_character_by_id_for_session("guard", "s2").id,
            scoped_character.id,
        )

    def test_character_memories_about_filters_by_session_and_related_character(self):
        matching = self.db.save_memory(
            character_id="elder",
            session_id="s1",
            content="The elder remembers the player asking about the bell.",
            related_character_ids=["player"],
        )
        self.db.save_memory(
            character_id="elder",
            session_id="s1",
            content="The elder remembers the merchant.",
            related_character_ids=["merchant"],
        )
        self.db.save_memory(
            character_id="elder",
            session_id="s2",
            content="Another session should not leak in.",
            related_character_ids=["player"],
        )

        results = self.db.get_character_memories_about(
            character_id="elder",
            target_character_id="player",
            session_id="s1",
        )

        self.assertEqual([memory.id for memory in results], [matching.id])

    def test_defaults_policy_controls_persisted_defaults(self):
        self.db.defaults_policy = DatabaseDefaultsPolicy(
            default_session_name="Policy Adventure",
            default_game_mode="guided",
            default_location_region="policy-region",
            default_memory_type="semantic",
            default_memory_importance=0.8,
            default_memory_emotional_intensity=0.7,
            default_intervention_effectiveness=0.4,
            default_story_event_impact_level=6,
            default_story_beat_type="major",
            default_story_beat_completed=True,
        )

        session = self.db.create_game_session("player", "policy-session")
        location = self.db.save_location(
            session_id="policy-session",
            location_id="policy-location",
            name="Policy Location",
            description="A location using configured defaults.",
        )
        memory = self.db.save_memory(
            character_id="elder",
            session_id="policy-session",
            content="A configured default memory.",
        )
        intervention = self.db.save_intervention(
            session_id="policy-session",
            intervention_type="hint",
            content="A configured default intervention.",
        )
        event = self.db.save_story_event(
            session_id="policy-session",
            event_type="world_event",
            description="A configured default story event.",
        )
        beat = self.db.save_story_beat(
            session_id="policy-session",
            title="Policy Beat",
            description="A configured default beat.",
        )

        self.assertEqual(session.session_name, "Policy Adventure")
        self.assertEqual(session.game_mode, "guided")
        self.assertEqual(location.region, "policy-region")
        self.assertEqual(memory.memory_type, "semantic")
        self.assertEqual(memory.importance, 0.8)
        self.assertEqual(memory.emotional_intensity, 0.7)
        self.assertEqual(intervention.effectiveness, 0.4)
        self.assertEqual(event.impact_level, 6)
        self.assertEqual(beat.beat_type, "major")
        self.assertTrue(beat.is_completed)

    def test_defaults_policy_controls_limits_and_memory_strength_clamp(self):
        self.db.defaults_policy = DatabaseDefaultsPolicy(
            default_character_memory_limit=1,
            default_character_memories_about_limit=1,
            min_memory_strength=0.2,
            max_memory_strength=0.6,
            default_intervention_limit=1,
            default_story_event_limit=1,
            default_include_completed_story_beats=False,
            default_recap_limit=1,
        )
        session_id = "policy-limits"

        first_memory = self.db.save_memory(
            character_id="elder",
            session_id=session_id,
            content="First memory.",
            related_character_ids=["player"],
        )
        second_memory = self.db.save_memory(
            character_id="elder",
            session_id=session_id,
            content="Second memory.",
            related_character_ids=["player"],
        )
        self.db.update_memory_strength(first_memory.id, 0.9)
        self.db.update_memory_strength(second_memory.id, 0.1)

        memories = self.db.get_character_memories("elder", session_id, limit=10)
        memory_strengths = {memory.id: memory.current_strength for memory in memories}

        self.assertEqual(memory_strengths[first_memory.id], 0.6)
        self.assertEqual(memory_strengths[second_memory.id], 0.2)
        self.assertEqual(len(self.db.get_character_memories("elder", session_id)), 1)
        self.assertEqual(
            len(self.db.get_character_memories_about("elder", "player", session_id)),
            1,
        )

        self.db.save_intervention(session_id, "hint", "First intervention.")
        self.db.save_intervention(session_id, "hint", "Second intervention.")
        self.db.save_story_event(session_id, "world_event", "First event.")
        self.db.save_story_event(session_id, "world_event", "Second event.")
        self.db.save_story_beat(session_id, "Active Beat", "Still active.", is_completed=False)
        self.db.save_story_beat(session_id, "Done Beat", "Already done.", is_completed=True)

        start_time = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.db.create_session_recap(
            session_id=session_id,
            title="First Recap",
            summary="First summary.",
            key_events=[],
            character_developments=[],
            start_time=start_time,
            end_time=start_time + timedelta(minutes=1),
        )
        self.db.create_session_recap(
            session_id=session_id,
            title="Second Recap",
            summary="Second summary.",
            key_events=[],
            character_developments=[],
            start_time=start_time + timedelta(minutes=2),
            end_time=start_time + timedelta(minutes=3),
        )

        self.assertEqual(len(self.db.get_interventions(session_id)), 1)
        self.assertEqual(len(self.db.get_session_events(session_id)), 1)
        self.assertEqual(
            [beat.title for beat in self.db.get_session_story_beats(session_id)],
            ["Active Beat"],
        )
        self.assertEqual(len(self.db.get_session_recaps(session_id)), 1)


if __name__ == "__main__":
    unittest.main()
