import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

try:
    from app.models.world import GameTime, TimeOfDay, Weather, WorldEvent
    from app.services.world import (
        DefaultWorldLocation,
        DefaultWorldEvent,
        WeatherTransitionPolicy,
        WorldDefaultLocationPolicy,
        WorldEventPolicy,
        WorldLocationGenerationPolicy,
        WorldStateMetadataPolicy,
        WorldService,
    )
except ModuleNotFoundError as exc:
    raise unittest.SkipTest(f"optional world service dependency missing: {exc.name}") from exc


class FakeTextGenerator:
    def __init__(self, output="", error=None):
        self.output = output
        self.error = error
        self.calls = []

    async def generate(self, prompt, *, system_prompt, model_type):
        self.calls.append(
            {
                "prompt": prompt,
                "system_prompt": system_prompt,
                "model_type": model_type,
            }
        )
        if self.error:
            raise self.error
        return self.output


class StubWorldDB:
    def __init__(self, game_time=None, weather="sunny", location_id="town_square"):
        self.session = SimpleNamespace(
            current_location_id=location_id,
            session_metadata={
                "game_time": (game_time or GameTime()).model_dump(),
                "weather": weather,
                "recent_event_ids": [],
            },
        )
        self.location_updates = []
        self.metadata_updates = []
        self.saved_locations = []
        self.locations = {
            location_id: SimpleNamespace(
                id=location_id,
                name="Current Location",
                description="Current location.",
                region="current_region",
                atmosphere="calm",
                connections=[],
                location_metadata={},
            )
        }

    def get_game_session(self, session_id):
        return self.session

    def update_session_location(self, session_id, location_id):
        self.location_updates.append((session_id, location_id))
        self.session.current_location_id = location_id

    def update_session_metadata(self, session_id, updates):
        self.metadata_updates.append((session_id, updates))
        self.session.session_metadata.update(updates)

    def save_location(self, **kwargs):
        self.saved_locations.append(kwargs)
        location = SimpleNamespace(
            id=kwargs["location_id"],
            name=kwargs["name"],
            description=kwargs["description"],
            region=kwargs.get("region", "unknown"),
            atmosphere=kwargs.get("atmosphere"),
            connections=kwargs.get("connections", []),
            location_metadata=kwargs.get("metadata", {}),
        )
        self.locations[location.id] = location
        return location

    def get_location(self, location_id):
        return self.locations.get(location_id)


class ScriptedRandom:
    def __init__(self, rolls, weather_choice=Weather.FOG):
        self.rolls = list(rolls)
        self.weather_choice = weather_choice
        self.choice_calls = []

    def random(self):
        if not self.rolls:
            raise AssertionError("unexpected random call")
        return self.rolls.pop(0)

    def choices(self, population, weights=None):
        self.choice_calls.append((list(population), list(weights or [])))
        return [self.weather_choice]


