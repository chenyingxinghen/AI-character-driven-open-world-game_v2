import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path


V2_ROOT = Path(__file__).resolve().parents[1]
if str(V2_ROOT) not in sys.path:
    sys.path.insert(0, str(V2_ROOT))

from app.services.world_lore import LoreGenerationOptions, WorldLorePolicy, WorldLoreService


class FakeTextGenerator:
    def __init__(self, output):
        self.output = output
        self.calls = []

    async def generate(self, prompt, *, system_prompt, model_type):
        self.calls.append(
            {
                "prompt": prompt,
                "system_prompt": system_prompt,
                "model_type": model_type,
            }
        )
        return self.output


class WorldLorePolicyTests(unittest.IsolatedAsyncioTestCase):
    class StubDB:
        def __init__(self):
            self.saved_lore = []

        def has_world_lore(self, session_id):
            return False

        def save_world_lore(self, **kwargs):
            self.saved_lore.append(kwargs)
            now = datetime.now(timezone.utc)
            return type(
                "LoreRow",
                (),
                {
                    "id": f"{kwargs['session_id']}-{kwargs['lore_type']}",
                    "session_id": kwargs["session_id"],
                    "lore_type": kwargs["lore_type"],
                    "title": kwargs["title"],
                    "content": kwargs["content"],
                    "inspiration": kwargs["inspiration"],
                    "generation_seed": kwargs["generation_seed"],
                    "lore_metadata": kwargs["lore_metadata"],
                    "created_at": now,
                    "updated_at": now,
                },
            )()

    def test_lore_policy_controls_fallback_lore_defaults(self):
        service = WorldLoreService(
            db=self.StubDB(),
            lore_policy=WorldLorePolicy(
                default_lore_types=("mythic_law",),
                generic_default_content="仍待玩家发现。",
                unknown_lore_title="未知传说",
                fallback_generation_seed="policy-fallback",
            ),
        )

        fallback = service._get_fallback_lore("s1")

        self.assertEqual(len(fallback), 1)
        self.assertEqual(fallback[0].lore_type, "mythic_law")
        self.assertEqual(fallback[0].title, "未知传说")
        self.assertEqual(fallback[0].content, "仍待玩家发现。")
        self.assertEqual(fallback[0].generation_seed, "policy-fallback")

    async def test_lore_policy_generation_seed_factory_is_used_for_saved_lore(self):
        db = self.StubDB()
        text_generator = FakeTextGenerator(
            '{"main_story": {"title": "钟城", "content": "所有誓言都会被记录。"}}'
        )
        service = WorldLoreService(
            db=db,
            lore_types=["main_story"],
            lore_policy=WorldLorePolicy(
                generation_seed_factory=lambda session_id, options: f"seed-{session_id}-{options.setting}"
            ),
            text_generator=text_generator,
        )

        lore = await service.generate_world_lore_for_session(
            "s1",
            LoreGenerationOptions(setting="clockpunk"),
        )

        self.assertEqual(lore[0].generation_seed, "seed-s1-clockpunk")
        self.assertEqual(db.saved_lore[0]["generation_seed"], "seed-s1-clockpunk")
        self.assertEqual(text_generator.calls[0]["model_type"], "main")

    async def test_lore_policy_controls_response_shape_model_metadata_and_default_entries(self):
        db = self.StubDB()
        text_generator = FakeTextGenerator(
            """{
                "records": [
                    {"kind": "main_story", "name": "钟城", "text": "午夜钟声记录所有誓言。"}
                ]
            }"""
        )
        service = WorldLoreService(
            db=db,
            lore_types=["main_story", "culture"],
            lore_policy=WorldLorePolicy(
                generic_default_content="仍待玩家发现。",
                generation_model_type="sub",
                entry_collection_keys=("records",),
                entry_lore_type_key="kind",
                entry_title_key="name",
                entry_content_key="text",
                metadata_options_key="policy_options",
                default_lore_entry_titles={"culture": "风俗传闻"},
                generation_seed_factory=lambda session_id, options: "policy-seed",
            ),
            text_generator=text_generator,
        )

        lore = await service.generate_world_lore_for_session(
            "s1",
            LoreGenerationOptions(setting="clockpunk", inspiration="钟声"),
        )

        self.assertEqual(text_generator.calls[0]["model_type"], "sub")
        self.assertEqual(lore[0].title, "钟城")
        self.assertEqual(lore[0].content, "午夜钟声记录所有誓言。")
        self.assertEqual(lore[1].title, "风俗传闻")
        self.assertEqual(lore[1].content, "仍待玩家发现。")
        self.assertIn("policy_options", db.saved_lore[0]["lore_metadata"])
        self.assertNotIn("options", db.saved_lore[0]["lore_metadata"])


if __name__ == "__main__":
    unittest.main()
