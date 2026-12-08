import unittest

from contractseeker.yamlmini import YamlError, parse_yaml


class TestYamlScalars(unittest.TestCase):
    def test_plain_scalars(self):
        doc = parse_yaml("a: hello\nb: 42\nc: 3.14\nd: true\ne: false\nf: null\ng: ~\n")
        self.assertEqual(doc, {"a": "hello", "b": 42, "c": 3.14,
                               "d": True, "e": False, "f": None, "g": None})

    def test_quoted_scalars(self):
        doc = parse_yaml("a: 'it''s'\nb: \"line\\nbreak\"\nc: '200'\n")
        self.assertEqual(doc["a"], "it's")
        self.assertEqual(doc["b"], "line\nbreak")
        self.assertEqual(doc["c"], "200")

    def test_version_like_string_stays_string(self):
        doc = parse_yaml("version: 1.4.0\n")
        self.assertEqual(doc["version"], "1.4.0")

    def test_negative_and_exponent_numbers(self):
        doc = parse_yaml("a: -7\nb: 1.5e3\n")
        self.assertEqual(doc, {"a": -7, "b": 1500.0})

    def test_comments_stripped(self):
        doc = parse_yaml("# top comment\na: value # trailing\nb: '# not comment'\n")
        self.assertEqual(doc, {"a": "value", "b": "# not comment"})


class TestYamlStructures(unittest.TestCase):
    def test_nested_mapping(self):
        doc = parse_yaml("outer:\n  inner:\n    leaf: 1\n  other: 2\n")
        self.assertEqual(doc, {"outer": {"inner": {"leaf": 1}, "other": 2}})

    def test_sequence_of_scalars(self):
        doc = parse_yaml("items:\n  - one\n  - two\n  - 3\n")
        self.assertEqual(doc, {"items": ["one", "two", 3]})

    def test_sequence_at_key_indent(self):
        doc = parse_yaml("items:\n- one\n- two\n")
        self.assertEqual(doc, {"items": ["one", "two"]})

    def test_sequence_of_mappings(self):
        doc = parse_yaml(
            "servers:\n  - url: https://a.example.com\n  - url: https://b.example.com\n")
        self.assertEqual(doc, {"servers": [{"url": "https://a.example.com"},
                                           {"url": "https://b.example.com"}]})

    def test_mapping_in_sequence_with_nested(self):
        doc = parse_yaml(
            "params:\n"
            "  - name: id\n"
            "    in: path\n"
            "    schema:\n"
            "      type: integer\n"
            "  - name: q\n"
            "    in: query\n")
        self.assertEqual(doc["params"][0]["schema"], {"type": "integer"})
        self.assertEqual(doc["params"][1], {"name": "q", "in": "query"})

    def test_path_keys_with_braces(self):
        doc = parse_yaml("/products/{id}:\n  get:\n    operationId: getProduct\n")
        self.assertEqual(doc["/products/{id}"]["get"]["operationId"], "getProduct")

    def test_empty_value_is_null(self):
        doc = parse_yaml("a:\nb: 1\n")
        self.assertEqual(doc, {"a": None, "b": 1})

    def test_nested_sequences(self):
        doc = parse_yaml("- - 1\n  - 2\n- - 3\n")
        self.assertEqual(doc, [[1, 2], [3]])


class TestYamlFlow(unittest.TestCase):
    def test_flow_sequence(self):
        doc = parse_yaml("enum: [books, games, music]\n")
        self.assertEqual(doc, {"enum": ["books", "games", "music"]})

    def test_flow_mapping(self):
        doc = parse_yaml("schema: {type: string, format: date}\n")
        self.assertEqual(doc, {"schema": {"type": "string", "format": "date"}})

    def test_flow_nested(self):
        doc = parse_yaml("a: [{x: 1}, {y: [2, 3]}]\n")
        self.assertEqual(doc, {"a": [{"x": 1}, {"y": [2, 3]}]})

    def test_flow_quoted(self):
        doc = parse_yaml("a: ['200', \"404\"]\n")
        self.assertEqual(doc, {"a": ["200", "404"]})

    def test_empty_flow(self):
        doc = parse_yaml("a: []\nb: {}\n")
        self.assertEqual(doc, {"a": [], "b": {}})


class TestYamlBlockScalars(unittest.TestCase):
    def test_literal_block(self):
        doc = parse_yaml("desc: |\n  line one\n  line two\nnext: 1\n")
        self.assertEqual(doc["desc"], "line one\nline two\n")
        self.assertEqual(doc["next"], 1)

    def test_folded_block(self):
        doc = parse_yaml("desc: >\n  folded text\n  continues here\n\n  new paragraph\n")
        self.assertIn("folded text continues here", doc["desc"])
        self.assertIn("new paragraph", doc["desc"])


class TestYamlAnchors(unittest.TestCase):
    def test_anchor_and_alias(self):
        doc = parse_yaml("base: &b\n  type: string\nother: *b\n")
        self.assertEqual(doc["other"], {"type": "string"})

    def test_alias_is_deep_copied(self):
        doc = parse_yaml("base: &b\n  x: 1\nother: *b\n")
        doc["other"]["x"] = 99
        self.assertEqual(doc["base"]["x"], 1)

    def test_merge_key(self):
        doc = parse_yaml(
            "base: &b\n  type: object\n  required: [id]\n"
            "derived:\n  <<: *b\n  extra: true\n")
        self.assertEqual(doc["derived"]["type"], "object")
        self.assertEqual(doc["derived"]["extra"], True)

    def test_unknown_alias_raises(self):
        with self.assertRaises(YamlError):
            parse_yaml("a: *missing\n")


class TestYamlErrors(unittest.TestCase):
    def test_tab_indentation_raises(self):
        with self.assertRaises(YamlError):
            parse_yaml("a:\n\tb: 1\n")

    def test_unterminated_quote_raises(self):
        with self.assertRaises(YamlError):
            parse_yaml("a: 'oops\n")

    def test_tag_raises(self):
        with self.assertRaises(YamlError):
            parse_yaml("a: !!str 5\n")

    def test_empty_document(self):
        self.assertIsNone(parse_yaml("\n# only a comment\n"))


class TestYamlOpenApiShape(unittest.TestCase):
    def test_status_code_keys(self):
        doc = parse_yaml("responses:\n  '200':\n    description: ok\n  '404':\n    description: missing\n")
        self.assertEqual(sorted(doc["responses"].keys()), ["200", "404"])

    def test_ref_value(self):
        doc = parse_yaml("schema:\n  $ref: '#/components/schemas/Pet'\n")
        self.assertEqual(doc["schema"]["$ref"], "#/components/schemas/Pet")

    def test_url_with_colons(self):
        doc = parse_yaml("url: https://api.example.com:8443/v1\n")
        self.assertEqual(doc["url"], "https://api.example.com:8443/v1")


if __name__ == "__main__":
    unittest.main()
