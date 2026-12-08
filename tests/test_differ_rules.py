import copy
import unittest

from contractseeker.differ import diff_specs


def make_spec(paths=None, components=None, version="1.0.0", **extra):
    doc = {
        "openapi": "3.0.3",
        "info": {"title": "Test API", "version": version},
        "paths": paths or {},
    }
    if components:
        doc["components"] = components
    doc.update(extra)
    return doc


def op(response_schema=None, status="200", **kw):
    operation = {"responses": {status: {"description": "ok"}}}
    if response_schema is not None:
        operation["responses"][status]["content"] = {
            "application/json": {"schema": response_schema}
        }
    operation.update(kw)
    return operation


def obj(props, required=None):
    schema = {"type": "object", "properties": props}
    if required is not None:
        schema["required"] = required
    return schema


def rules_of(result, severity=None):
    return [f.rule for f in result.findings
            if severity is None or f.severity == severity]


class TestPathsAndOperations(unittest.TestCase):
    def test_path_removed_breaking(self):
        old = make_spec({"/a": {"get": op()}, "/b": {"get": op()}})
        new = make_spec({"/a": {"get": op()}})
        result = diff_specs(old, new)
        self.assertIn("CS-001", rules_of(result, "breaking"))

    def test_operation_removed_breaking(self):
        old = make_spec({"/a": {"get": op(), "delete": op()}})
        new = make_spec({"/a": {"get": op()}})
        result = diff_specs(old, new)
        self.assertIn("CS-002", rules_of(result, "breaking"))

    def test_path_added_info(self):
        old = make_spec({"/a": {"get": op()}})
        new = make_spec({"/a": {"get": op()}, "/b": {"get": op()}})
        result = diff_specs(old, new)
        self.assertIn("CS-003", rules_of(result, "info"))
        self.assertFalse(result.has_breaking)

    def test_operation_added_info(self):
        old = make_spec({"/a": {"get": op()}})
        new = make_spec({"/a": {"get": op(), "post": op()}})
        result = diff_specs(old, new)
        self.assertIn("CS-004", rules_of(result, "info"))

    def test_identical_specs_no_findings(self):
        spec = make_spec({"/a": {"get": op(obj({"x": {"type": "string"}}))}})
        result = diff_specs(copy.deepcopy(spec), copy.deepcopy(spec))
        self.assertEqual(result.findings, [])
        self.assertEqual(result.verdict(), "NO BREAKING CHANGES")

    def test_path_param_renamed_info_not_breaking(self):
        old = make_spec({"/users/{id}": {"get": op()}})
        new = make_spec({"/users/{userId}": {"get": op()}})
        result = diff_specs(old, new)
        self.assertIn("CS-005", rules_of(result, "info"))
        self.assertNotIn("CS-001", rules_of(result))

    def test_operation_id_changed_warning(self):
        old = make_spec({"/a": {"get": op(operationId="getA")}})
        new = make_spec({"/a": {"get": op(operationId="fetchA")}})
        result = diff_specs(old, new)
        self.assertIn("CS-048", rules_of(result, "warning"))

    def test_operation_deprecated_warning(self):
        old = make_spec({"/a": {"get": op()}})
        new = make_spec({"/a": {"get": op(deprecated=True)}})
        result = diff_specs(old, new)
        self.assertIn("CS-044", rules_of(result, "warning"))