class WorldServicePolicyTests(unittest.TestCase):
    def test_weather_policy_and_random_source_control_time_transition(self):
        db = StubWorldDB(game_time=GameTime(hour=11, minute=50), weather="sunny")
        random_source = ScriptedRandom([0.0], weather_choice=Weather.FOG)
        policy = WeatherTransitionPolicy(
            transition_probability=1.0,
            mild_weather_weight=9,
            unsettled_weather_weight=4,
            severe_weather_weight=1,
        )
        service = WorldService(
            db=db,
            weather_policy=policy,
            random_source=random_source,
            default_events=[],
            default_locations={},
        )

        triggered = service.advance_time("s1", minutes=20)

        self.assertEqual(triggered, [])
        self.assertEqual(db.session.session_metadata["weather"], "fog")
        population, weights = random_source.choice_calls[0]
        self.assertNotIn(Weather.SUNNY, population)
        self.assertEqual(weights[population.index(Weather.CLEAR)], 9)
        self.assertEqual(weights[population.index(Weather.RAIN)], 4)
        self.assertEqual(weights[population.index(Weather.STORM)], 1)

    def test_world_events_use_injected_random_source(self):
        db = StubWorldDB(game_time=GameTime(hour=11, minute=50), weather="sunny")
        random_source = ScriptedRandom([1.0, 0.25])
        event = WorldEvent(
            id="bell_event",
            title="Bell Toll",
            description="The old bell tolls at noon.",
            trigger_probability=0.5,
            is_repeatable=True,
        )
        service = WorldService(
            db=db,
            weather_policy=WeatherTransitionPolicy(transition_probability=0.0),
            random_source=random_source,
            default_events=[event],
            default_locations={},
        )

        triggered = service.advance_time("s1", minutes=20)

        self.assertEqual([event.id for event in triggered], ["bell_event"])
        self.assertEqual(db.session.session_metadata["recent_event_ids"], ["bell_event"])
        self.assertEqual(random_source.rolls, [])

    def test_world_event_does_not_call_random_when_conditions_fail(self):
        event = WorldEvent(
            title="Market Rumor",
            description="A rumor spreads in the market.",
            trigger_location_id="market",
            trigger_probability=1.0,
        )

        def fail_random():
            raise AssertionError("random should not be called")

        triggered = event.check_trigger(
            location_id="town_square",
            time_of_day=TimeOfDay.NOON,
            weather=Weather.SUNNY,
            random_func=fail_random,
        )

        self.assertFalse(triggered)

    def test_world_event_policy_controls_default_events_and_recent_history(self):
        db = StubWorldDB(game_time=GameTime(hour=11, minute=50), weather="sunny")
        db.session.session_metadata["recent_event_ids"] = ["old", "older"]
        random_source = ScriptedRandom([1.0, 0.0])
        policy = WorldEventPolicy(
            recent_event_history_limit=2,
            default_events=(
                DefaultWorldEvent(
                    event_id="policy_bell",
                    title="Policy Bell",
                    description="A policy-defined bell rings at noon.",
                    trigger_time_of_day=TimeOfDay.NOON,
                    trigger_probability=1.0,
                    is_repeatable=True,
                ),
            ),
        )
        service = WorldService(
            db=db,
            weather_policy=WeatherTransitionPolicy(transition_probability=0.0),
            event_policy=policy,
            random_source=random_source,
            default_locations={},
        )

        triggered = service.advance_time("s1", minutes=20)

        self.assertEqual(list(service.events.keys()), ["policy_bell"])
        self.assertEqual([event.id for event in triggered], ["policy_bell"])
        self.assertEqual(db.session.session_metadata["recent_event_ids"], ["older", "policy_bell"])

    def test_world_event_policy_controls_weather_effect_key(self):
        db = StubWorldDB(game_time=GameTime(hour=11, minute=50), weather="sunny")
        random_source = ScriptedRandom([1.0, 0.0])
        service = WorldService(
            db=db,
            weather_policy=WeatherTransitionPolicy(transition_probability=0.0),
            event_policy=WorldEventPolicy(weather_change_effect_key="sky_shift"),
            random_source=random_source,
            default_events=[
                WorldEvent(
                    id="fog_bell",
                    title="Fog Bell",
                    description="A bell draws fog into the square.",
                    trigger_time_of_day=TimeOfDay.NOON,
                    trigger_probability=1.0,
                    is_repeatable=True,
                    effects={"sky_shift": "fog"},
                )
            ],
            default_locations={},
        )

        triggered = service.advance_time("s1", minutes=20)

        self.assertEqual([event.id for event in triggered], ["fog_bell"])
        self.assertEqual(db.session.session_metadata["weather"], "fog")

    def test_world_state_metadata_policy_controls_persisted_keys(self):
        db = StubWorldDB(location_id="physical_square")
        db.session.session_metadata = {
            "clock": GameTime(hour=11, minute=50).model_dump(),
            "sky": "rain",
            "seen_events": ["old"],
        }
        db.locations["physical_square"].location_metadata = {"logical_id": "story_square"}
        random_source = ScriptedRandom([1.0, 0.0])
        service = WorldService(
            db=db,
            weather_policy=WeatherTransitionPolicy(transition_probability=0.0),
            event_policy=WorldEventPolicy(recent_event_history_limit=2),
            state_metadata_policy=WorldStateMetadataPolicy(
                game_time_key="clock",
                weather_key="sky",
                recent_event_ids_key="seen_events",
                logical_location_id_key="logical_id",
                default_weather=Weather.CLEAR,
            ),
            random_source=random_source,
            default_events=[
                WorldEvent(
                    id="policy_bell",
                    title="Policy Bell",
                    description="A policy-defined bell rings at noon.",
                    trigger_time_of_day=TimeOfDay.NOON,
                    trigger_probability=1.0,
                    is_repeatable=True,
                )
            ],
            default_locations={},
        )

        location = service._location_config_from_db(db.locations["physical_square"])
        triggered = service.advance_time("s1", minutes=20)

        self.assertEqual(location.id, "story_square")
        self.assertEqual([event.id for event in triggered], ["policy_bell"])
        updates = db.metadata_updates[0][1]
        self.assertEqual(updates["sky"], "rain")
        self.assertEqual(updates["seen_events"], ["old", "policy_bell"])
        self.assertEqual(updates["clock"]["hour"], 12)
        self.assertNotIn("weather", updates)
        self.assertNotIn("recent_event_ids", updates)
        self.assertNotIn("game_time", updates)

        db.session.session_metadata["sky"] = "invalid"
        self.assertEqual(service.get_world_state_snapshot("s1").weather, Weather.CLEAR)


