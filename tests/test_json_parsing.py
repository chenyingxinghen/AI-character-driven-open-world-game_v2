import unittest

from app.core.json_parsing import extract_json_object, strip_json_code_fence


class JsonParsingTests(unittest.TestCase):
    def test_extracts_plain_json_object(self):
        self.assertEqual(extract_json_object('{"title":"钟楼"}'), {"title": "钟楼"})

    def test_extracts_fenced_json_object(self):
        text = """```json
{"title":"钟楼","acts":[1,2]}
```"""

        self.assertEqual(extract_json_object(text), {"title": "钟楼", "acts": [1, 2]})

    def test_extracts_first_embedded_json_object_without_greedy_regex(self):
        text = '说明文字 {"title":"第一段"} 后续 {"title":"第二段"}'

        self.assertEqual(extract_json_object(text), {"title": "第一段"})

    def test_returns_default_for_non_object_json(self):
        self.assertEqual(extract_json_object("[1,2]", default={"fallback": True}), {"fallback": True})

    def test_strip_json_code_fence_keeps_unfenced_text(self):
        self.assertEqual(strip_json_code_fence("plain"), "plain")


if __name__ == "__main__":
    unittest.main()