class TestParameters(unittest.TestCase):
    def _spec_with_param(self, param):
        return make_spec({"/a": {"get": op(parameters=[param])}})

    def test_required_param_removed_breaking(self):
        old = self._spec_with_param({"name": "q", "in": "query", "required": True,
                                     "schema": {"type": "string"}})
        new = make_spec({"/a": {"get": op()}})
        result = diff_specs(old, new)
        self.assertIn("CS-006", rules_of(result, "breaking"))

    def test_optional_param_removed_warning(self):
        old = self._spec_with_param({"name": "q", "in": "query", "required": False,
                                     "schema": {"type": "string"}})
        new = make_spec({"/a": {"get": op()}})
        result = diff_specs(old, new)
        self.assertIn("CS-006", rules_of(result, "warning"))
        self.assertFalse(result.has_breaking)

    def test_new_required_param_breaking(self):
        old = make_spec({"/a": {"get": op()}})
        new = self._spec_with_param({"name": "q", "in": "query", "required": True,
                                     "schema": {"type": "string"}})
        result = diff_specs(old, new)
        self.assertIn("CS-007", rules_of(result, "breaking"))

    def test_new_optional_param_info(self):
        old = make_spec({"/a": {"get": op()}})
        new = self._spec_with_param({"name": "q", "in": "query", "required": False,
                                     "schema": {"type": "string"}})
        result = diff_specs(old, new)
        self.assertIn("CS-008", rules_of(result, "info"))
        self.assertFalse(result.has_breaking)

    def test_param_became_required_breaking(self):
        old = self._spec_with_param({"name": "q", "in": "query", "required": False,
                                     "schema": {"type": "string"}})
        new = self._spec_with_param({"name": "q", "in": "query", "required": True,
                                     "schema": {"type": "string"}})
        result = diff_specs(old, new)
        self.assertIn("CS-009", rules_of(result, "breaking"))

    def test_param_became_optional_info(self):
        old = self._spec_with_param({"name": "q", "in": "query", "required": True,
                                     "schema": {"type": "string"}})
        new = self._spec_with_param({"name": "q", "in": "query", "required": False,
                                     "schema": {"type": "string"}})
        result = diff_specs(old, new)
        self.assertIn("CS-010", rules_of(result, "info"))

    def test_param_location_changed_breaking(self):
        old = self._spec_with_param({"name": "tok", "in": "header", "required": True,
                                     "schema": {"type": "string"}})
        new = self._spec_with_param({"name": "tok", "in": "query", "required": True,
                                     "schema": {"type": "string"}})
        result = diff_specs(old, new)
        self.assertIn("CS-011", rules_of(result, "breaking"))
        self.assertNotIn("CS-006", rules_of(result))

    def test_param_type_narrowed_breaking(self):
        old = self._spec_with_param({"name": "n", "in": "query", "required": False,
                                     "schema": {"type": "number"}})
        new = self._spec_with_param({"name": "n", "in": "query", "required": False,
                                     "schema": {"type": "integer"}})
        result = diff_specs(old, new)
        self.assertIn("CS-027", rules_of(result, "breaking"))

    def test_path_level_parameters_inherited(self):
        old = make_spec({"/a": {"parameters": [
            {"name": "q", "in": "query", "required": True, "schema": {"type": "string"}}],
            "get": op()}})
        new = make_spec({"/a": {"get": op()}})
        result = diff_specs(old, new)
        self.assertIn("CS-006", rules_of(result, "breaking"))


class TestRequestBody(unittest.TestCase):
    def _post(self, body):
        operation = op()
        if body is not None:
            operation["requestBody"] = body
        return make_spec({"/a": {"post": operation}})

    def _body(self, schema, required=True):
        return {"required": required,
                "content": {"application/json": {"schema": schema}}}

    def test_required_body_added_breaking(self):
        old = self._post(None)
        new = self._post(self._body(obj({"x": {"type": "string"}})))
        result = diff_specs(old, new)
        self.assertIn("CS-012", rules_of(result, "breaking"))

    def test_optional_body_added_info(self):
        old = self._post(None)
        new = self._post(self._body(obj({"x": {"type": "string"}}), required=False))
        result = diff_specs(old, new)
        self.assertIn("CS-012", rules_of(result, "info"))

    def test_required_body_removed_breaking(self):
        old = self._post(self._body(obj({"x": {"type": "string"}})))
        new = self._post(None)
        result = diff_specs(old, new)
        self.assertIn("CS-013", rules_of(result, "breaking"))

    def test_body_became_required_breaking(self):
        old = self._post(self._body(obj({"x": {"type": "string"}}), required=False))
        new = self._post(self._body(obj({"x": {"type": "string"}}), required=True))
        result = diff_specs(old, new)
        self.assertIn("CS-014", rules_of(result, "breaking"))

    def test_body_became_optional_info(self):
        old = self._post(self._body(obj({"x": {"type": "string"}}), required=True))
        new = self._post(self._body(obj({"x": {"type": "string"}}), required=False))
        result = diff_specs(old, new)
        self.assertIn("CS-015", rules_of(result, "info"))

    def test_request_media_type_removed_breaking(self):
        old_body = {"required": True, "content": {
            "application/json": {"schema": obj({"x": {"type": "string"}})},
            "application/xml": {"schema": obj({"x": {"type": "string"}})}}}
        new_body = self._body(obj({"x": {"type": "string"}}))
        result = diff_specs(self._post(old_body), self._post(new_body))
        self.assertIn("CS-016", rules_of(result, "breaking"))