class WorldLocationGenerationPolicyTests(unittest.IsolatedAsyncioTestCase):
    async def test_default_location_policy_controls_static_blueprints(self):
        db = StubWorldDB(location_id="harbor_gate")
        service = WorldService(
            db=db,
            default_events=[],
            default_location_policy=WorldDefaultLocationPolicy(
                hub_location_id="harbor_gate",
                default_locations=(
                    DefaultWorldLocation(
                        id="{hub}",
                        name="Harbor Gate",
                        description="A lantern-lit gate.",
                        region="harbor",
                        connections=("moon_pier",),
                        atmosphere="briny",
                    ),
                    DefaultWorldLocation(
                        id="moon_pier",
                        name="Moon Pier",
                        description="A wet pier under pale lamps.",
                        region="harbor",
                        connections=("{hub}",),
                        lighting="moonlit",
                    ),
                ),
            ),
        )

        location = await service.get_location("s1", "moon_pier")

        self.assertEqual(location.id, "moon_pier")
        self.assertEqual(location.name, "Moon Pier")
        self.assertEqual(location.connections, ["harbor_gate"])
        self.assertEqual(location.lighting, "moonlit")
        self.assertEqual(db.saved_locations[0]["location_id"], "moon_pier")
        self.assertEqual(db.saved_locations[0]["connections"], ["harbor_gate"])
        self.assertNotIn("market", service._default_locations_data)

    def test_location_generation_policy_controls_lookup_normalization(self):
        service = object.__new__(WorldService)
        service.location_generation_policy = WorldLocationGenerationPolicy(
            lookup_movement_verbs=("walk toward",),
            lookup_trailing_punctuation_pattern=r"[!]+$",
            lookup_leading_punctuation_pattern=r"^[>]+",
        )

        self.assertEqual(service._normalize_location_name(">>>walk toward Moon Gate!!!"), "Moon Gate")

    async def test_location_generation_policy_controls_model_response_keys_and_metadata(self):
        db = StubWorldDB()
        text_generator = FakeTextGenerator(
            (
                '{"label":"Hidden Archive","text":"Dusty shelves wind beneath the plaza.",'
                '"zone":"archive_quarter","mood":"hushed","light":"amber lamps"}'
            )
        )
        service = WorldService(
            db=db,
            default_events=[],
            default_locations={},
            text_generator=text_generator,
            location_generation_policy=WorldLocationGenerationPolicy(
                generation_model_type="sub",
                generation_source_metadata_key="source_id",
                llm_generation_source="policy_llm",
                response_name_key="label",
                response_description_key="text",
                response_region_key="zone",
                response_atmosphere_key="mood",
                response_lighting_key="light",
            ),
        )

        location = await service.generate_location("s1", "Hidden Archive")

        self.assertEqual(text_generator.calls[0]["model_type"], "sub")
        self.assertEqual(location.id, "hidden_archive")
        self.assertEqual(location.name, "Hidden Archive")
        self.assertEqual(location.description, "Dusty shelves wind beneath the plaza.")
        self.assertEqual(location.region, "archive_quarter")
        self.assertEqual(location.atmosphere, "hushed")
        self.assertEqual(location.lighting, "amber lamps")
        self.assertEqual(db.saved_locations[0]["metadata"], {"source_id": "policy_llm"})
        self.assertIn("hidden_archive", db.locations["town_square"].connections)

    async def test_location_generation_policy_controls_fallback_source_and_description(self):
        db = StubWorldDB()
        service = WorldService(
            db=db,
            default_events=[],
            default_locations={},
            text_generator=FakeTextGenerator(error=RuntimeError("no model")),
            location_generation_policy=WorldLocationGenerationPolicy(
                generation_source_metadata_key="source_id",
                fallback_generation_source="policy_fallback",
                fallback_description_template="Policy fallback for {clean_name}.",
            ),
        )

        location = await service.generate_location("s1", "Hidden Archive")

        self.assertEqual(location.description, "Policy fallback for Hidden Archive.")
        self.assertEqual(db.saved_locations[0]["metadata"], {"source_id": "policy_fallback"})

    async def test_location_generation_policy_controls_generated_name_and_id(self):
        db = StubWorldDB()
        service = WorldService(
            db=db,
            default_events=[],
            default_locations={},
            text_generator=FakeTextGenerator(error=RuntimeError("no model")),
            location_generation_policy=WorldLocationGenerationPolicy(
                generated_name_title_case=False,
                generated_name_underscore_replacement=" / ",
                generated_id_space_replacement="-",
                fallback_description_template="Policy fallback for {clean_name}.",
            ),
        )

        location = await service.generate_location("s1", "Hidden Archive")
        underscored = await service.generate_location("s1", "lower_vault")

        self.assertEqual(location.id, "hidden-archive")
        self.assertEqual(location.name, "Hidden Archive")
        self.assertEqual(location.description, "Policy fallback for Hidden Archive.")
        self.assertIn("hidden-archive", db.locations["town_square"].connections)
        self.assertEqual(underscored.id, "lower_vault")
        self.assertEqual(underscored.name, "lower / vault")
        self.assertEqual(underscored.description, "Policy fallback for lower / vault.")


if __name__ == "__main__":
    unittest.main()