class TestRequestProperties(unittest.TestCase):
    def _diff(self, old_schema, new_schema):
        def spec(schema):
            return make_spec({"/a": {"post": op(requestBody={
                "required": True,
                "content": {"application/json": {"schema": schema}}})}})
        return diff_specs(spec(old_schema), spec(new_schema))

    def test_property_removed_breaking(self):
        result = self._diff(obj({"x": {"type": "string"}, "y": {"type": "string"}}),
                            obj({"x": {"type": "string"}}))
        self.assertIn("CS-018", rules_of(result, "breaking"))

    def test_new_required_property_breaking(self):
        result = self._diff(obj({"x": {"type": "string"}}, ["x"]),
                            obj({"x": {"type": "string"}, "y": {"type": "string"}}, ["x", "y"]))
        self.assertIn("CS-019", rules_of(result, "breaking"))

    def test_new_optional_property_info(self):
        result = self._diff(obj({"x": {"type": "string"}}, ["x"]),
                            obj({"x": {"type": "string"}, "y": {"type": "string"}}, ["x"]))
        self.assertIn("CS-020", rules_of(result, "info"))
        self.assertFalse(result.has_breaking)

    def test_property_became_required_breaking(self):
        result = self._diff(obj({"x": {"type": "string"}}, []),
                            obj({"x": {"type": "string"}}, ["x"]))
        self.assertIn("CS-021", rules_of(result, "breaking"))

    def test_property_became_optional_info(self):
        result = self._diff(obj({"x": {"type": "string"}}, ["x"]),
                            obj({"x": {"type": "string"}}, []))
        self.assertIn("CS-022", rules_of(result, "info"))

    def test_nested_property_removed_breaking(self):
        old = obj({"addr": obj({"city": {"type": "string"}, "zip": {"type": "string"}})})
        new = obj({"addr": obj({"city": {"type": "string"}})})
        result = self._diff(old, new)
        self.assertIn("CS-018", rules_of(result, "breaking"))
        locations = [f.location for f in result.findings if f.rule == "CS-018"]
        self.assertTrue(any("'zip'" in loc for loc in locations))

    def test_readonly_property_ignored_in_request(self):
        old = obj({"x": {"type": "string"},
                   "id": {"type": "integer", "readOnly": True}})
        new = obj({"x": {"type": "string"}})
        result = self._diff(old, new)
        self.assertNotIn("CS-018", rules_of(result))


class TestResponseProperties(unittest.TestCase):
    def _diff(self, old_schema, new_schema):
        return diff_specs(make_spec({"/a": {"get": op(old_schema)}}),
                          make_spec({"/a": {"get": op(new_schema)}}))

    def test_property_removed_breaking(self):
        result = self._diff(obj({"x": {"type": "string"}, "y": {"type": "string"}}),
                            obj({"x": {"type": "string"}}))
        self.assertIn("CS-023", rules_of(result, "breaking"))

    def test_property_added_info(self):
        result = self._diff(obj({"x": {"type": "string"}}),
                            obj({"x": {"type": "string"}, "y": {"type": "string"}}))
        self.assertIn("CS-024", rules_of(result, "info"))
        self.assertFalse(result.has_breaking)

    def test_property_became_optional_breaking(self):
        result = self._diff(obj({"x": {"type": "string"}}, ["x"]),
                            obj({"x": {"type": "string"}}, []))
        self.assertIn("CS-025", rules_of(result, "breaking"))

    def test_property_became_required_info(self):
        result = self._diff(obj({"x": {"type": "string"}}, []),
                            obj({"x": {"type": "string"}}, ["x"]))
        self.assertIn("CS-026", rules_of(result, "info"))

    def test_writeonly_property_ignored_in_response(self):
        old = obj({"x": {"type": "string"},
                   "pw": {"type": "string", "writeOnly": True}})
        new = obj({"x": {"type": "string"}})
        result = self._diff(old, new)
        self.assertNotIn("CS-023", rules_of(result))

    def test_status_removed_breaking(self):
        old_op = {"responses": {"200": {"description": "ok"},
                                "404": {"description": "missing"}}}
        new_op = {"responses": {"200": {"description": "ok"}}}
        result = diff_specs(make_spec({"/a": {"get": old_op}}),
                            make_spec({"/a": {"get": new_op}}))
        self.assertIn("CS-033", rules_of(result, "breaking"))

    def test_status_added_info(self):
        old_op = {"responses": {"200": {"description": "ok"}}}
        new_op = {"responses": {"200": {"description": "ok"},
                                "201": {"description": "created"}}}
        result = diff_specs(make_spec({"/a": {"get": old_op}}),
                            make_spec({"/a": {"get": new_op}}))
        self.assertIn("CS-034", rules_of(result, "info"))

    def test_response_header_removed_breaking(self):
        def spec_with_header(headers):
            return make_spec({"/a": {"get": {"responses": {"200": {
                "description": "ok", "headers": headers}}}}})
        old = spec_with_header({"X-Total": {"schema": {"type": "integer"}}})
        new = spec_with_header({})
        result = diff_specs(old, new)
        self.assertIn("CS-035", rules_of(result, "breaking"))


class TestSchemaSemantics(unittest.TestCase):
    def _resp_diff(self, old_schema, new_schema):
        return diff_specs(make_spec({"/a": {"get": op(old_schema)}}),
                          make_spec({"/a": {"get": op(new_schema)}}))

    def _req_diff(self, old_schema, new_schema):
        def spec(schema):
            return make_spec({"/a": {"post": op(requestBody={
                "required": True,
                "content": {"application/json": {"schema": schema}}})}})
        return diff_specs(spec(old_schema), spec(new_schema))

    def test_response_integer_to_number_breaking(self):
        result = self._resp_diff({"type": "integer"}, {"type": "number"})
        self.assertIn("CS-027", rules_of(result, "breaking"))

    def test_response_number_to_integer_info(self):
        result = self._resp_diff({"type": "number"}, {"type": "integer"})
        self.assertIn("CS-027", rules_of(result, "info"))
        self.assertFalse(result.has_breaking)

    def test_request_integer_to_number_info(self):
        result = self._req_diff(obj({"n": {"type": "integer"}}),
                                obj({"n": {"type": "number"}}))
        self.assertIn("CS-027", rules_of(result, "info"))

    def test_request_number_to_integer_breaking(self):
        result = self._req_diff(obj({"n": {"type": "number"}}),
                                obj({"n": {"type": "integer"}}))
        self.assertIn("CS-027", rules_of(result, "breaking"))

    def test_type_family_change_breaking_both_directions(self):
        self.assertIn("CS-027", rules_of(
            self._resp_diff({"type": "string"}, {"type": "boolean"}), "breaking"))
        self.assertIn("CS-027", rules_of(
            self._req_diff(obj({"n": {"type": "string"}}),
                           obj({"n": {"type": "boolean"}})), "breaking"))

    def test_request_type_added_breaking(self):
        result = self._req_diff(obj({"n": {}}), obj({"n": {"type": "string"}}))
        self.assertIn("CS-027", rules_of(result, "breaking"))

    def test_response_type_removed_breaking(self):
        result = self._resp_diff({"type": "string"}, {})
        self.assertIn("CS-027", rules_of(result, "breaking"))

    def test_request_enum_value_removed_breaking(self):
        result = self._req_diff(obj({"s": {"type": "string", "enum": ["a", "b"]}}),
                                obj({"s": {"type": "string", "enum": ["a"]}}))
        self.assertIn("CS-029", rules_of(result, "breaking"))

    def test_request_enum_value_added_info(self):
        result = self._req_diff(obj({"s": {"type": "string", "enum": ["a"]}}),
                                obj({"s": {"type": "string", "enum": ["a", "b"]}}))
        self.assertIn("CS-029", rules_of(result, "info"))
        self.assertFalse(result.has_breaking)

    def test_response_enum_value_added_breaking(self):
        result = self._resp_diff({"type": "string", "enum": ["a"]},
                                 {"type": "string", "enum": ["a", "b"]})
        self.assertIn("CS-029", rules_of(result, "breaking"))

    def test_response_enum_value_removed_info(self):
        result = self._resp_diff({"type": "string", "enum": ["a", "b"]},
                                 {"type": "string", "enum": ["a"]})
        self.assertIn("CS-029", rules_of(result, "info"))
        self.assertFalse(result.has_breaking)

    def test_response_nullable_added_breaking(self):
        result = self._resp_diff({"type": "string"},
                                 {"type": "string", "nullable": True})
        self.assertIn("CS-030", rules_of(result, "breaking"))

    def test_response_nullable_removed_info(self):
        result = self._resp_diff({"type": "string", "nullable": True},
                                 {"type": "string"})
        self.assertIn("CS-030", rules_of(result, "info"))

    def test_request_nullable_removed_breaking(self):
        result = self._req_diff(obj({"s": {"type": "string", "nullable": True}}),
                                obj({"s": {"type": "string"}}))
        self.assertIn("CS-030", rules_of(result, "breaking"))

    def test_openapi31_type_list_nullable(self):
        old = make_spec({"/a": {"get": op({"type": "string"})}})
        old["openapi"] = "3.1.0"
        new = make_spec({"/a": {"get": op({"type": ["string", "null"]})}})
        new["openapi"] = "3.1.0"
        result = diff_specs(old, new)
        self.assertIn("CS-030", rules_of(result, "breaking"))

    def test_request_format_added_breaking(self):
        result = self._req_diff(obj({"d": {"type": "string"}}),
                                obj({"d": {"type": "string", "format": "date"}}))
        self.assertIn("CS-028", rules_of(result, "breaking"))

    def test_response_format_removed_warning(self):
        result = self._resp_diff({"type": "string", "format": "date"},
                                 {"type": "string"})
        self.assertIn("CS-028", rules_of(result, "warning"))

    def test_request_constraint_tightened_breaking(self):
        result = self._req_diff(obj({"s": {"type": "string", "maxLength": 100}}),
                                obj({"s": {"type": "string", "maxLength": 10}}))
        self.assertIn("CS-031", rules_of(result, "breaking"))

    def test_request_constraint_loosened_info(self):
        result = self._req_diff(obj({"s": {"type": "string", "maxLength": 10}}),
                                obj({"s": {"type": "string", "maxLength": 100}}))
        self.assertIn("CS-031", rules_of(result, "info"))

    def test_response_constraint_loosened_warning(self):
        result = self._resp_diff({"type": "string", "maxLength": 10},
                                 {"type": "string", "maxLength": 100})
        self.assertIn("CS-031", rules_of(result, "warning"))

    def test_request_minimum_raised_breaking(self):
        result = self._req_diff(obj({"n": {"type": "integer", "minimum": 0}}),
                                obj({"n": {"type": "integer", "minimum": 5}}))
        self.assertIn("CS-031", rules_of(result, "breaking"))

    def test_additional_properties_closed_breaking_request(self):
        result = self._req_diff(obj({"x": {"type": "string"}}),
                                {**obj({"x": {"type": "string"}}),
                                 "additionalProperties": False})
        self.assertIn("CS-032", rules_of(result, "breaking"))

    def test_array_items_diff_recurses(self):
        old = {"type": "array", "items": obj({"x": {"type": "string"},
                                             "y": {"type": "string"}})}
        new = {"type": "array", "items": obj({"x": {"type": "string"}})}
        result = self._resp_diff(old, new)
        self.assertIn("CS-023", rules_of(result, "breaking"))

    def test_oneof_change_warning(self):
        old = {"oneOf": [{"type": "string"}, {"type": "integer"}]}
        new = {"oneOf": [{"type": "string"}]}
        result = self._resp_diff(old, new)
        self.assertIn("CS-045", rules_of(result, "warning"))


class TestRefsAndComposition(unittest.TestCase):
    def test_ref_schema_change_detected(self):
        components = {"schemas": {"Pet": obj({"name": {"type": "string"},
                                              "tag": {"type": "string"}})}}
        old = make_spec({"/pets": {"get": op({"$ref": "#/components/schemas/Pet"})}},
                        components=components)
        new_components = {"schemas": {"Pet": obj({"name": {"type": "string"}})}}
        new = make_spec({"/pets": {"get": op({"$ref": "#/components/schemas/Pet"})}},
                        components=new_components)
        result = diff_specs(old, new)
        self.assertIn("CS-023", rules_of(result, "breaking"))

    def test_recursive_ref_does_not_hang(self):
        tree = {"type": "object", "properties": {
            "value": {"type": "string"},
            "children": {"type": "array", "items": {"$ref": "#/components/schemas/Node"}}}}
        components = {"schemas": {"Node": tree}}
        old = make_spec({"/tree": {"get": op({"$ref": "#/components/schemas/Node"})}},
                        components=components)
        new_tree = copy.deepcopy(tree)
        new_tree["properties"]["value"] = {"type": "integer"}
        new = make_spec({"/tree": {"get": op({"$ref": "#/components/schemas/Node"})}},
                        components={"schemas": {"Node": new_tree}})
        result = diff_specs(old, new)
        self.assertIn("CS-027", rules_of(result, "breaking"))

    def test_external_ref_warns(self):
        old = make_spec({"/a": {"get": op({"$ref": "https://example.com/pet.json"})}})
        new = make_spec({"/a": {"get": op({"$ref": "https://example.com/pet.json"})}})
        result = diff_specs(old, new)
        self.assertIn("CS-046", rules_of(result, "warning"))

    def test_allof_merged_before_diff(self):
        old_schema = {"allOf": [
            obj({"id": {"type": "integer"}}, ["id"]),
            obj({"name": {"type": "string"}})]}
        new_schema = obj({"id": {"type": "integer"}}, ["id"])
        result = diff_specs(make_spec({"/a": {"get": op(old_schema)}}),
                            make_spec({"/a": {"get": op(new_schema)}}))
        self.assertIn("CS-023", rules_of(result, "breaking"))

    def test_ref_parameter_resolved(self):
        components = {"parameters": {
            "Limit": {"name": "limit", "in": "query", "required": False,
                      "schema": {"type": "integer"}}}}
        old = make_spec({"/a": {"get": op(parameters=[
            {"$ref": "#/components/parameters/Limit"}])}}, components=components)
        new_components = {"parameters": {
            "Limit": {"name": "limit", "in": "query", "required": True,
                      "schema": {"type": "integer"}}}}
        new = make_spec({"/a": {"get": op(parameters=[
            {"$ref": "#/components/parameters/Limit"}])}}, components=new_components)
        result = diff_specs(old, new)
        self.assertIn("CS-009", rules_of(result, "breaking"))


class TestSecurityAndServers(unittest.TestCase):
    def test_scheme_removed_breaking(self):
        old = make_spec({}, components={"securitySchemes": {
            "apiKey": {"type": "apiKey", "name": "X-Key", "in": "header"}}})
        new = make_spec({}, components={"securitySchemes": {}})
        result = diff_specs(old, new)
        self.assertIn("CS-037", rules_of(result, "breaking"))

    def test_scheme_added_info(self):
        old = make_spec({}, components={"securitySchemes": {}})
        new = make_spec({}, components={"securitySchemes": {
            "apiKey": {"type": "apiKey", "name": "X-Key", "in": "header"}}})
        result = diff_specs(old, new)
        self.assertIn("CS-038", rules_of(result, "info"))

    def test_scheme_changed_warning(self):
        old = make_spec({}, components={"securitySchemes": {
            "apiKey": {"type": "apiKey", "name": "X-Key", "in": "header"}}})
        new = make_spec({}, components={"securitySchemes": {
            "apiKey": {"type": "apiKey", "name": "X-Other", "in": "header"}}})
        result = diff_specs(old, new)
        self.assertIn("CS-039", rules_of(result, "warning"))

    def test_security_requirement_tightened_breaking(self):
        components = {"securitySchemes": {
            "apiKey": {"type": "apiKey", "name": "X-Key", "in": "header"},
            "oauth": {"type": "oauth2", "flows": {}}}}
        old = make_spec({"/a": {"get": op(security=[{"apiKey": []}])}},
                        components=components)
        new = make_spec({"/a": {"get": op(security=[{"oauth": []}])}},
                        components=components)
        result = diff_specs(old, new)
        self.assertIn("CS-040", rules_of(result, "breaking"))

    def test_security_alternative_added_is_relaxation_warning(self):
        components = {"securitySchemes": {
            "apiKey": {"type": "apiKey", "name": "X-Key", "in": "header"},
            "oauth": {"type": "oauth2", "flows": {}}}}
        old = make_spec({"/a": {"get": op(security=[{"apiKey": []}])}},
                        components=components)
        new = make_spec({"/a": {"get": op(security=[{"apiKey": []}, {"oauth": []}])}},
                        components=components)
        result = diff_specs(old, new)
        self.assertIn("CS-041", rules_of(result, "warning"))
        self.assertFalse(result.has_breaking)

    def test_server_removed_warning_added_info(self):
        old = make_spec({}, servers=[{"url": "https://a.example.com"},
                                     {"url": "https://b.example.com"}])
        new = make_spec({}, servers=[{"url": "https://a.example.com"},
                                     {"url": "https://c.example.com"}])
        result = diff_specs(old, new)
        self.assertIn("CS-042", rules_of(result, "warning"))
        self.assertIn("CS-043", rules_of(result, "info"))


class TestSemver(unittest.TestCase):
    def test_breaking_means_major(self):
        old = make_spec({"/a": {"get": op()}}, version="1.0.0")
        new = make_spec({}, version="2.0.0")
        result = diff_specs(old, new)
        self.assertEqual(result.semver_recommendation(), "major")

    def test_additive_means_minor(self):
        old = make_spec({"/a": {"get": op()}}, version="1.0.0")
        new = make_spec({"/a": {"get": op()}, "/b": {"get": op()}}, version="1.1.0")
        result = diff_specs(old, new)
        self.assertEqual(result.semver_recommendation(), "minor")

    def test_no_changes_means_patch_and_no_warning(self):
        spec = make_spec({"/a": {"get": op()}}, version="1.0.0")
        result = diff_specs(copy.deepcopy(spec), copy.deepcopy(spec))
        self.assertEqual(result.semver_recommendation(), "patch")
        self.assertEqual(result.findings, [])

    def test_version_bump_too_small_warns(self):
        old = make_spec({"/a": {"get": op()}}, version="1.0.0")
        new = make_spec({}, version="1.1.0")
        result = diff_specs(old, new)
        self.assertIn("CS-047", rules_of(result, "warning"))

    def test_sufficient_major_bump_no_warning(self):
        old = make_spec({"/a": {"get": op()}}, version="1.0.0")
        new = make_spec({}, version="2.0.0")
        result = diff_specs(old, new)
        self.assertNotIn("CS-047", rules_of(result))

    def test_unparseable_versions_skip_check(self):
        old = make_spec({"/a": {"get": op()}}, version="v1")
        new = make_spec({}, version="v2")
        result = diff_specs(old, new)
        self.assertNotIn("CS-047", rules_of(result))


if __name__ == "__main__":
    unittest.main()
